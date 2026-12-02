# What is not tested yet

Status on 2026-12-02. "Tested" means run here and compared with a known answer from the source wedding.

## Tested (offline, on the source wedding's raw media, read-only, into the scratch folder)
- `wf.inventory`: per-camera clip counts, frame rates and minutes are identical to the original inventory.
- `wf.clocksync` audio: Cam B offset −1929.07 s (19 accepted matches). The recorder reads `steady` across its whole
  length (5 of 10 windows accepted; the other 5 found no clear match). Its start per reference clip: 17:34:49.95
  against the first ceremony clip, 17:34:50.01 against the vows clip (expected 17:34:50.03, measured against the vows
  clip in the source edit). The two clips' whole-second starts are 0.06 s apart.
  `dialogue map` placing lines by their own clip's start is tested on synthetic data only.
- `wf.clocksync` visual pairs: drone −103.0 s from the two confirmed moments.
- `wf.music`: bars, beats, phrases and accents identical (0.0 ms) to the original grid for all 5 songs.
- `wf.cutsync plan`: identical moves to the polish session's own phase 5 plans (84/84 Highlight, 27/27 Trailer).
- `wf.transitions echo`: bit-identical to the echo tail the polish session used.
- Unit tests (`tests/`): config validation, grade helpers (CDL, clamp test, floor enforcement, refit bounds, cube
  round trip, HSV), cross-correlation, music statistics, snapshot diff, Resolve-side imports and API names vs the stub.

What these matches prove: the port reproduces the source wedding's results. They don't prove the tools work on a new
wedding. The grid used that wedding's hand-checked bar hints, and the drone offset came from two moments the user had
confirmed (it checks the arithmetic, not the finding of moments).

Run it again with `python tools/acceptance.py --config research/acceptance/wedding.local.toml --expected research/acceptance/expected.json`
(the two files are local, outside git).

## Not tested
### Everything that talks to Resolve (B4 modules)
`resolve_conn`, `resolve_items`, `resolve_backup`, `resolve_render`, `resolve_grade`, `resolve_audio`, `resolve_edit`,
`resolve_build`. They follow calls that worked on the source wedding, and their method names were checked against the
API stub. But none of them has run here. **The first run belongs in a new throwaway Resolve project**, never the
working project: open it in Resolve and add `--project "<throwaway name>"` to every `wfrun.py` command (the scripts
refuse to act on any other open project, the working one included). Suggested order: connect and snapshot, backup, frames render, build a small timeline from an EDL,
replace an item, a dissolve with save-close-reopen, a duck apply/undo, grade apply/reset, a delivery-check.
New code paths worth extra care: `resolve_audio duck` (generic splitter), `resolve_edit recut` (trims via
Set*Offset), `resolve_build setup` (bins by section), `resolve_render delivery-reset-range`.

### Offline modules run only on synthetic data, or not at all
- `wf.grade measure/fit/scopes/preview` with real frames and a real reference: the fit loop is the soft method, but
  the bright look the editor asked for last was never fitted or applied.
- `wf.montage plan/preview` with a real spec (the preview code is the original; the spec format is new).
- `wf.voices search/transcribe`, `wf.dialogue` on real lines (ported unchanged apart from the config).
- `wf.motion scan` (reused the original scans for the planner check; the scanner itself wasn't re-run).
- `wf.qc file/songs` on a real delivery file; `wf.sheets` modes; `wf.titles` comps in Fusion.

### The polish pass on the source wedding
- Phases 5-10 (beat re-cut applied, stabilization off, grade, titles and fades, audio polish, QC) were not finished
  when this was built. Phase 5 was tested on copies. Lessons from those phases arrive through `/wedding-film refresh`.

### Behaviour evals
- The three cases in `wedding-film/evals/` are written but not run. `claude plugin eval` only runs plugins, so they
  are manual cases now: send `prompt.md` in a fresh session with the skill installed, and check the reply against
  each file in `graders/`.
