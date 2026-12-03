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
  round trip, HSV), cross-correlation, music statistics, snapshot diff, Resolve-side imports and API names vs the stub,
  and the Resolve-side scripts' own logic against a fake API (see below).
- GPU decoding (`tools.gpu`, 2026-12-03, RTX 5070 Ti, ffmpeg 9.1, synthetic clips only): `motion` scan arrays, `qc`
  analysis and `montage preview` pictures are identical with the card on and off (4K H.264, 4K 10-bit H.265, 10-bit
  4:2:2 H.265; ProRes falls back to the CPU inside ffmpeg). Motion scan about 1.3 to 1.5x faster, QC about 1.3x.
  Whisper large-v3 loads on CUDA. Not yet timed on a real wedding's cards.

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
Set*Offset), `resolve_build setup` (bins by section), `resolve_render delivery-reset-range`, `resolve_grade`
choosing its timelines (the deliverables' by default, matched by name ending).

Their own logic (apply twice, undo twice, failures half-way, clean-up after a failed render) is checked against a
fake of the API in `tests/test_resolve_fake.py`, `test_resolve_undo.py` and `test_resolve_build.py`. These
assumptions about Resolve itself are not, and the throwaway run should check each one:
- `GetCurrentRenderFormatAndCodec()` returns `{"format", "codec"}`, and setting them back restores the user's choice.
- Render `MarkIn`/`MarkOut` don't move the timeline's own In/Out marks; `SelectAllFrames: True` clears a 1-frame range.
- `GetEndFrame()` is exclusive (one past the last frame), as `delivery-check` assumes.
- A job's status reads `Rendering` while it renders, and `StopRendering()` leaves it `Cancelled`.
- `DeleteClips` removes a transition item (fade undo); `MoveItems` moves a Fusion title to V3.
- `SetLeftOffset`/`SetRightOffset` return False and change nothing when refused (re-cut puts a half move back).
- Inspector values read the same right after a build as later (the guard compares them with the build snapshot).
- `stab-off undo` re-stabilizes with default settings, not the original ones (the API can't read them).
- A main-bus limiter is invisible to the API: the guard can't see it, and a rebuilt timeline doesn't carry it.
- `MediaPool.DeleteTimelines([tl])` returns True and removes a timeline that `build` created a moment earlier (a failed
  build deletes its own half-built timeline); `CreateEmptyTimeline` returns nothing when it fails. That timeline is
  the current one when it is deleted: whether Resolve allows that is unknown (a refusal is reported, and the
  leftover is then deleted by hand).
- With `mode.locked_in_place = true` in the config, the build step of the throwaway run needs `--although-locked`.
- `stab-off --all`: every V1/V2 item with a media pool item can be replaced like a listed one (generators and
  compound clips were never tried).

### Offline modules run only on synthetic data, or not at all
- `wf.grade measure/fit/scopes/preview` with real frames and a real reference: the fit loop is the soft method, but
  the bright look the editor asked for last was never fitted or applied.
- The face-luma target in `grade fit` (2026-12-03) is new code, not ported: it moves the mid quantiles up to ±0.12
  from the reference until face luma reaches `grade.targets.face_luma_day` / `face_luma_night`. Unit-tested on
  synthetic frames only (a grey ramp plus one skin colour), on a machine without scipy, so with a straight-line
  stand-in for the PCHIP curve. Check the fit log's face line and the scope table on real frames before trusting it.
- Warm time groups (2026-12-03): the fit keeps warmth in the groups with `warm = true`, no longer in groups named
  "golden" and "night". A wedding config written before that lists its time groups without the flag and now gets no
  warm group at all: the fit log says so. Tested on made-up pixels only.
- `qc file` bitrate checks (video under `delivery.bitrate`, AAC at least 85 % of `delivery.audio_bitrate_kbps`):
  tested on made-up ffprobe numbers. Resolve's own AAC rate is unknown, so the audio check may fail on a first render.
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
