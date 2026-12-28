#!/usr/bin/env python3
"""Apply the narrowly scoped v0.13 PanVK range-cap experiment."""

from pathlib import Path

source = Path("work/src/reims-vgpu/crates/reims-vgpu-vulkan/src/rt_platform/copied.rs")
text = source.read_text()
old = "const MAX_RANGES: usize = 16;"
new = "const MAX_RANGES: usize = 64;"
if text.count(old) != 1:
    raise SystemExit(f"expected exactly one upstream MAX_RANGES=16, found {text.count(old)}")
text = text.replace(old, new, 1)

anchor = "    #[test]\n    fn blit_ranges_coalesce_clamp_and_fall_back_independently()"
test = """    #[test]
    fn sync_ranges_keep_more_than_sixteen_disjoint_runs() {
        let mut ranges = Ranges::EMPTY;
        for run in 0..17 {
            let start = run * 2 * CHUNK;
            ranges.add(start..start + CHUNK);
        }
        assert!(matches!(&ranges, Ranges::Known(runs) if runs.len() == 17));
        let visited: Vec<_> = ranges
            .chunks(&Ranges::EMPTY, 34 * CHUNK)
            .flatten()
            .collect();
        assert_eq!(visited, (0..34).step_by(2).collect::<Vec<_>>());
    }

"""
if text.count(anchor) != 1:
    raise SystemExit("could not uniquely locate the upstream range fallback test")
text = text.replace(anchor, test + anchor, 1)
source.write_text(text)
print("Applied v0.13 range-cap experiment: MAX_RANGES 16 -> 64")
