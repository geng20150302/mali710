/*
 * PD2231 Kbase USER_BUFFER ABI probe.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * This is an opt-in, one-page probe. It opens a fresh /dev/mali0 context,
 * performs the CSF handshake, imports one anonymous page as USER_BUFFER,
 * optionally maps the returned cookie to verify the alias, and immediately
 * releases it. It never submits GPU work and never tries alternate ioctl
 * sizes/layouts. Run only with iDroid stopped.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <unistd.h>

#define KBASE_IOCTL_TYPE 0x80
#define KBASE_IOCTL_CSF_VERSION_CHECK _IOWR(KBASE_IOCTL_TYPE, 52, struct kbase_version_check)
#define KBASE_IOCTL_SET_FLAGS _IOW(KBASE_IOCTL_TYPE, 1, struct kbase_set_flags)
#define KBASE_IOCTL_MEM_IMPORT _IOWR(KBASE_IOCTL_TYPE, 22, union kbase_mem_import)
#define KBASE_IOCTL_MEM_FREE _IOW(KBASE_IOCTL_TYPE, 7, struct kbase_mem_free)

#define BASE_MEM_MAP_TRACKING_HANDLE (3ull << 12)
#define BASE_MEM_PROT_CPU_RD (1ull << 0)
#define BASE_MEM_PROT_CPU_WR (1ull << 1)
#define BASE_MEM_PROT_GPU_RD (1ull << 2)
#define BASE_MEM_PROT_GPU_WR (1ull << 3)
#define BASE_MEM_SAME_VA (1ull << 13)
#define BASE_MEM_NEED_MMAP (1ull << 14)
#define BASE_MEM_IMPORT_SHARED (1ull << 18)
#define BASE_MEM_IMPORT_TYPE_USER_BUFFER 3u

struct kbase_version_check {
    uint16_t major;
    uint16_t minor;
};

struct kbase_set_flags {
    uint32_t create_flags;
};

struct kbase_user_buffer {
    uint64_t pointer;
    uint64_t length;
};

union kbase_mem_import {
    struct {
        uint64_t flags;
        uint64_t phandle;
        uint32_t type;
        uint32_t padding;
    } in;
    struct {
        uint64_t flags;
        uint64_t gpu_va;
        uint64_t va_pages;
    } out;
};

struct kbase_mem_free {
    uint64_t gpu_addr;
};

_Static_assert(sizeof(struct kbase_version_check) == 4, "version ABI size");
_Static_assert(sizeof(struct kbase_set_flags) == 4, "set-flags ABI size");
_Static_assert(sizeof(struct kbase_user_buffer) == 16, "user-buffer ABI size");
_Static_assert(sizeof(union kbase_mem_import) == 24, "MEM_IMPORT ABI size");
_Static_assert(sizeof(struct kbase_mem_free) == 8, "MEM_FREE ABI size");

static void report_errno(const char *stage, int error)
{
    printf("stage=%s errno=%d (%s)\n", stage, error, strerror(error));
}

static int free_cookie(int fd, uint64_t cookie)
{
    struct kbase_mem_free request = {.gpu_addr = cookie};
    if (ioctl(fd, KBASE_IOCTL_MEM_FREE, &request) == 0) {
        puts("cleanup=MEM_FREE-cookie-ok");
        return 0;
    }
    report_errno("MEM_FREE-cookie", errno);
    return -1;
}

int main(void)
{
    const long page_long = sysconf(_SC_PAGESIZE);
    if (page_long <= 0) {
        puts("result=probe-unavailable reason=invalid-page-size");
        return 2;
    }
    const size_t page = (size_t)page_long;

    printf("probe=PD2231-Kbase-USER_BUFFER\n");
    printf("euid=%u page_size=%zu\n", (unsigned)geteuid(), page);
    printf("ioctl_CSF_VERSION_CHECK=0x%lx ioctl_MEM_IMPORT=0x%lx size=%zu\n",
           (unsigned long)KBASE_IOCTL_CSF_VERSION_CHECK,
           (unsigned long)KBASE_IOCTL_MEM_IMPORT, sizeof(union kbase_mem_import));
    puts("scope=one-page; no GPU submission; no alternate ioctl layouts");

    int fd = open("/dev/mali0", O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        report_errno("open-/dev/mali0", errno);
        puts("result=probe-unavailable");
        return 2;
    }

    struct kbase_version_check version = {.major = 1, .minor = 21};
    if (ioctl(fd, KBASE_IOCTL_CSF_VERSION_CHECK, &version) != 0) {
        int error = errno;
        report_errno("CSF_VERSION_CHECK-1.21", error);
        puts("result=probe-unavailable reason=CSF-handshake-refused");
        close(fd);
        return 2;
    }
    printf("csf_version_check=accepted requested=1.21 returned=%u.%u\n",
           version.major, version.minor);

    struct kbase_set_flags set_flags = {.create_flags = 0};
    if (ioctl(fd, KBASE_IOCTL_SET_FLAGS, &set_flags) != 0) {
        int error = errno;
        report_errno("SET_FLAGS", error);
        puts("result=probe-unavailable");
        close(fd);
        return 2;
    }

    void *tracking = mmap(NULL, page, PROT_NONE, MAP_SHARED, fd,
                          (off_t)BASE_MEM_MAP_TRACKING_HANDLE);
    if (tracking == MAP_FAILED) {
        int error = errno;
        report_errno("tracking-page-mmap", error);
        puts("result=probe-unavailable");
        close(fd);
        return 2;
    }
    puts("kbase_context=initialized");

    uint8_t *buffer = mmap(NULL, page, PROT_READ | PROT_WRITE,
                           MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (buffer == MAP_FAILED) {
        int error = errno;
        report_errno("anonymous-buffer-mmap", error);
        munmap(tracking, page);
        close(fd);
        return 2;
    }

    for (size_t i = 0; i < page; i++)
        buffer[i] = (uint8_t)((i * 37u + 0x5au) & 0xffu);

    struct kbase_user_buffer user_buffer = {
        .pointer = (uint64_t)(uintptr_t)buffer,
        .length = (uint64_t)page,
    };
    union kbase_mem_import request;
    memset(&request, 0, sizeof(request));
    request.in.flags = BASE_MEM_PROT_CPU_RD | BASE_MEM_PROT_CPU_WR |
                       BASE_MEM_PROT_GPU_RD | BASE_MEM_PROT_GPU_WR |
                       BASE_MEM_IMPORT_SHARED;
    request.in.phandle = (uint64_t)(uintptr_t)&user_buffer;
    request.in.type = BASE_MEM_IMPORT_TYPE_USER_BUFFER;

    errno = 0;
    if (ioctl(fd, KBASE_IOCTL_MEM_IMPORT, &request) != 0) {
        int error = errno;
        report_errno("MEM_IMPORT-USER_BUFFER-type3", error);
        if (error == ENOTTY)
            puts("interpretation=ioctl-command-size-or-layout-not-accepted; not proof that type3 is absent");
        else if (error == EINVAL)
            puts("interpretation=kernel-refused-request; type3 support remains undetermined");
        else
            puts("interpretation=kernel-refused-request; preserve exact errno for ABI analysis");
        puts("result=user-buffer-import-refused");
        munmap(buffer, page);
        munmap(tracking, page);
        close(fd);
        return 1;
    }

    printf("user_buffer_import=accepted flags=0x%" PRIx64
           " cookie_or_gpu_va=0x%" PRIx64 " pages=%" PRIu64 "\n",
           request.out.flags, request.out.gpu_va, request.out.va_pages);

    int cleanup_error = 0;
    if (request.out.flags & BASE_MEM_SAME_VA) {
        puts("user_buffer_import=same-VA; original mapping will release it");
    } else if (request.out.flags & BASE_MEM_NEED_MMAP) {
        if (request.out.va_pages == 0 ||
            request.out.va_pages > (uint64_t)(SIZE_MAX / page)) {
            puts("result=import-accepted-but-invalid-mmap-size");
            free_cookie(fd, request.out.gpu_va);
            cleanup_error = 1;
        } else {
            size_t map_size = (size_t)request.out.va_pages * page;
            void *alias = mmap(NULL, map_size, PROT_READ | PROT_WRITE,
                               MAP_SHARED, fd, (off_t)request.out.gpu_va);
            if (alias == MAP_FAILED) {
                int error = errno;
                report_errno("USER_BUFFER-cookie-mmap", error);
                free_cookie(fd, request.out.gpu_va);
                cleanup_error = 1;
            } else {
                int same = memcmp(alias, buffer, page) == 0;
                printf("user_buffer_alias=%s mapped_bytes=%zu\n",
                       same ? "matches-original-pages" : "does-not-match-original-pages",
                       map_size);
                if (!same)
                    cleanup_error = 1;
                if (munmap(alias, map_size) != 0) {
                    report_errno("USER_BUFFER-alias-munmap", errno);
                    cleanup_error = 1;
                } else {
                    puts("cleanup=alias-munmap");
                }
            }
        }
    } else {
        puts("user_buffer_import=no-mmap-required");
        struct kbase_mem_free release = {.gpu_addr = request.out.gpu_va};
        if (ioctl(fd, KBASE_IOCTL_MEM_FREE, &release) != 0) {
            report_errno("MEM_FREE-user-buffer", errno);
            cleanup_error = 1;
        } else {
            puts("cleanup=MEM_FREE-user-buffer");
        }
    }

    munmap(buffer, page);
    munmap(tracking, page);
    close(fd);

    if (cleanup_error) {
        puts("result=user-buffer-import-accepted-cleanup-or-alias-check-failed");
        return 3;
    }

    puts("result=user-buffer-import-accepted-and-released");
    return 0;
}
