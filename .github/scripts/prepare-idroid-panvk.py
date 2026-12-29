#!/usr/bin/env python3
"""Prepare a co-installable PanVK Lab build from the pinned iDroid v0.13.0 checkout."""
from pathlib import Path

root = Path.cwd()

# The pinned iDroid v0.13 host has a refactored, shared acquire-fence
# poller. Instrument that implementation here (rather than copying the
# older diag-branch display_out.hpp over the newer upstream file).
display_out = root / "gpu/host/display_out.hpp"
display_source = display_out.read_text(encoding="utf-8")

def replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"expected exactly one {label} insertion point, found {count}")
    return source.replace(old, new, 1)

display_source = replace_once(
    display_source,
    "    frames_ = presented_ = released_ = dropped_ = waited_ = 0;\n",
    "    frames_ = presented_ = released_ = dropped_ = waited_ = 0;\n"
    "    panvk_fence_polls_ = panvk_fence_wait_over_16ms_ = 0;\n"
    "    panvk_fence_poll_ns_ = panvk_fence_poll_max_ns_ = 0;\n",
    "fence counter reset",
)
display_source = replace_once(
    display_source,
    "    const auto deadline = std::chrono::steady_clock::now() + kPanvkFenceTimeout;\n"
    "    pollfd p = {fence, POLLIN, 0};\n"
    "    int waited = 0;\n",
    "    const auto fence_started = std::chrono::steady_clock::now();\n"
    "    const auto deadline = fence_started + kPanvkFenceTimeout;\n"
    "    pollfd p = {fence, POLLIN, 0};\n"
    "    int waited = 0;\n"
    "    int poll_error = 0;\n",
    "fence poll start",
)
display_source = replace_once(
    display_source,
    "      if (waited < 0 && errno == EINTR) continue;\n"
    "      break;\n"
    "    }\n"
    "    hold.lock();\n"
    "    --panvk_polling_;\n"
    "    image_released_.notify_all();\n"
    "    if (waited <= 0 || !(p.revents & POLLIN)) {\n"
    "      if (++failures_ <= 5) say_(\"the display: PanVK acquire fence did not signal (%d)\", waited);\n",
    "      if (waited < 0 && errno == EINTR) continue;\n"
    "      if (waited < 0) poll_error = errno;\n"
    "      break;\n"
    "    }\n"
    "    const uint64_t fence_wait_ns = static_cast<uint64_t>(\n"
    "        std::chrono::duration_cast<std::chrono::nanoseconds>(\n"
    "            std::chrono::steady_clock::now() - fence_started).count());\n"
    "    hold.lock();\n"
    "    --panvk_polling_;\n"
    "    ++panvk_fence_polls_;\n"
    "    panvk_fence_poll_ns_ += fence_wait_ns;\n"
    "    if (fence_wait_ns > panvk_fence_poll_max_ns_) panvk_fence_poll_max_ns_ = fence_wait_ns;\n"
    "    if (fence_wait_ns > 16'000'000) ++panvk_fence_wait_over_16ms_;\n"
    "    image_released_.notify_all();\n"
    "    if (waited <= 0 || !(p.revents & POLLIN)) {\n"
    "      if (++failures_ <= 5) say_(\"the display: PanVK acquire fence did not signal (%d, revents=%#x, errno=%d)\", waited, p.revents, poll_error);\n",
    "fence poll completion and error detail",
)
display_source = replace_once(
    display_source,
    "      say_(\"the display: %u frames to the app in %.2f s (%u presents asked, %u released, %u dropped, %u waits \"\n"
    "           \"for release, %zu held)\",\n"
    "           frames_, t - since_, presented_, released_, dropped_, waited_, held_.size() + held_ahb_.size());\n",
    "       say_(\"the display: %u frames to the app in %.2f s (%u presents asked, %u released, %u dropped, %u waits \"\n"
    "            \"for release, %zu held; PanVK acquire polls %u, poll time %.2f ms, max %.2f ms, >16 ms %u)\",\n"
    "            frames_, t - since_, presented_, released_, dropped_, waited_, held_.size() + held_ahb_.size(),\n"
    "            panvk_fence_polls_, panvk_fence_poll_ns_ / 1e6, panvk_fence_poll_max_ns_ / 1e6,\n"
    "            panvk_fence_wait_over_16ms_);\n",
    "per-second display metrics",
)
display_source = replace_once(
    display_source,
    "  int panvk_polling_ = 0;\n",
    "  int panvk_polling_ = 0;\n"
    "  uint32_t panvk_fence_polls_ = 0, panvk_fence_wait_over_16ms_ = 0;\n"
    "  uint64_t panvk_fence_poll_ns_ = 0, panvk_fence_poll_max_ns_ = 0;\n",
    "fence counter fields",
)
display_out.write_text(display_source, encoding="utf-8")
print("Injected acquire-fence wait timing into the pinned iDroid v0.13 host.")
old, new = "dev.idroid.panel", "dev.idroid.panel.panvk"

