# PD2231 Kbase user-buffer import ABI investigation

Status: research checkpoint; no driver capability is assumed and no PanVK extension is enabled by this record.

## Device and project target

- Device: vivo V2231A / PD2231
- GPU: Mali-G710 MC10, MediaTek MT6983W/CZA
- Android: 16 / API 36
- Reported kernel: 5.10.246-android12-9-g44f07d44f37d-dirty
- Kbase module reported by the device: mali_kbase_mt6983_r38, r38p1-01eac0
- iDroid: 0.12.0
- PanVK source pin currently used by the build: f43437501d8cd8c0733327adaf87d818d86ce64b

## Confirmed userspace-side gap

At the pinned PanVK source, the physical-device extension list does not expose VK_EXT_external_memory_host and the Kbase memory backend only handles dma-buf/UMM imports. The runtime's host-pointer import fallback therefore cannot become a real Kbase user-buffer import merely by changing the runtime patch or advertising the Vulkan extension.

Do not advertise VK_EXT_external_memory_host until all of the following work:
1. Kbase USER_BUFFER import is positively confirmed on this exact vendor kernel.
2. PanVK implements the complete host-pointer import path and host-pointer properties query.
3. Imported memory maps the original pointer pages; it must never silently allocate an unrelated BO.
4. Pin/unpin, mm lifetime, DMA mapping, cache maintenance, unmap and free paths are correct.
5. A device test verifies both correctness and performance, with safe copy fallback retained.

## Kbase ABI facts from public ARM sources

The public ARM Kbase UAPI defines:
- BASE_MEM_IMPORT_TYPE_UMM = 2
- BASE_MEM_IMPORT_TYPE_USER_BUFFER = 3
- base_mem_import_user_buffer contains a pointer-sized kbase_pointer followed by a u64 byte length.
- KBASE_IOCTL_MEM_IMPORT receives the import type, handle pointer, flags, and returns GPU VA/page count.

The public ARM Linux implementation dispatches USER_BUFFER to kbase_mem_from_user_buffer(). It:
- validates address/size and cache-line alignment;
- rejects BASE_MEM_IMPORT_SYNC_ON_MAP_UNMAP for user buffers;
- stores the importing mm and holds an mm reference;
- pins pages for coherent/shared mappings, or faults/checks pages and pins on demand for non-coherent mappings;
- DMA maps pages for GPU access and unwinds partial maps on failure;
- releases/unpins pages through the imported allocation lifecycle.

This is evidence that the feature exists in some ARM Kbase kernels, not evidence that PD2231's MediaTek vendor kernel implements it.

## Vendor-kernel source availability

A public PD2231 device-tree repository built from a live dump explicitly reports that no vendor kernel source was publicly available and therefore uses the stock kernel as a prebuilt. No public MT6983 r38p1 source matching this device/kernel has been located in this investigation.

A separate public MT6993 / Kbase uAPI 1.38 investigation documents MediaTek-specific ioctl-structure growth (including a 40-byte MEM_IMPORT layout) that caused ENOTTY against the generic ARM ioctl size. This is a different SoC/kernel and must not be copied as the PD2231 ABI. It does demonstrate why assuming the generic ioctl struct size is unsafe.

## What is not yet known on PD2231

- The Kbase CSF/JM interface version returned by VERSION_CHECK.
- Whether this kernel accepts BASE_MEM_IMPORT_TYPE_USER_BUFFER (type 3).
- Whether MEM_IMPORT uses the generic ARM ioctl structure size or a MediaTek-extended layout.
- Whether USER_BUFFER is enabled in this vendor build and which coherency/cache modes it accepts.
- Whether the kernel uses eager pinning or on-demand pinning for the relevant flags.

The reported UK version r38p1-01eac0 is the userspace/kernel driver release string; it is not, by itself, proof of the Kbase ioctl UAPI version or USER_BUFFER support.

## Safe next implementation gate

