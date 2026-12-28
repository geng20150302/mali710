#!/usr/bin/env python3
"""Prepare a co-installable PanVK Lab build from the pinned iDroid v0.13.0 checkout."""
from pathlib import Path

root = Path.cwd()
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
# Do not point at an Android framework drawable: aapt cannot resolve it as
# an application resource on all build-tools versions. The app icon is optional.
text = text.replace('        android:icon="@mipmap/ic_launcher"\\n', '')
text = text.replace('        android:icon="@android:drawable/ic_menu_manage"\\n', '')
manifest.write_text(text, encoding="utf-8")

gpu_candidates = list((root / "app/src").rglob("Gpu.java"))
if len(gpu_candidates) != 1:
    raise SystemExit(f"expected one Gpu.java, found {len(gpu_candidates)}")
gpu = gpu_candidates[0]
text = gpu.read_text(encoding="utf-8")
needle = '                    "--env", "MESA_VK_ENABLE_SUBMIT_THREAD=1",\n'
if "MUGUET_BC_SOFT=1" not in text:
    if needle not in text:
        raise SystemExit("PanVK argument insertion point changed; refusing fuzzy edit")
    text = text.replace(
        needle,
        needle
        + '                    "--env", "MUGUET_BC_SOFT=1",\n'
        + '                    "--env", "MUGUET_NO_TIMELINE=1",\n',
        1,
    )
gpu.write_text(text, encoding="utf-8")

manifest_text = manifest.read_text(encoding="utf-8")
gpu_text = gpu.read_text(encoding="utf-8")
assert f'package="{new}"' in manifest_text
assert 'android:label="PanVK Lab"' in manifest_text
assert 'android:icon=' not in manifest_text
assert "MUGUET_BC_SOFT=1" in gpu_text and "MUGUET_NO_TIMELINE=1" in gpu_text
print("Prepared co-installable PanVK Lab package with G710 BC/timeline workarounds.")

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
