// SPDX-License-Identifier: GPL-3.0-or-later

// libidroid_vulkan.so: the Vulkan loader of a gpu-host given --driver DIR (gpu-host.cpp,
// use_driver), where the device's own driver is below metal2vulkan's floor (Adreno 740's
// Qualcomm driver has no shaderInt64) and DIR holds one that is not (Mesa's Turnip).
//
// Its soname is libvulkan.so.1, the first name metal2vulkan's runtime opens the loader by, so
// once gpu-host has loaded it (and the library's compile helpers have it preloaded, LD_PRELOAD)
// it is the loader the runtime finds. Its one function, vkGetInstanceProcAddr, opens at its first
// call the system's own loader through libadrenotools, which has that loader take the driver in
// IDROID_VULKAN_DRIVER_DIR (libvulkan_freedreno.so, or IDROID_VULKAN_DRIVER_NAME) in place of the
// vendor's, with its hooks from IDROID_VULKAN_HOOK_DIR (the package's native library directory),
// and hands every call to it. The system's loader stays the one that presents: Android's
// swapchain is the loader's, over the driver's VK_ANDROID_native_buffer. Where adrenotools opens
// nothing, the system's loader with the vendor's driver, as without --driver.
//
// Where IDROID_VULKAN_ADAPT is set (gpu-host --adapt), the loader's functions are answered
// through vulkan_adapt.c, which shows a Vulkan 1.1 or 1.2 driver to the runtime as a 1.3 one.
//
// Device extensions the driver advertises but cannot honor are hidden from enumeration:
// IDROID_VULKAN_HIDE_EXTENSIONS lists names (comma separated), and
// IDROID_VULKAN_HIDE_FEEDBACK_LOOP=1 (default when IDROID_VULKAN_DRIVER_NAME is PanVK)
// hides the attachment feedback loop extensions. gpu-host also loads this shim without a
// custom driver when either override is explicitly requested, so the system driver can be
// filtered too.
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>
#include <unistd.h>

#include <adrenotools/driver.h>

#include "vulkan_adapt.h"
#include "vulkan_shim.h"

static PFN_vkGetInstanceProcAddr target;
static PFN_vkCreateInstance real_create_instance;
static PFN_vkEnumerateInstanceExtensionProperties real_enum_inst_ext;
static PFN_vkEnumeratePhysicalDevices real_enum_phys;
static PFN_vkGetPhysicalDeviceProperties2 real_get_props2;
static PFN_vkGetPhysicalDeviceMemoryProperties real_get_mem_props;
static PFN_vkCreateDevice real_create_device;
static PFN_vkEnumerateDeviceExtensionProperties real_enum_device_ext;
static int require_panvk;
static pthread_once_t once = PTHREAD_ONCE_INIT;


static VkResult VKAPI_CALL shim_enumerate_device_extension_properties(
    VkPhysicalDevice pd, const char* layer, uint32_t* n, VkExtensionProperties* out) {
    if (!real_enum_device_ext) return VK_ERROR_INITIALIZATION_FAILED;
    if (layer) return real_enum_device_ext(pd, layer, n, out);
    uint32_t total = 0;
    VkResult r = real_enum_device_ext(pd, layer, &total, NULL);
    if (r != VK_SUCCESS) return r;
    VkExtensionProperties* tmp =
        total ? (VkExtensionProperties*)malloc(total * sizeof(*tmp)) : NULL;
    if (total && !tmp) return VK_ERROR_OUT_OF_HOST_MEMORY;
    uint32_t got = total;
    if (tmp) r = real_enum_device_ext(pd, layer, &got, tmp);
    if (r != VK_SUCCESS && r != VK_INCOMPLETE) {
        free(tmp);
        return r;
    }
    if (require_panvk) {
        fprintf(stderr, "libidroid_vulkan: PanVK advertised device extensions count=%u\\n", got);
        for (uint32_t i = 0; i < got; i++)
            fprintf(stderr, "libidroid_vulkan: PanVK device extension: %s\\n", tmp[i].extensionName);
    }
    uint32_t filtered = 0;
    for (uint32_t i = 0; i < got; i++)
        if (!is_hidden_extension(tmp[i].extensionName)) filtered++;
    if (!out) {
        *n = filtered;
    } else {
        uint32_t cap = *n, k = 0;
        for (uint32_t i = 0; i < got; i++) {
            if (is_hidden_extension(tmp[i].extensionName)) continue;
            if (k < cap) out[k] = tmp[i];
            k++;
        }
        *n = k < cap ? k : cap;
        r = filtered > cap ? VK_INCOMPLETE : VK_SUCCESS;
    }
    free(tmp);
    return r;
}

