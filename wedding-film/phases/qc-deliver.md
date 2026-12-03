# QC and delivery

QC and delivery in the pipeline - check renders (format, duration, loudness, true peak, black and frozen frames, titles, beat sync), set up and verify delivery jobs, and render deliverables only on request by their own job IDs. Use when the user asks to check, QC, export, render, deliver or re-render the films.

Follow `<skill>/references/qc-checklist.md` item by item; report each check as passed, failed (with the number) or not run.

## Delivery jobs
- `resolve_render delivery-setup` adds one job per deliverable (format from the config) and starts nothing. `--test` adds separate test jobs (names end in ` - test`) that render 10 s of each to `_test`, for checking the format with ffprobe, then deletes them. The real delivery jobs are left as they are.
- It stops on a `delivery.codec` it has no render format for (h264 and h265 only), before touching any job. It prints a `NOTE:` line for each delivery setting it does not put in the job (`bitrate` other than auto, `audio_bitrate_kbps`, `letterbox`): pass those to the user as steps to set by hand on the Deliver page.
- `resolve_render delivery-check`: every job's MarkIn/MarkOut must cover the whole current timeline. A job made before an edit keeps its old range and cuts the end off. Fix it with `delivery-reset-range --deliverable <key>`, only with the user's OK.

## Rendering (only when the user asks)
- Confirm first: the limiter is on each timeline, playback frame rate set, the user's viewing pass.
- `resolve_render delivery-render --deliverable <key> ...` starts only those job IDs (never the whole queue) and prints the start time. Run it in the background: a full render outlasts the shell's time limit. An existing file is renamed `<name>.prev.<ext>` first; if the render fails it is put back, and after a good render it stays until the user has checked the new file (then delete it, with their OK). `--timeout <s>` stops our render after that long (checks default to 30 min; deliveries wait without a limit).

## QC of each file
- `qc file --deliverable <key> --expected <timeline seconds> --newer-than <start time> --titles <s,s,...>`: it refuses a stale file. Duration must equal the timeline; format and colour tags; video bitrate under `delivery.bitrate` when it isn't auto, AAC bitrate at least 85 % of `delivery.audio_bitrate_kbps`; loudness and true peak within targets; black and frozen stretches only where planned; a title sheet to look at.
- Beat sync on the render for films that were re-cut (`cutsync table`).
- List for the user: stabilized and punched-in shots to check at full screen, and the full viewing pass.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
