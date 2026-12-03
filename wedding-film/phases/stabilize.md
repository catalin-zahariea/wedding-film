# Stabilization

Stabilization in the pipeline - list shaky shots, pick steadier stretches or angles, and remove existing stabilization by replacing items (the API has no off switch). Use when the user mentions shaky shots, stabilization, removing stabilization, or steadier alternatives.

Read `<skill>/references/edit-beat-method.md` section 13 and `<skill>/references/api-quirks.md` section 6. The editor's default is **no automatic stabilization**: they stabilize by hand where needed.

## Find shaky shots (offline)
- `wfrun.py motion` scans the clips in use (optical flow, about 1 min per 10 min of footage; run it in the background).
- Score each used window (badness at the 90th percentile; drones judged on jitter and roll only). List the shaky shots with timecodes.
- Fix order, only if the user wants fixes: (1) the steadiest stretch of the same clip, (2) the same moment from another angle, (3) only for clearly shaky shots, another shot from the same camera and subject. Never swap across people: before the ceremony the cameras follow different people. Cut positions don't move.

## Remove stabilization (after the OK and the backup)
- The API can't turn it off. `resolve_edit stab-off apply --items <items.json>` replaces each item without `Stabilize()`, keeping source range, speed, Inspector values, colour and markers. The manual alternative: Inspector > Video > Stabilization off, about 10 s per clip.
- `stab-off apply --all` takes every V1/V2 item with source media instead of a list, for when all stabilization must go. Its undo cannot know which of those items were stabilized, so it leaves them unstabilized and lists them: say so in the plan, and rely on the phase backup's `.drt` for a real way back.
- Each apply run writes its own undo log in `<backup root>/changes/`; a second run skips items already replaced. `stab-off undo` reverts the newest run only; an older run needs `undo --log <its file>`.
- Do this BEFORE the grade: replacing an item wipes its grade.
- Report: items replaced, any whose source moved one 50p frame (re-check lip sync if they carry camera sound), and the list of timecodes for the user's full-screen check.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