#if defined(__LP64__)
typedef void* (*MapperGetInstanceFn)(void);
typedef int32_t (*MapperGetModifierFn)(void* instance, const void* handle, uint64_t* modifier);

static pthread_once_t gralloc_once = PTHREAD_ONCE_INIT;
static MapperGetModifierFn gralloc_get_modifier;
static MapperGetInstanceFn gralloc_get_instance;
static void** gralloc_instance_ptr;

static void init_gralloc_modifier(void) {
    void* libui = dlopen("libui.so", RTLD_NOW);
    if (!libui) libui = dlopen("/system/lib64/libui.so", RTLD_NOW);
    if (!libui) return;
    gralloc_get_modifier = (MapperGetModifierFn)dlsym(
        libui, "_ZN7android19GraphicBufferMapper22getPixelFormatModifierEPK13native_handlePm");
    gralloc_get_instance = (MapperGetInstanceFn)dlsym(
        libui, "_ZN7android9SingletonINS_19GraphicBufferMapperEE11getInstanceEv");
    gralloc_instance_ptr = (void**)dlsym(
        libui, "_ZN7android9SingletonINS_19GraphicBufferMapperEE9sInstanceE");
    if (!gralloc_get_modifier || (!gralloc_get_instance && !gralloc_instance_ptr)) {
        gralloc_get_modifier = NULL;
        gralloc_get_instance = NULL;
        gralloc_instance_ptr = NULL;
        dlclose(libui);
    }
}

static int query_gralloc_modifier(const void* handle, uint64_t* modifier) {
    if (!handle || !modifier) return -1;
    pthread_once(&gralloc_once, init_gralloc_modifier);
    if (!gralloc_get_modifier) return -1;
    void* inst = gralloc_get_instance ? gralloc_get_instance()
                                      : (gralloc_instance_ptr ? *gralloc_instance_ptr : NULL);
    if (!inst) return -1;
    return gralloc_get_modifier(inst, handle, modifier) == 0 ? 0 : -1;
}

__attribute__((constructor)) static void publish_gralloc_modifier(void) {
    char spec[64];
    snprintf(spec, sizeof spec, "%ld:%llx", (long)getpid(),
             (unsigned long long)(uintptr_t)&query_gralloc_modifier);
    setenv("MESA_ANDROID_GRALLOC_MODIFIER_FN", spec, 1);
}
#endif

