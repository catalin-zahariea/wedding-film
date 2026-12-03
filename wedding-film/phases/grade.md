# Grade

Colour in the pipeline - per-shot CDL camera match plus a look LUT fitted to a reference, gated by a black-clamp test and checked on per-frame scopes and Resolve renders. Use when the user talks about the grade, colour, look, a reference film, skin tones, exposure, contrast, matching cameras, or removing colour correction.

Read `<skill>/references/grade-method.md` (all of it) and `<skill>/references/lessons.md` items 28-37 before showing anything. Every past rejection came from a measurement fault, not a taste change.

## Order and gates
1. **Last in the picture work:** after every edit and stabilization change, because replacing items wipes grades.
2. **Questions** (grade-method section 1) in one message: numbers for face luma, blacks, white roll-off, contrast, skin, night; which reference; hand edits to keep. If a grade was removed before, ask why.
3. **Reference:** sample many frames (`grade reference --frames <folder of stills or a video>`). From a website, use the browser canvas; if a bot check appears, the user clears it.
4. **Measure our frames** from a live snapshot: `resolve_backup --tag grade_measure --snapshot-only` (it prints the folder it used), then `grade measure --snapshot <that folder>/live_snapshot.json`.
5. **Fit:** `grade fit --reference ... --name <look name>`. With a face-luma target in the config, read the fit log's face line: "mids moved" (target reached), "NOT reached" (the reference and the target disagree: ask which wins) or "NOT fitted" (too few shots with faces). Then:
   - `grade clamp --cdl ...` must show no shot over the black-clip limit;
   - `grade scopes --cdl ...` gives the table per camera and time group (median per-frame p1/p10/p50/p90/p99, IQR, faces, skin hue/sat), before and after;
   - `grade preview --cdl ... --out sheet.jpg` gives ungraded | graded on the same frames.
6. **Preview gate:** show the sheet, the scope table and the clamp count. Wait for the OK.
7. **Apply** after the backup (`.drp` + CDL JSON): `resolve_grade --mode <look name>`; undo with the previous name or `reset`. It grades the deliverables' timelines only and lists the ones it left alone; any other timeline (a test duplicate, an older version) needs `--timelines <suffix,...>`. Restate the timelines in the plan before running it.
8. **Resolve check:** `grade.check_frames` frames (24-32) from Resolve (`resolve_render frames`) compared with the same table. The offline model has run optimistic.
9. **Glow, grain, vignette:** manual steps with exact settings (`<skill>/references/manual-steps.md`).
10. Re-render deliverables only when asked.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
