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
package_count = text.count('package="dev.idroid.panel"')
if package_count != 1:
    raise SystemExit(f"expected exactly one base Android package declaration, found {package_count}")
text = text.replace('package="dev.idroid.panel"', 'package="dev.idroid.panel.panvk"', 1)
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
    '                if (a.driver == Driver.PANVK) {\n'
    '                    cmd.add("--no-frame-boost");\n'
    '                    cmd.add("--env");\n'
    '                    cmd.add("PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1");\n'
    '                }\n'
    '                cmd.addAll(hostFlags(home));\n',
    1,
)
gpu.write_text(gpu_text, encoding="utf-8")
if gpu_text.count('cmd.add("--no-frame-boost")') != 1:
    raise SystemExit("PanVK Lab must disable exactly one explicit host frame boost")
if gpu_text.count('cmd.add("PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1")') != 1:
    raise SystemExit("PanVK Lab must enable the documented Mali external-memory import path exactly once")

# The pinned iDroid v0.13 host predates the build-tools branch's no-frame-boost
# switch. Add it here to the actual checked-out host sources, not just the APK args.
gpu_perf = root / "gpu/host/gpu_perf.hpp"
perf_source = gpu_perf.read_text(encoding="utf-8")
perf_source = replace_once(
    perf_source,
    "  explicit GpuPerf(void (*say)(const char* fmt, ...)) : say_(say) { defaults(); }\n",
    "  explicit GpuPerf(void (*say)(const char* fmt, ...)) : say_(say) { defaults(); }\n"
    "  void set_frame_boost_enabled(bool enabled) {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    frame_boost_enabled_ = enabled;\n"
    "  }\n",
    "GpuPerf frame-boost setter",
)
perf_source = replace_once(
    perf_source,
    "  void init() {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    plan_locked();\n"
    "  }\n",
    "  void init() {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    if (!frame_boost_enabled_) {\n"
    "      say_(\"the CPU placement: explicit frame-thread nice/affinity boost disabled; ADPF hints remain enabled\");\n"
    "      return;\n"
    "    }\n"
    "    plan_locked();\n"
    "  }\n",
    "GpuPerf disabled init",
)
perf_source = replace_once(
    perf_source,
    "    if (!hold) {\n"
    "      pending_scan_.store(true, std::memory_order_relaxed);\n"
    "      return;\n"
    "    }\n"
    "    const auto now = seams_.now();\n",
    "    if (!hold) {\n"
    "      pending_scan_.store(true, std::memory_order_relaxed);\n"
    "      return;\n"
    "    }\n"
    "    if (!frame_boost_enabled_) {\n"
    "      const auto now = seams_.now();\n"
    "      last_refresh_ns_.store(std::chrono::duration_cast<std::chrono::nanoseconds>(\n"
    "          now.time_since_epoch()).count(), std::memory_order_relaxed);\n"
    "      pending_scan_.store(false, std::memory_order_relaxed);\n"
    "      if (hint) hint->offer_threads(seams_.threads());\n"
    "      return;\n"
    "    }\n"
    "    const auto now = seams_.now();\n",
    "GpuPerf no-boost placement path",
)
perf_source = replace_once(
    perf_source,
    "  bool boost_tid(int32_t tid, int nice_val, bool pin_p, Refusal* refused = nullptr) {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    plan_locked(allowed_cache_fresh_locked());\n",
    "  bool boost_tid(int32_t tid, int nice_val, bool pin_p, Refusal* refused = nullptr) {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    if (!frame_boost_enabled_) return true;\n"
    "    plan_locked(allowed_cache_fresh_locked());\n",
    "GpuPerf no-boost direct thread placement",
)
perf_source = replace_once(
    perf_source,
    "  bool place_thread(int32_t tid, const std::string& comm) {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    plan_locked(allowed_cache_fresh_locked());\n",
    "  bool place_thread(int32_t tid, const std::string& comm) {\n"
    "    std::lock_guard<std::mutex> hold(lock_);\n"
    "    if (!frame_boost_enabled_) return true;\n"
    "    plan_locked(allowed_cache_fresh_locked());\n",
    "GpuPerf no-boost client thread placement",
)
perf_source = replace_once(
    perf_source,
    "  GpuPlan plan_{};\n",
    "  GpuPlan plan_{};\n"
    "  bool frame_boost_enabled_ = true;\n",
    "GpuPerf frame-boost state",
)
gpu_perf.write_text(perf_source, encoding="utf-8")