static PFN_vkGetInstanceProcAddr open_icd_driver(const char* dir, const char* name) {
    typedef VkResult (VKAPI_PTR *PFN_vkIcdNegotiateLoaderICDInterfaceVersion)(uint32_t*);
    char path[4096];
    int n;
    if (dir && *dir) {
        size_t len = strlen(dir);
        n = snprintf(path, sizeof(path), "%s%s%s", dir,
                     dir[len - 1] == '/' ? "" : "/", name);
    } else {
        n = snprintf(path, sizeof(path), "%s", name);
    }
    if (n < 0 || (size_t)n >= sizeof(path)) {
        fprintf(stderr, "libidroid_vulkan: ICD path is too long\n");
        return NULL;
    }

    void* handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        const char* error = dlerror();
        fprintf(stderr, "libidroid_vulkan: cannot load ICD %s: %s\n",
                path, error ? error : "unknown error");
        return NULL;
    }

    PFN_vkGetInstanceProcAddr gipa =
        (PFN_vkGetInstanceProcAddr)dlsym(handle, "vk_icdGetInstanceProcAddr");
    void* get_phys_proc_addr =
        dlsym(handle, "vk_icdGetPhysicalDeviceProcAddr");
    PFN_vkIcdNegotiateLoaderICDInterfaceVersion negotiate =
        (PFN_vkIcdNegotiateLoaderICDInterfaceVersion)dlsym(
            handle, "vk_icdNegotiateLoaderICDInterfaceVersion");
    if (!gipa || !get_phys_proc_addr || !negotiate) {
        fprintf(stderr,
                "libidroid_vulkan: %s is not an application-loadable ICD "
                "(GIPA=%s physical-device-GPA=%s negotiate=%s)\n",
                path, gipa ? "yes" : "no", get_phys_proc_addr ? "yes" : "no",
                negotiate ? "yes" : "no");
        dlclose(handle);
        return NULL;
    }

    uint32_t version = 5;
    VkResult result = negotiate(&version);
    if (result != VK_SUCCESS || version == 0) {
        fprintf(stderr,
                "libidroid_vulkan: ICD negotiation failed: VkResult=%d interface=%u\n",
                result, version);
        dlclose(handle);
        return NULL;
    }

    fprintf(stderr,
            "libidroid_vulkan: loaded direct ICD %s (loader interface %u)\n",
            path, version);
    /* Keep the dlopen reference for the lifetime of the process. */
    return gipa;
}

static void open_loader(void) {
    const char* dir = getenv("IDROID_VULKAN_DRIVER_DIR");
    const char* hooks = getenv("IDROID_VULKAN_HOOK_DIR");
    const char* name = getenv("IDROID_VULKAN_DRIVER_NAME");
    const char* abi = getenv("IDROID_VULKAN_DRIVER_ABI");
    if (!name) name = "libvulkan_freedreno.so";
    require_panvk = strcmp(name, "libvulkan_panfrost.so") == 0;
    if (require_panvk) {
        const char* panvk_debug = getenv("PANVK_DEBUG");
        const char* mesa_log = getenv("MESA_LOG_LEVEL");
        fprintf(stderr,
                "libidroid_vulkan: PanVK requested; ABI=%s PANVK_DEBUG=%s MESA_LOG_LEVEL=%s\n",
                abi ? abi : "hal",
                panvk_debug ? panvk_debug : "(unset)",
                mesa_log ? mesa_log : "(unset)");
    }
    load_hidden_extensions(require_panvk);

    const int direct_icd = require_panvk && abi && strcmp(abi, "icd") == 0;
    if (direct_icd) {
        /* Some Android PanVK builds are ICD-only and deliberately do not export the HAL
         * vkGetInstanceProcAddr symbol expected by libadrenotools. Their ICD entry point has
         * the same call signature, so this shim can act as the small in-process loader. */
        target = open_icd_driver(dir, name);
        if (!target) {
            fprintf(stderr, "libidroid_vulkan: requested direct ICD could not be loaded\n");
            return;
        }
    } else {
        void* loader = NULL;
        if (dir && hooks)
            loader = adrenotools_open_libvulkan(RTLD_NOW, ADRENOTOOLS_DRIVER_CUSTOM, NULL,
                                                hooks, dir, name, NULL, NULL);
        if (loader) {
            fprintf(stderr, "libidroid_vulkan: the driver %s%s\n", dir, name);
        } else {
            if (dir) fprintf(stderr, "libidroid_vulkan: no driver %s%s: the system's\n", dir, name);
            loader = dlopen("libvulkan.so", RTLD_NOW | RTLD_LOCAL);
        }
        if (loader)
            target = (PFN_vkGetInstanceProcAddr)dlsym(loader, "vkGetInstanceProcAddr");
    }

    if (target && !direct_icd)
        target = vulkan_adapt(target);
    if (!target)
        fprintf(stderr, "libidroid_vulkan: Vulkan loader or ICD entry point unavailable\n");
}