Before changing PanVK memory management, add a bounded diagnostic probe to the existing isolated iDroid test build. The probe must:

1. Open /dev/mali0 and complete the Kbase VERSION_CHECK -> SET_FLAGS -> tracking-page mmap handshake on its own file descriptor.
2. Allocate a small page-aligned anonymous buffer (one page is enough), initialize it, and keep it mapped for the entire test.
3. Submit KBASE_IOCTL_MEM_IMPORT with type 3 and a correctly laid-out base_mem_import_user_buffer handle.
4. Record errno, ioctl request size/number, Kbase interface version, returned GPU VA/page count and kernel log messages.
5. If import succeeds, immediately issue MEM_FREE and unmap/close in a finally-style cleanup path; never submit GPU work against the probe allocation.
6. If the ioctl returns ENOTTY, record an ABI/layout mismatch; if it returns EINVAL/ENOMEM or another errno, preserve the exact result without interpreting it as proof that type 3 is absent.
7. Test candidate MediaTek layouts only after deriving them from matching MT6983 source or other direct evidence. Do not brute-force ioctl sizes on the live phone.

The probe must be opt-in, bounded, and read-only with respect to system partitions/kernel state. It must not alter governor/frequency settings, install a kernel module, or require a persistent root service.

## Performance verification gate after a real implementation

Use the same workload and capture before/after:
- successful host-memory imports vs rejected imports;
- copy/shape-download counts;
- shared-flush bytes;
- pipeline/commit wait duration;
- long frame stalls and present rate;
- Android host responsiveness, black-screen/swapchain behavior, and memory safety.

A reduction in copy fallback alone is not sufficient: require repeated stable runs and no corruption/crash before enabling the feature by default.

## References

- ARM public UAPI definition: https://github.com/ARM-software/linux/blob/0416cabcf9cd16505f5005aa0d9061dc721d6381/drivers/gpu/arm/midgard/mali_base_kernel.h
- ARM public USER_BUFFER import and page-pinning implementation: https://android.googlesource.com/kernel/google-modules/gpu/+/35feb9b795cf1cd0d9a0a2edb6ade3c83040f48b/mali_kbase/mali_kbase_mem_linux.c
- PD2231 live-dump device tree and no-public-kernel-source note: https://github.com/laozhang-niubi/android_device_vivo_PD2231
- Separate MT6993 MediaTek ioctl-layout investigation (reference only; not PD2231 ABI): https://github.com/zenithblue-oss/panvk-kbase-android/blob/main/worklogs/g615-dxvk/PROGRESS.md



## Source confirmation from the pinned PanVK revision

At PanVK `f43437501d8cd8c0733327adaf87d818d86ce64b`:

- `src/panfrost/vulkan/panvk_vX_physical_device.c` advertises `VK_EXT_external_memory_dma_buf`, but does not advertise `VK_EXT_external_memory_host`.
- `VK_EXT_rasterization_order_attachment_access` is conditional on `PAN_ARCH >= 10`; `VK_EXT_shader_tile_image` is conditional on `PAN_ARCH >= 9`. The G710's actual runtime extension list must be read from the device, not inferred from another Mali generation.
- `src/panfrost/lib/kmod/kbase_kmod.c` implements Kbase `MEM_IMPORT` only for `BASE_MEM_IMPORT_TYPE_UMM` (type 2), with a dma-buf file descriptor. It does not implement `BASE_MEM_IMPORT_TYPE_USER_BUFFER` (type 3).
- The runtime patch `Runtime-import-host-memory-non-coherently-on-PanVK-too` changes the runtime's memory-coherency policy; it does not add either the Vulkan extension or Kbase USER_BUFFER support.

This makes the missing zero-copy host-pointer path a confirmed userspace implementation gap at this source pin. It does not establish whether the PD2231 vendor kernel accepts USER_BUFFER type 3.

