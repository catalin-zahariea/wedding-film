# Titles and fades

Titles and fades in the pipeline - propose open-licence font pairings as mock-ups on the real frames, build editable Fusion title comps, place them on V3, and make fades to and from black as dissolves. Use when the user asks about titles, fonts, the names card, the date line, end card, or fades from or to black.

Read `<skill>/references/edit-beat-method.md` section 14 and `<skill>/references/taste-defaults.md` (Titles).

## Titles
1. After the grade, so colours are picked from the graded frame.
2. Propose 2-3 font pairings, free for commercial use (OFL or similar): a refined high-contrast serif with a light script, or spaced small caps. Show each as a still mock-up over the real frame each title sits on. Colour, size and position come from the shot underneath, away from faces and busy areas; subtle tracking; soft shadow or none; slow, gentle fades or blur.
3. Fonts: ask before downloading any font. New fonts need a per-user install and a **Resolve restart**, or the render fails; that is the user's step.
4. Write the titles spec (wording in the title language from the config) and run `titles --spec titles.json` to write the comps. After the backup, `resolve_build titles --timeline <suffix>` places them on V3. The insert fails if any video track is locked. A re-run replaces this skill's earlier titles of the same ids; `resolve_build titles undo --timeline <suffix>` removes the newest run's. A title that can't be moved to V3 or whose comp doesn't load is deleted again and reported, a busy V3 range is left alone, and the run fails if the timeline's end moved.
5. Check every title with 1-frame TIFF renders (`resolve_render frames`): the still export only grabs V1.

## Fades
- Picture fades are Cross Dissolves against black: `resolve_edit fade apply --at <frame> --edge start|end --frames <n>`. Never SetFades on video (not saved). Music fades in step; about 1 s of silent black at the very end.
- Prove a new fade survives save, close and reopen on a copy.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `<skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: `<skill>/SKILL.md`.