// libadrenotools can silently fall back to the vendor driver if the custom driver fails to load.
// When PanVK was requested, refuse any other driver so a phone's stock driver never enters the
// small-floor PanVK path by mistake.
static VkResult VKAPI_CALL verify_panvk_create_device(VkPhysicalDevice phys,
                                                      const VkDeviceCreateInfo* info,
                                                      const VkAllocationCallbacks* alloc,
                                                      VkDevice* dev) {
    if (!real_get_props2) return VK_ERROR_INCOMPATIBLE_DRIVER;
    VkPhysicalDeviceDriverProperties drv = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES,
    };
    VkPhysicalDeviceProperties2 props = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,
        .pNext = &drv,
    };
    real_get_props2(phys, &props);
    fprintf(stderr,
            "libidroid_vulkan: PanVK device: %s vendor=0x%04x device=0x%04x api=%u driver=%u driverID=%u\\n",
            props.properties.deviceName, props.properties.vendorID, props.properties.deviceID,
            props.properties.apiVersion, props.properties.driverVersion, (unsigned)drv.driverID);
    if (real_get_mem_props) {
        VkPhysicalDeviceMemoryProperties memory = {0};
        real_get_mem_props(phys, &memory);
        fprintf(stderr, "libidroid_vulkan: PanVK memory types=%u heaps=%u\\n",
                memory.memoryTypeCount, memory.memoryHeapCount);
        for (uint32_t i = 0; i < memory.memoryTypeCount; i++)
            fprintf(stderr, "libidroid_vulkan: PanVK memory type %u flags=0x%x heap=%u\\n",
                    i, memory.memoryTypes[i].propertyFlags, memory.memoryTypes[i].heapIndex);
    }
    fprintf(stderr, "libidroid_vulkan: PanVK vkCreateDevice requested extensions=%u\\n",
            info ? info->enabledExtensionCount : 0);
    if (info) for (uint32_t i = 0; i < info->enabledExtensionCount; i++)
        fprintf(stderr, "libidroid_vulkan: PanVK enabled device extension: %s\\n",
                info->ppEnabledExtensionNames[i]);
    if (drv.driverID != VK_DRIVER_ID_MESA_PANVK) {
        fprintf(stderr,
                "libidroid_vulkan: expected Mesa PanVK, got driverID %u (%s); refusing\n",
                (unsigned)drv.driverID, props.properties.deviceName);
        return VK_ERROR_INCOMPATIBLE_DRIVER;
    }
    VkResult result = real_create_device(phys, info, alloc, dev);
    fprintf(stderr, "libidroid_vulkan: PanVK vkCreateDevice returned %d\n", result);
    return result;
}

static void log_panvk_instance_extensions(const VkInstanceCreateInfo* info) {
    uint32_t count = 0;
    VkResult result;
    VkExtensionProperties* available = NULL;

    if (real_enum_inst_ext) {
        result = real_enum_inst_ext(NULL, &count, NULL);
        fprintf(stderr,
                "libidroid_vulkan: PanVK enumerate instance extensions returned %d count=%u\n",
                result, count);
        if ((result == VK_SUCCESS || result == VK_INCOMPLETE) && count > 0) {
            available = (VkExtensionProperties*)calloc(count, sizeof(*available));
            if (available) {
                uint32_t capacity = count;
                result = real_enum_inst_ext(NULL, &capacity, available);
                fprintf(stderr,
                        "libidroid_vulkan: PanVK instance extension list result=%d count=%u\n",
                        result, capacity);
                for (uint32_t i = 0; i < capacity; i++)
                    fprintf(stderr, "libidroid_vulkan: PanVK instance extension: %s\n",
                            available[i].extensionName);
                count = capacity;
            } else {
                fprintf(stderr, "libidroid_vulkan: cannot allocate instance extension list\n");
                count = 0;
            }
        } else {
            count = 0;
        }
    } else {
        fprintf(stderr,
                "libidroid_vulkan: PanVK vkEnumerateInstanceExtensionProperties unavailable\n");
    }

    if (info) {
        fprintf(stderr,
                "libidroid_vulkan: PanVK instance request apiVersion=%u extensions=%u layers=%u\n",
                info->pApplicationInfo ? info->pApplicationInfo->apiVersion : 0,
                info->enabledExtensionCount, info->enabledLayerCount);
        for (uint32_t i = 0; i < info->enabledExtensionCount; i++) {
            const char* requested = info->ppEnabledExtensionNames[i];
            int found = 0;
            for (uint32_t j = 0; j < count; j++) {
                if (strcmp(requested, available[j].extensionName) == 0) {
                    found = 1;
                    break;
                }
            }
            fprintf(stderr, "libidroid_vulkan: PanVK requested instance extension: %s (%s)\n",
                    requested, found ? "advertised" : "NOT ADVERTISED");
        }
    }
    free(available);
}

