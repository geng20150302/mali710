#!/usr/bin/env python3
"""Verify the v0.13 iDroid patch series already enables 64 chunk runs."""

from pathlib import Path

source = Path("work/src/reims-vgpu/crates/reims-vgpu-vulkan/src/rt_platform/copied.rs")
text = source.read_text()

# iDroid v0.13.0 already carries
# gpu/patches/reims-vgpu/Track-up-to-64-chunk-runs-on-each-side-of-a-copy.patch.
# Do not reapply the older 16 -> 64 experiment or inject a duplicate test.
required = {
    "64-run limit": "const MAX_RANGES: usize = 64;",
    "range-limit regression coverage": "fn chunk_runs_keep_gaps_and_limit_each_side_separately()",
    "refused-commit retry coverage": "fn pending_chunks_survive_a_refused_commit()",
}
for label, marker in required.items():
    count = text.count(marker)
    if count != 1:
        raise SystemExit(f"expected exactly one {label} marker, found {count}")

print("Verified iDroid v0.13.0 already applies the 64-chunk-run patch and regression tests.")
