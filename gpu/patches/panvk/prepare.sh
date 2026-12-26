#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Bounded vkCreateDevice stage diagnostics for the pinned mali-panvk source.
set -eu

python3 - <<'PY'
from pathlib import Path
import re

path = Path("src/panfrost/vulkan/panvk_vX_device.c")
src = path.read_text()

# Normalize our own instrumentation before applying it. The source checkout may already
# contain a partial diagnostic overlay from an earlier preparation step; never emit
# duplicate declarations or duplicate stage markers.
src = re.sub(r'^\s*const char \*idroid_stage = "[^"]*";\n', '', src, flags=re.M)
src = re.sub(r'^\s*idroid_stage = "[^"]*";\n', '', src, flags=re.M)
src = re.sub(r'^\s*mesa_loge\("iDroid PanVK vkCreateDevice failed at %s: VkResult=%d",\n\s*idroid_stage, result\);\n', '', src, flags=re.M)

def replace_once(old, new, label):
    global src
    if old not in src:
        raise SystemExit("prepare panvk create-device diagnostics: " + label + " anchor not found")
    src = src.replace(old, new, 1)

replace_once("""   struct panvk_device *device;
""", """   const char *idroid_stage = "allocate device";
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
""", """err_free_dev:
   mesa_loge("iDroid PanVK vkCreateDevice failed at %s: VkResult=%d",
             idroid_stage, result);
""", "final failure log")

path.write_text(src)

# PanVK kbase CSF: use the firmware-reported scoreboard count instead of a fixed 16-slot
# FLUSH_CACHE2/WAIT mask. This is the upstream iDroid #4699 fix, applied here because this
# experimental build is pinned to an older iDroid tree that predates its patch series.
kbase_path = Path("src/panfrost/lib/kmod/kbase_kmod.c")
kbase = kbase_path.read_text()
if "const unsigned scoreboard_slots =" not in kbase:
    def replace_kbase_once(old, new, label):
        global kbase
        if old not in kbase:
            raise SystemExit("prepare PanVK kbase scoreboard fix: " + label + " anchor not found")
        kbase = kbase.replace(old, new, 1)

    replace_kbase_once("""   const uint32_t cs_features = streams[0].features;
   kdev->csif = (struct drm_panthor_csif_info){
""", """   const uint32_t cs_features = streams[0].features;
   const unsigned scoreboard_slots = (cs_features >> 8) & 0xff;
   mesa_logi("kbase: CSF scoreboard slots=%u (CS_FEATURES=0x%08x)",
             scoreboard_slots, cs_features);
   if (!scoreboard_slots || scoreboard_slots > 16) {
      mesa_loge("kbase: invalid CSF scoreboard slot count (%u)", scoreboard_slots);
      return false;
   }

   kdev->csif = (struct drm_panthor_csif_info){
""", "scoreboard feature count")
    replace_kbase_once("""      .scoreboard_slot_count = (cs_features >> 8) & 0xff,
""", """      .scoreboard_slot_count = scoreboard_slots,
""", "scoreboard slot assignment")
    replace_kbase_once("""   const unsigned K = kdev->csif.cs_reg_count - 4;
   const uint64_t A = (uint64_t)K, V = (uint64_t)K + 2;
""", """   const unsigned K = kdev->csif.cs_reg_count - 4;
   const uint64_t A = (uint64_t)K, V = (uint64_t)K + 2;
   /* Wait only for scoreboards the firmware reports. */
   const uint64_t wait_all = (uint64_t)BITFIELD_MASK(kdev->csif.scoreboard_slot_count) << 16;
""", "wait mask declaration")
    replace_kbase_once("""      kbase_csf_emit(r, cs_ins(CS_OP_FLUSH_CACHE2,
                               (V << 40) | (0xffffull << 16) | (1u << 4) | 1u)); /* clean */
      kbase_csf_emit(r, cs_ins(CS_OP_WAIT, 0xffffull << 16));
""", """      kbase_csf_emit(r, cs_ins(CS_OP_FLUSH_CACHE2,
                               (V << 40) | wait_all | (1u << 4) | 1u)); /* clean */
      kbase_csf_emit(r, cs_ins(CS_OP_WAIT, wait_all));
""", "flush/wait masks")
else:
    required = [
        ".scoreboard_slot_count = scoreboard_slots,",
        "const uint64_t wait_all = (uint64_t)BITFIELD_MASK(kdev->csif.scoreboard_slot_count) << 16;",
        "CS_OP_WAIT, wait_all",
    ]
    if not all(token in kbase for token in required):
        raise SystemExit("prepare PanVK kbase scoreboard fix: partial prior application")
kbase_path.write_text(kbase)
PY