gpu_host = root / "gpu/host/gpu-host.cpp"
host_source = gpu_host.read_text(encoding="utf-8")
host_source = replace_once(
    host_source,
    "bool g_frame_hint = true;  // --no-frame-hint: no performance hint session (frame_hint.hpp)\n",
    "bool g_frame_boost = true;  // --no-frame-boost: leave CPU scheduling to Android\n"
    "bool g_frame_hint = true;  // --no-frame-hint: no performance hint session (frame_hint.hpp)\n",
    "gpu-host frame-boost option",
)
host_source = replace_once(
    host_source,
    "    perf_.init();\n",
    "    perf_.set_frame_boost_enabled(g_frame_boost);\n"
    "    perf_.init();\n",
    "gpu-host frame-boost initialization",
)
host_source = replace_once(
    host_source,
    "    } else if (!strcmp(argv[arg], \"--no-frame-hint\")) {\n"
    "      g_frame_hint = false;\n",
    "    } else if (!strcmp(argv[arg], \"--no-frame-boost\")) {\n"
    "      g_frame_boost = false;\n"
    "    } else if (!strcmp(argv[arg], \"--no-frame-hint\")) {\n"
    "      g_frame_hint = false;\n",
    "gpu-host no-frame-boost argument",
)
host_source = replace_once(
    host_source,
    "            \"                [--trace-frames] [--trace-pipelines] [--no-frame-hint] [--no-guest-work-hint]\\n\"\n",
    "            \"                [--trace-frames] [--trace-pipelines] [--no-frame-boost] [--no-frame-hint] [--no-guest-work-hint]\\n\"\n",
    "gpu-host usage synopsis",
)
host_source = replace_once(
    host_source,
    "            \"  --no-frame-hint  no performance hint session of this process's threads, which each frame's\\n\"\n",
    "            \"  --no-frame-boost disable explicit frame-thread nice -8 and P-core affinity; keep ADPF hints\\n\"\n"
    "            \"  --no-frame-hint  no performance hint session of this process's threads, which each frame's\\n\"\n",
    "gpu-host no-frame-boost help",
)
gpu_host.write_text(host_source, encoding="utf-8")
print("Added a real PanVK-only --no-frame-boost switch; ADPF frame hints remain enabled.")

# The 2026-12-29 device logs showed host MemAvailable falling to ~0.9 GiB
# while the guest retained several suspended apps. Keep more Android headroom
# in this Mali-only lab build: shed on-demand extensions below 18%, and enter
# the severe guest-memory policy below 11% (one suspended app, no helpers).
proc = root / "kernel/proc.cpp"
proc_source = proc.read_text(encoding="utf-8")
proc_source = replace_once(
    proc_source,
    "  ShedLevels l{12, 12, 6, 3};\n",
    "  ShedLevels l{18, 12, 11, 5};\n",
    "PanVK Lab host-memory pressure thresholds",
)
proc_source = replace_once(
    proc_source,
    "  // Floors in bytes: with a MemTotal of 10 GB or more, 12% and 6% are already above them.\n",
    "  // Floors in bytes: with a MemTotal of 10 GB or more, 18% and 11% are already above them.\n",
    "PanVK Lab memory floor comment",
)
proc_source = replace_once(
    proc_source,
    "// (widget and poster .appex processes, which launchd starts again when asked) below 12%,\n"
    "// and non-core system daemons below 6%. Core daemons (including iDroid's own installer and\n",
    "// (widget and poster .appex processes, which launchd starts again when asked) below 18%,\n"
    "// and non-core system daemons below 11%. Core daemons (including iDroid's own installer and\n",
    "PanVK Lab memory-pressure policy documentation",
)
proc.write_text(proc_source, encoding="utf-8")

