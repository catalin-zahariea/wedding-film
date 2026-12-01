---
name: assemble
description: Phase 7 of the wedding-film pipeline - build the Highlight, Trailer and Ceremony timelines from shot lists, with songs, voice lines and beat markers, after checking that rebuilding loses no hand edits. Use when the user asks for a rough cut, an assembly, or to build or rebuild a timeline.
---

# Assembly

Read `${CLAUDE_PLUGIN_ROOT}/references/edit-beat-method.md` sections 7-8 and `${CLAUDE_PLUGIN_ROOT}/references/api-quirks.md` sections 2-5.

## Mode check first
- If the timeline exists already, run `resolve_build guard --edl <edl.json> --timeline <suffix>`. Any difference means hand edits or changes that only exist live. Then refuse the rebuild, set `mode.locked_in_place = true` with the reason, tell the user what a rebuild would have lost, and work in place from now on.

## Build (build mode only)
1. Write the shot list as an EDL JSON (`{"name", "events": [{"track", "clip", "src_in", "dur", "rec", "speed"}]}`) from the structure plan, the line picks and the grid. Cuts on the music; 50 % slow motion only on 50p sources and key moments.
2. Preview offline first: storyboard (`sheets snapshot`), `montage preview` for music sections.
3. Back up (`resolve_backup --tag <phase>_before`), then `resolve_build build --edl ...` creates a NEW timeline. Versions sit side by side; an old one is deleted only after the user checked the new one, with a `.drt` export first.
4. Songs: one clip per song from the original file, alternating two music tracks. Then `resolve_edit markers apply` puts bar and section markers on the song clips.
5. Ceremony film: base angle with the clean audio, cut-ins for reactions or shake, drone wides, shots at least about 4 s, cuts between sentences.
6. Check: snapshot diff, 1-frame renders of new cuts, an audio render for sync. Report and ask for the next OK.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules (`resolve_*`) with `<tools.resolve_python>`: `${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: the `wedding-film` skill.
