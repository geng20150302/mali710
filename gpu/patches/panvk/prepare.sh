#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Temporary, bounded diagnostics for MTK/Mali AHardwareBuffer import failures.
set -eu

python3 - <<'PY'
from pathlib import Path

path = Path("src/vulkan/runtime/vk_android.c")
src = path.read_text()

old_init = """static void
vk_android_init_ugralloc_once(void)
{
   _gralloc = u_gralloc_create(U_GRALLOC_TYPE_AUTO);
}
"""
new_init = """static void
vk_android_init_ugralloc_once(void)
{
   _gralloc = u_gralloc_create(U_GRALLOC_TYPE_AUTO);
   if (_gralloc)
      mesa_logi("iDroid gralloc backend: %d", u_gralloc_get_type(_gralloc));
   else
      mesa_loge("iDroid gralloc backend: unavailable");
}
"""
if old_init not in src:
    raise SystemExit("prepare panvk diagnostics: gralloc init anchor not found")
src = src.replace(old_init, new_init, 1)

old_fail = """   if (u_gralloc_get_buffer_basic_info(u_gralloc, in_hnd, &info) != 0) {
      mesa_loge("u_gralloc_get_buffer_basic_info failed");
      return VK_ERROR_INVALID_EXTERNAL_HANDLE;
   }
"""
new_fail = """   int gralloc_ret = u_gralloc_get_buffer_basic_info(u_gralloc, in_hnd, &info);
   if (gralloc_ret != 0) {
      const native_handle_t *handle = in_hnd->handle;
      static unsigned dump_count;
      mesa_loge("iDroid AHB import rejected: rc=%d backend=%d format=0x%x stride=%d fds=%d ints=%d",
                gralloc_ret, u_gralloc_get_type(u_gralloc), in_hnd->hal_format,
                in_hnd->pixel_stride, handle ? handle->numFds : -1,
                handle ? handle->numInts : -1);
      if (handle && dump_count++ < 12) {
         for (int i = 0; i < handle->numFds; i++)
            mesa_loge("iDroid AHB handle fd[%d]=%d", i, handle->data[i]);
         for (int base = 0; base < handle->numInts; base += 8) {
            char words[8 * 9 + 1] = {0};
            size_t used = 0;
            const int end = base + 8 < handle->numInts ? base + 8 : handle->numInts;
            for (int i = base; i < end; i++) {
               int n = snprintf(words + used, sizeof(words) - used, "%s%08x",
                                i == base ? "" : " ",
                                (unsigned)handle->data[handle->numFds + i]);
               if (n < 0 || (size_t)n >= sizeof(words) - used)
                  break;
               used += (size_t)n;
            }
            mesa_loge("iDroid AHB handle ints[%d..%d]: %s", base, end - 1, words);
         }
      }
      return VK_ERROR_INVALID_EXTERNAL_HANDLE;
   }
"""
if old_fail not in src:
    raise SystemExit("prepare panvk diagnostics: gralloc failure anchor not found")
src = src.replace(old_fail, new_fail, 1)

include_anchor = '#include <unistd.h>\n'
if include_anchor not in src:
    raise SystemExit("prepare panvk diagnostics: include anchor not found")
src = src.replace(include_anchor, include_anchor + '#include <stdio.h>\n', 1)

path.write_text(src)
PY

python3 - <<'PY'
from pathlib import Path

path = Path("src/panfrost/vulkan/panvk_vX_device.c")
src = path.read_text()

def replace_once(old, new, label):
    global src
    if old not in src:
        raise SystemExit("prepare panvk create-device diagnostics: " + label + " anchor not found")
    src = src.replace(old, new, 1)

replace_once("""   VkResult result;
   struct panvk_device *device;
""", """   VkResult result;
   const char *idroid_stage = "allocate device";
   struct panvk_device *device;
""", "stage variable")

replace_once("""   result = vk_device_init(&device->vk, &physical_device->vk, &dispatch_table,
""", """   idroid_stage = "vk_device_init";
   result = vk_device_init(&device->vk, &physical_device->vk, &dispatch_table,
""", "vk_device_init")

replace_once("""   const int dev_fd = pan_kmod_dev_is_kbase(physical_device->kmod.dev)
""", """   idroid_stage = "open/create kbase logical-device context";
   const int dev_fd = pan_kmod_dev_is_kbase(physical_device->kmod.dev)
""", "kbase context")

replace_once("""   device->kmod.vm =
      pan_kmod_vm_create(device->kmod.dev, vm_flags,
""", """   idroid_stage = "pan_kmod_vm_create";
   device->kmod.vm =
      pan_kmod_vm_create(device->kmod.dev, vm_flags,
""", "VM create")

replace_once("""   result = panvk_per_arch(init_tiler_oom)(device);
""", """   idroid_stage = "init_tiler_oom";
   result = panvk_per_arch(init_tiler_oom)(device);
""", "tiler OOM init")

replace_once("""   result = panvk_precomp_init(device);
""", """   idroid_stage = "panvk_precomp_init";
   result = panvk_precomp_init(device);
""", "precompile init")

replace_once("""   device->vk.mem_cache = vk_pipeline_cache_create(&device->vk, &cache_info, NULL);
""", """   idroid_stage = "vk_pipeline_cache_create";
   device->vk.mem_cache = vk_pipeline_cache_create(&device->vk, &cache_info, NULL);
""", "pipeline cache")

replace_once("""   result = panvk_per_arch(device_draw_context_init)(device);
""", """   idroid_stage = "device_draw_context_init";
   result = panvk_per_arch(device_draw_context_init)(device);
""", "draw context")

replace_once("""   result = panvk_meta_init(device);
""", """   idroid_stage = "panvk_meta_init";
   result = panvk_meta_init(device);
""", "meta init")

replace_once("""      result = check_global_priority(physical_device, queue_create);
""", """      idroid_stage = "check_global_priority";
      result = check_global_priority(physical_device, queue_create);
""", "global priority")

replace_once("""         result = panvk_queue_create(device, queue_create, q, &queue);
""", """         idroid_stage = "panvk_queue_create";
         result = panvk_queue_create(device, queue_create, q, &queue);
""", "queue create")

replace_once("""   result = panvk_per_arch(utrace_context_init)(device);
""", """   idroid_stage = "utrace_context_init";
   result = panvk_per_arch(utrace_context_init)(device);
""", "utrace init")

replace_once("""err_free_dev:
   vk_free(&device->vk.alloc, device);
""", """err_free_dev:
   mesa_loge("iDroid PanVK vkCreateDevice failed at %s: VkResult=%d",
             idroid_stage, result);
   vk_free(&device->vk.alloc, device);
""", "final failure log")

path.write_text(src)

path = Path("src/panfrost/vulkan/panvk_physical_device.c")
src = path.read_text()
old = """   panvk_arch_dispatch_ret(arch, create_device, result, physical_device,
                           pCreateInfo, pAllocator, pDevice);

   return result;
"""
new = """   panvk_arch_dispatch_ret(arch, create_device, result, physical_device,
                           pCreateInfo, pAllocator, pDevice);
   mesa_loge("iDroid PanVK vkCreateDevice dispatch: gpu_id=0x%llx arch=%u result=%d",
             (unsigned long long)physical_device->kmod.dev->props.gpu_id, arch, result);

   return result;
"""
if old not in src:
    raise SystemExit("prepare panvk create-device diagnostics: dispatch log anchor not found")
path.write_text(src.replace(old, new, 1))
PY