# Keep Java packages, Android authorities, socket names and private-data paths in sync.
for base_name in ("app", "kernel", "gpu", "scripts"):
    base = root / base_name
    if not base.exists():
        continue
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        try:
            original = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        changed = original.replace(old, new)
        if changed != original:
            path.write_text(changed, encoding="utf-8")

manifest = root / "app/AndroidManifest.xml"
text = manifest.read_text(encoding="utf-8")
text = text.replace('android:label="iDroid"', 'android:label="PanVK Lab"')
# The launcher icon is optional; omit it rather than referencing a framework drawable.
text = chr(10).join(line for line in text.splitlines() if "android:icon=" not in line) + chr(10)
manifest.write_text(text, encoding="utf-8")

gpu_candidates = list((root / "app/src").rglob("Gpu.java"))
if len(gpu_candidates) != 1:
    raise SystemExit(f"expected one Gpu.java, found {len(gpu_candidates)}")
gpu = gpu_candidates[0]
text = gpu.read_text(encoding="utf-8")
gpu_text = gpu.read_text(encoding="utf-8")

# PanVK Lab must not let gpu-host's explicit nice/CPU-affinity policy compete with
# Android's compositor and launcher. Keep ADPF frame hints enabled; this isolates
# the host's manual frame-thread boost as an A/B variable on Mali devices.
host_cmd = (
    '                List<String> cmd = a.command(libs, host, policy.turnip);\n'
    '                cmd.addAll(hostFlags(home));\n'
)
if gpu_text.count(host_cmd) != 1:
    raise SystemExit(f"expected exactly one runtime host command insertion point, found {gpu_text.count(host_cmd)}")
gpu_text = gpu_text.replace(
    host_cmd,
    '                List<String> cmd = a.command(libs, host, policy.turnip);\n'
    '                if (a.driver == Driver.PANVK) cmd.add("--no-frame-boost");\n'
    '                cmd.addAll(hostFlags(home));\n',
    1,
)
gpu.write_text(gpu_text, encoding="utf-8")
if gpu_text.count('cmd.add("--no-frame-boost")') != 1:
    raise SystemExit("PanVK Lab must disable exactly one explicit host frame boost")

manifest_text = manifest.read_text(encoding="utf-8")
assert f'package="{new}"' in manifest_text
assert 'android:label="PanVK Lab"' in manifest_text
assert 'android:icon=' not in manifest_text
# MUGUET_* flags belong to a separate wgpu-based application and are not
# consumed by iDroid's Metal2Vulkan runtime or the PanVK ICD.
assert "MUGUET_BC_SOFT=1" not in gpu_text
assert "MUGUET_NO_TIMELINE=1" not in gpu_text
print("Prepared co-installable PanVK Lab package without unrelated MUGUET_* flags.")

# The upstream GPU build script builds Turnip when TURNIP is unset. This
# Mali-only PanVK Lab package explicitly disables Turnip without falsifying
# Vulkan capabilities or touching the device's system driver.
build_gpu = root / "scripts/build-gpu.sh"
source = build_gpu.read_text(encoding="utf-8")

driver_start = source.index("    if [ -n \"${TURNIP:-}\" ]; then", source.index("build_driver()"))
driver_end = source.index('    if [ "${PANVK:-}"', driver_start)
driver_block = """    if [ "${TURNIP:-}" = none ]; then
        rm -f "$D/libvulkan_freedreno.so"
    elif [ -n "${TURNIP:-}" ]; then
        if [ ! -s "${TURNIP_NOTICES:-}" ]; then
            echo "TURNIP=$TURNIP needs TURNIP_NOTICES=FILE" >&2
            exit 1
        fi
        cp "$TURNIP" "$D/libvulkan_freedreno.so"
    else
        build_turnip "$D"
    fi
"""
source = source[:driver_start] + driver_block + source[driver_end:]

notice_start = source.index('        if [ -n "${TURNIP:-}" ]; then', driver_start + len(driver_block))
notice_end = source.index('        if [ "${PANVK:-}"', notice_start)
notice_block = """        if [ "${TURNIP:-}" = none ]; then
            :
        elif [ -n "${TURNIP:-}" ]; then
            echo "== Turnip (libvulkan_freedreno.so), built elsewhere"
            cat "$TURNIP_NOTICES"; echo
        else
            echo "== Mesa $(cat "$GPU_SRC/mesa/VERSION" 2>/dev/null) (Turnip, libvulkan_freedreno.so)"
            cat "$GPU_SRC/mesa/docs/license.rst"; echo
            mesa_notices "$GPU_OUT/mesa/build" "$GPU_SRC/mesa/licenses" "$GPU_SRC/mesa"
        fi
"""
source = source[:notice_start] + notice_block + source[notice_end:]
if 'if [ "${TURNIP:-}" = none ]' not in source:
    raise SystemExit("Turnip=none branch was not inserted")
build_gpu.write_text(source, encoding="utf-8")
print("Prepared Mali-only PanVK Lab package; Turnip build and notices are explicitly omitted.")
