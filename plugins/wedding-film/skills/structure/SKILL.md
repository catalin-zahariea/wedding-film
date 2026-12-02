---
name: structure
description: Phases 1-5 of the wedding-film pipeline - clock sync of cameras and recorder, ceremony transcript and line picks, Resolve project setup, and the structure plan with a music brief. Use when the user asks to sync cameras, find the best ceremony lines, set up the Resolve project, or plan the films' structure.
---

# Sync, lines, setup, structure

Read `${CLAUDE_PLUGIN_ROOT}/references/edit-beat-method.md` sections 2-5 first.

## Clock sync (offline)
- Cameras with audio and recorders: `wfrun.py clocksync` (run it in the background; it takes minutes). Report per camera the offset (median of accepted matches), the agreeing matches and their IQR, and the outliers. For the recorder: its start on the reference clock, what it misses, each file's `status`, and its start per reference clip (`by_reference_clip`). If those differ, say by how much and which clip holds the vows. `drift`, `dropouts` and `steps` mean one start does not place the whole file. Show the per-window starts and the segment map, and place lines by segment (`edit-beat-method.md` §2). A camera with `offset_s` None has matches that all disagree: show the candidates and ask.
- Cameras without audio (drones): `wfrun.py sheets pairs --camera <id> [--guess-offset s]` makes paired frames. The user confirms two or more shared moments; write them to `<work>/sync/visual_pairs.json` and run `clocksync --visual`. Accuracy is about +-1 s.
- Write offsets into the config only after the user has seen them. When a recorder's per-clip starts differ, write them as `starts_by_reference_clip` (clip name without extension: start), as well as `start_on_reference`.

## Transcript and lines (offline)
- `wfrun.py voices transcribe --file <cleanest ceremony audio>`. Build the ceremony's structure from it, confirm key moments in picture, rank the strongest lines in groups with a trailer flag, and propose a voice arc per film. Whisper timestamps are +-0.3 s: every line must be listened to.

## Resolve setup (after the OK; a NEW project, never the user's working one)
- `resolve_build setup --markers <markers.json>` with Resolve's Python: settings, bins per camera and day section, media imported, clip markers (red key moments, yellow sections, green lines).
- Tell the user to set the playback frame rate by hand.

## Structure plan
- Sections with target times, picture, voice and music cue; which sections flex first; a music brief (length, feel, tempo, where a swell or drop must land). The trailer is cut from the Highlight's selects. Wait for approval.

## How to run the tools
- Analysis: `<tools.python> ${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py <module> --config <work>/wedding.toml ...`; Resolve modules (`resolve_*`) with `<tools.resolve_python>`. `PYTHONIOENCODING=utf-8`.
- Ground rules: the `wedding-film` skill.