proc_header = root / "kernel/proc.h"
header_source = proc_header.read_text(encoding="utf-8")
header_source = replace_once(
    header_source,
    "12% where memory is ample",
    "18% where memory is ample",
    "PanVK Lab on-demand threshold comment",
)
header_source = replace_once(
    header_source,
    "(about 7.5 GB of MemTotal, 12% being under 0.9 GB) the guest starts giving memory back",
    "(about 7.5 GB of MemTotal, 18% being under 1.35 GB) the guest starts giving memory back",
    "PanVK Lab memory-headroom explanation",
)
header_source = replace_once(
    header_source,
    "  long severe_pct;       // below it, WebKit helpers and non-core daemons (6%, 600 MB at least,\n",
    "  long severe_pct;       // below it, WebKit helpers and non-core daemons (11%, 600 MB at least,\n",
    "PanVK Lab severe threshold comment",
)
proc_header.write_text(header_source, encoding="utf-8")

locktest = root / "tests/host/locktest.cpp"
test_source = locktest.read_text(encoding="utf-8")
replacements = [
    ("// Levels by host memory: unchanged where it is ample, floored in bytes on an 8 GB phone.", "// Levels by host memory: earlier on-demand shedding, with interactive extensions retained until 12%."),
    ("check_budget(16000000, 1600000, 0, 0, 0, 8);", "check_budget(16000000, 1600000, 0, 0, 0, 16);"),
    ("check_budget(16000000, 960000, 0, 0, 0, 8);  // exactly 6%", "check_budget(16000000, 960000, 0, 0, 0, 16);  // below the 11% severe threshold"),
    ("check_budget(7594836, 1139225, 0, 0, 0, 8);  // 15% on an 8 GB host is below the 1.2 GB floor", "check_budget(7594836, 1139225, 0, 0, 0, 8);  // 15% is below the 18% lab threshold"),
    ("check_budget(15447572, 2317135, 0, 0, 0, 0);", "check_budget(15447572, 2317135, 0, 0, 0, 8);"),
    ("if (big.ondemand_pct != 12 || big.interactive_pct != 12 || big.severe_pct != 6 ||\n        mid.ondemand_pct != 12 || mid.interactive_pct != 12 || mid.severe_pct != 6)", "if (big.ondemand_pct != 18 || big.interactive_pct != 12 || big.severe_pct != 11 ||\n        mid.ondemand_pct != 18 || mid.interactive_pct != 12 || mid.severe_pct != 11)"),
    ('printf("shed_levels(16 GB, 12 GB): FAILED (expected the original 12/12/6)\\n");', 'printf("shed_levels(16 GB, 12 GB): FAILED (expected PanVK Lab 18/12/11)\\n");'),
    ("if (small.ondemand_pct != 17 || small.interactive_pct != 12 || small.severe_pct != 9)", "if (small.ondemand_pct != 18 || small.interactive_pct != 12 || small.severe_pct != 11)"),
    ('printf("shed_levels(8 GB): FAILED (got %ld/%ld/%ld, expected 17/12/9)\\n", small.ondemand_pct,', 'printf("shed_levels(8 GB): FAILED (got %ld/%ld/%ld, expected 18/12/11)\\n", small.ondemand_pct,'),
    ("// A 16 GB host still keeps WebKit until 6%.", "// A 16 GB PanVK Lab host keeps WebKit until the 11% severe threshold."),
    ("if (proc::shed_tier(webkit, 8, big) != -1 || proc::shed_tier(webkit, 5, big) != 1)", "if (proc::shed_tier(webkit, 12, big) != -1 || proc::shed_tier(webkit, 8, big) != 1)"),
    ('printf("shed_tier(16 GB, WebKit at 8%% and 5%%): FAILED\\n");', 'printf("shed_tier(16 GB, WebKit at 12%% and 8%%): FAILED\\n");'),
    ("// Low memory (< ondemand_pct = 12% on 12 GB): drop to 4 user apps (>=45s), 0 helpers.", "// Low memory (< severe_pct = 11% on 12 GB): keep 1 suspended app (>=15s), 0 helpers."),
    ("if (low12.keep_suspended_apps != 4 || low12.keep_suspended_helpers != 0 ||\n          low12.min_suspended_ns != 45 * kSec)", "if (low12.keep_suspended_apps != 1 || low12.keep_suspended_helpers != 0 ||\n          low12.min_suspended_ns != 15 * kSec)"),
    ("bg_tight.min_suspended_ns != 60 * kSec)", "bg_tight.min_suspended_ns != 45 * kSec)"),
    ("// Severe memory (< severe_pct = 6% on 12 GB): emergency floor keeps 1 app (>=15s), 0 helpers.", "// Severe memory (< severe_pct = 11% on 12 GB): keep 1 app (>=15s), 0 helpers."),
]
for old,new in replacements:
    if test_source.count(old)!=1:
        raise SystemExit(f"locktest anchor count {test_source.count(old)} for {old[:90]!r}")
    test_source=test_source.replace(old,new,1)
