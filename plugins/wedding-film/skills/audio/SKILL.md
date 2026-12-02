---
name: audio
description: Audio in the wedding-film pipeline - dialogue source pick and cleanup, ducking music under speech by split pieces, voice isolation, and loudness to each deliverable's target behind the user's bus limiter. Use when the user mentions speech under music, ducking, dialogue, the recorder, clipping, levels, loudness, LUFS or true peak.
---

# Audio

Read `${CLAUDE_PLUGIN_ROOT}/references/audio-method.md` and `${CLAUDE_PLUGIN_ROOT}/references/lessons.md` items 24-27.

## Dialogue
- Map the camera lines to the recorder and pick a source: `dialogue --lines lines.json --recorder <id> --out <dir>`. Each line's `start_from` says which recorder start placed it: its reference clip's, or the single `start_on_reference`. The recorder wins unless it clips (0.5 % or more) and the camera is clean. Report what is permanently clipped.
- Voice Isolation at 30 on the placed lines: `resolve_audio isolate --timeline <suffix> --track 1`.

## Speech over music
- Measure each line's speech-over-music margin on a render (target: 8 LU or more). Propose ducks per line with depths from the config, merging dips less than 1 s apart.
- After the OK and the backup: `resolve_audio duck apply --dips dips.json` splits the song clip into frame-exact pieces on alternating tracks with overlapping fades. Undo: `duck undo`. Verify on a render that every piece shows the same lag.

## Loudness
1. Targets per deliverable come from the config, confirmed at intake.
2. The user adds the main-bus limiter by hand (`${CLAUDE_PLUGIN_ROOT}/references/manual-steps.md`) and confirms the three checks.
3. `resolve_render audio`, then `qc file --audio-only --deliverable <key> --newer-than <job start>`.
4. **Verify the limiter holds on that render before raising any gain.**
5. `resolve_audio gain --delta <dB>` (from stored base volumes; idempotent; 0 restores). Re-render, re-measure, report.
- Propose any level change the user didn't ask for; never apply it silently.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: the `wedding-film` skill.
