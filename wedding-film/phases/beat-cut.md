# Edit polish and beat re-cut

Edit polish in the pipeline - remove repeated shots, re-cut a party montage with in-sync voice lines, and re-cut every cut to the music (accents on slow songs, beats on fast ones), measured against a random-cut baseline on a real render. Use when the user asks to re-cut to the beat, tighten cuts on the music, fix repeated shots, or make a montage more dynamic.

Read `<skill>/references/edit-beat-method.md` sections 9-12 and `<skill>/references/lessons.md` items 14-23. Order: structural changes (shots removed or added, montage, song transitions) come before the global re-cut, so one re-cut snaps everything.

## Repeated content and picture fixes
- List every shot of the subject with timecodes and thumbnails (`sheets snapshot` / `sheets range`), mark near-identical pairs, suggest keepers for variety, and show how the freed time is filled on the music. Scan for black gaps.
- Verify each finding on a rendered frame. Apply only what the user picked, per timeline; say so if an instruction doesn't fit a timeline's footage.

## Montage
- Write a montage spec on the grid and run `montage plan`: stepped speed pieces, holds on key moments, bursts at phrase ends.
- Voice candidates: `voices search --from <HH:MM>` (bursts plus a transcript; clean voices beat buried crowd roars).
- Show an offline preview (`montage preview`), the voice shortlist and an extras reel. Report any deviation from the user's numbers (line lengths, growth) before applying. A length change ripples the rest of the film, with markers.

## Beat re-cut
1. Measure: a Resolve audio render (`resolve_render audio`), then `cutsync table` gives the before table with the random-cut baseline (report phrase and downbeat hits too).
2. Plan: `cutsync plan --skip-songs <songs already cut on the grid>` (roll edits within the configured maximum, 1 frame early on slow songs, steady footage only, dialogue cuts untouched). Show the table and the reasons cuts were left alone.
3. After the OK and the backup: `resolve_edit recut apply --plan ...`. A move that fails half-way is put back and reported; a second apply of the same plan does nothing (the same moves, even from a copy under another name; a plan file rewritten with other moves is applied on top of the earlier run and says so). Undo: `recut undo` reverses the newest run's logged moves (an older run: `recut undo --log <file>`).
4. Verify on a fresh render with the after table, and report both.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