## Evidence from the two 2026-12-26 device captures

The captured gpu-host runtime counters report:

| Capture | Import attempts | Refused | Copied | Shadow copies |
| --- | ---: | ---: | ---: | ---: |
| 08:24 capture | 29 | 29 | 29 | 22 (24.0 MiB) |
| 09:15 capture | 43 | 43 | 43 | 5,901 (1,200.2 MiB) |

The captures also report shape-download and in-place operations refused for lack of import. The second capture shows that some workloads trigger substantial attachment shadow-copy traffic; this is a separate path from the missing host-pointer import and must be measured independently.

## Bounded device probe

**Probe correction (2026-12-27):** ARM Kbase requires `BASE_MEM_CACHED_CPU` on every `USER_BUFFER` import; the kernel explicitly rejects type 3 without it. The first probe revision omitted this input flag, so an `EINVAL` from that revision would have been a false negative for the ABI. The current probe sets `BASE_MEM_CACHED_CPU` (bit 12), keeps the page-aligned one-page buffer, and releases every successful import with `MEM_FREE` before unmapping the caller's original buffer. It does not treat `munmap()` of the original buffer as a substitute for releasing the Kbase import.

The isolated PanVK build workflow compiles `gpu/tests/kbase-userptr-probe.c` as an arm64 Android executable and packages it beside the APK. It opens a fresh Kbase fd, performs the CSF 1.21 handshake, allocates one page, submits exactly one USER_BUFFER type-3 import using the public 24-byte ioctl layout with the required CPU-cached flag, and never submits GPU work or tries alternate ioctl sizes. On success it immediately releases the returned Kbase allocation with MEM_FREE.

Run only with iDroid stopped, using a temporary root shell if required:

```sh
adb push kbase-userptr-probe /data/local/tmp/
adb shell su -c 'chmod 755 /data/local/tmp/kbase-userptr-probe && /data/local/tmp/kbase-userptr-probe'
```

`ENOTTY` means the ioctl encoding/layout was not accepted, not that USER_BUFFER is definitely absent. `EINVAL` also does not prove absence. Do not enable or advertise `VK_EXT_external_memory_host` based only on a successful ioctl: PanVK still needs correct import, mapping, lifetime, pin/unpin and cache-coherency implementation plus repeated data-integrity and performance tests.


## Current diagnostic artifact (2026-12-27)

Run #61 completed successfully with a source-built PanVK ICD: [GitHub Actions run](https://github.com/geng20150302/mali710/actions/runs/52051863344), [artifact](https://github.com/geng20150302/mali710/actions/runs/52051863344/artifacts/17953141817). The driver cache missed and the `Turnip, PanVK and libadrenotools` build step ran; the separate reims-vgpu distribution cache hit, so the `GPU sources`/`GPU library` steps were skipped. The built ICD SHA-256 is recorded in the workflow log below.

- iDroid: 0.12.0, build 1498.
- Package: `dev.idroid.panel.panvk` (coexists with the official package).
- APK SHA-256: `6a84b9300bb0fde3b43b937dbd2bb9ec92337f5512d5e9f31cc5e8743b37b679`.
- Source-built PanVK ICD SHA-256 (Run #61): `dee75f9865875a5d0e831081898114c53fe5daa8573fc8e05311b446d0019d8a`.
- Previous probe binary SHA-256 (Run #57, missing `BASE_MEM_CACHED_CPU`): `4143c7ec81ba4008a0ff84680defafdcb6f0b8751fa23a0d2068d12fbf589c9b`. Do not use this older probe to conclude USER_BUFFER support is absent.
- Corrected probe source commit: `6bdb0f7ad55153ec6dd7d2ce9c33cb91c73a4166`; its replacement binary will be in the next successful workflow artifact.

The artifact is built and packaged, but the probe has not yet been run on PD2231. The APK's device-extension and memory-type diagnostics also require a real device launch to produce their runtime log lines.
