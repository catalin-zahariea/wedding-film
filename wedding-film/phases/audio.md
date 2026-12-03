# Audio

Audio in the pipeline - dialogue source pick and cleanup, ducking music under speech by split pieces, voice isolation, and loudness to each deliverable's target behind the user's bus limiter. Use when the user mentions speech under music, ducking, dialogue, the recorder, clipping, levels, loudness, LUFS or true peak.

Read `<skill>/references/audio-method.md` and `<skill>/references/lessons.md` items 24-27.

## Dialogue
- Map the camera lines to the recorder and pick a source: `dialogue --lines lines.json --recorder <id> --out <dir>`. Each line's `start_from` says which recorder start placed it: its reference clip's, or the single `start_on_reference`. The recorder wins unless it clips (0.5 % or more) and the camera is clean. Report what is permanently clipped.
- Voice Isolation at 30 on the placed lines: `resolve_audio isolate --timeline <suffix> --track 1`.

## Speech over music
- Measure each line's speech-over-music margin on a render (target: `audio.speech_margin_lu`, 8 LU or more). Propose ducks per line with depths from the config, merging dips less than `audio.duck_merge_gap_s` (1 s) apart. In the dips file a dip gives either `"db"` or a `"kind"` (voice, vows, over_loud_music, ambient, punctuation), whose depth the script takes from `audio.duck_db`; `rec0`/`rec1` already include the lead and tail (`audio.duck_lead_s`, `audio.duck_tail_s`), which the script does not add.
- After the OK and the backup: `resolve_audio duck apply --dips dips.json` splits the song clip into frame-exact pieces on alternating tracks with overlapping fades. Undo: `duck undo`. Verify on a render that every piece shows the same lag.
- A second `apply` does nothing while `<dips>_original.json` exists: to change the dips, `undo` first, then apply the new file. Dips closer together than the fade, or shorter than it, are refused before the song is touched: merge them.

## Loudness
1. Targets per deliverable come from the config, confirmed at intake.
2. The user adds the main-bus limiter by hand (`<skill>/references/manual-steps.md`) and confirms the three checks.
3. `resolve_render audio`, then `qc file --audio-only --deliverable <key> --newer-than <job start>`.
4. **Verify the limiter holds on that render before raising any gain.**
5. `resolve_audio gain --delta <dB>` (from stored base volumes; idempotent; 0 restores). Re-render, re-measure, report.
- Propose any level change the user didn't ask for; never apply it silently.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