locktest.write_text(test_source, encoding="utf-8")

procsignal = root / "tests/host/procsignaltest.cpp"
signal_source = procsignal.read_text(encoding="utf-8")
signal_source = replace_once(
    signal_source,
    "const p::ShedLevels levels = p::shed_levels(7594836);  // 8 GB: severe 9%, critical 4%",
    "const p::ShedLevels levels = p::shed_levels(7594836);  // 8 GB PanVK Lab: severe 11%, critical 5%",
    "PanVK Lab procsignal threshold comment",
)
signal_source = replace_once(
    signal_source,
    "host_memory(10);  // low, not yet severe (under 9% with this much memory)",
    "host_memory(12);  // low, but above the 11% severe threshold",
    "PanVK Lab procsignal low-memory test",
)
procsignal.write_text(signal_source, encoding="utf-8")

# The upstream 64 MiB Private-pool patch was measured on Adreno 840. Keep its
# larger allocation unit for 3x surfaces, but use one warm reserve and a 3 s
# quiet window in PanVK Lab to limit Mali shared-memory retention.
pool_patch = root / "gpu/patches/metal2vulkan/Runtime-raise-Private-pool-unit-to-64-MiB-keep-2-res.patch"
pool_source = pool_patch.read_text(encoding="utf-8")
pool_source = replace_once(
    pool_source,
    "Subject: [PATCH] Runtime: raise Private pool unit to 64 MiB, keep 2 reserve\n units, and widen quiet timeout\n",
    "Subject: [PATCH] PanVK Lab: keep 64 MiB Private units, 1 reserve, 3 s quiet timeout\n",
    "PanVK Lab private-pool patch subject",
)
pool_source = replace_once(
    pool_source,
    "at 16 MiB), keep 2 wholly free Private reserve units while active\n"
    "(still reclaiming to 1 under Pass::Quiet / Pass::Short and 0 when no\n"
    "blocks are live), widen QUIET_NANOS to 10 s, bump replay\n",
    "at 16 MiB), keep 1 wholly free Private reserve unit while active\n"
    "(still reclaiming to 1 under Pass::Quiet / Pass::Short and 0 when no\n"
    "blocks are live), set QUIET_NANOS to 3 s for PanVK Lab, bump replay\n",
    "PanVK Lab private-pool rationale",
)
pool_source = replace_once(
    pool_source,
    "+pub(crate) const PRIVATE_RESERVE_UNITS: usize = 2;\n",
    "+pub(crate) const PRIVATE_RESERVE_UNITS: usize = 1;\n",
    "PanVK Lab private reserve count",
)
pool_source = replace_once(
    pool_source,
    "+/// The quiet time, in nanoseconds of [`host_time`](crate::host_time): 10 seconds. Once the device\n",
    "+/// The quiet time, in nanoseconds of [`host_time`](crate::host_time): 3 seconds. Once the device\n",
    "PanVK Lab private-pool quiet comment",
)
pool_source = replace_once(
    pool_source,
    "+/// held after 10 quiet seconds; the clock runs only while nothing is in flight, so no device's\n",
    "+/// held after 3 quiet seconds; the clock runs only while nothing is in flight, so no device's\n",
    "PanVK Lab private-pool retention comment",
)
pool_source = replace_once(
    pool_source,
    "+pub(crate) const QUIET_NANOS: u64 = 10_000_000_000;\n",
    "+pub(crate) const QUIET_NANOS: u64 = 3_000_000_000;\n",
    "PanVK Lab private-pool quiet interval",
)
pool_source = replace_once(
    pool_source,
    "// Once Private holds a live block, active reserve grows to PRIVATE_RESERVE_UNITS (2).",
    "// Once Private holds a live block, active reserve grows to PRIVATE_RESERVE_UNITS (1).",
    "PanVK Lab private-pool test comment",
)
pool_patch.write_text(pool_source, encoding="utf-8")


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
