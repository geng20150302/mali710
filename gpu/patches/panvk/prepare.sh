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