static VkResult VKAPI_CALL log_panvk_create_instance(
    const VkInstanceCreateInfo* info, const VkAllocationCallbacks* alloc, VkInstance* instance) {
    if (!real_create_instance) return VK_ERROR_INITIALIZATION_FAILED;
    log_panvk_instance_extensions(info);
    VkResult result = real_create_instance(info, alloc, instance);
    fprintf(stderr, "libidroid_vulkan: PanVK vkCreateInstance returned %d\n", result);
    return result;
}

static VkResult VKAPI_CALL log_panvk_enumerate_physical_devices(
    VkInstance instance, uint32_t* count, VkPhysicalDevice* devices) {
    if (!real_enum_phys) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult result = real_enum_phys(instance, count, devices);
    fprintf(stderr,
            "libidroid_vulkan: PanVK vkEnumeratePhysicalDevices returned %d count=%u output=%s\n",
            result, count ? *count : 0, devices ? "devices" : "count-only");
    return result;
}

__attribute__((visibility("default"))) PFN_vkVoidFunction VKAPI_CALL
vkGetInstanceProcAddr(VkInstance instance, const char* name) {
    pthread_once(&once, open_loader);
    if (!target) return NULL;
    PFN_vkVoidFunction fn = target(instance, name);
    if (require_panvk && fn && name && strcmp(name, "vkCreateInstance") == 0) {
        real_create_instance = (PFN_vkCreateInstance)fn;
        real_enum_inst_ext = (PFN_vkEnumerateInstanceExtensionProperties)
            target(VK_NULL_HANDLE, "vkEnumerateInstanceExtensionProperties");
        return (PFN_vkVoidFunction)log_panvk_create_instance;
    }
    if (require_panvk && instance != VK_NULL_HANDLE && fn && name &&
        strcmp(name, "vkEnumeratePhysicalDevices") == 0) {
        real_enum_phys = (PFN_vkEnumeratePhysicalDevices)fn;
        return (PFN_vkVoidFunction)log_panvk_enumerate_physical_devices;
    }
    if ((require_panvk || hidden_extension_count > 0) && fn && name &&
        strcmp(name, "vkEnumerateDeviceExtensionProperties") == 0) {
        real_enum_device_ext = (PFN_vkEnumerateDeviceExtensionProperties)fn;
        return (PFN_vkVoidFunction)shim_enumerate_device_extension_properties;
    }
    if (require_panvk && fn && name && strcmp(name, "vkCreateDevice") == 0) {
        real_create_device = (PFN_vkCreateDevice)fn;
        real_get_props2 =
            (PFN_vkGetPhysicalDeviceProperties2)target(instance, "vkGetPhysicalDeviceProperties2");
        real_get_mem_props = (PFN_vkGetPhysicalDeviceMemoryProperties)
            target(instance, "vkGetPhysicalDeviceMemoryProperties");
        return (PFN_vkVoidFunction)verify_panvk_create_device;
    }
    return fn;
}
