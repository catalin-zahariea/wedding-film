# QC checklist

Sources: notes 11, 18–20; sessions 404b892e, 00a16f4a. Status: the after-phase and delivery checks are **proven**; the final polish-pass QC was **intended**.

## Before a phase
- [ ] Backup written: `.drp`, a `.drt` per touched timeline, live snapshot. Note the folder.
- [ ] Render queue listed; remember exactly which jobs were there.
- [ ] Track enabled states read with each timeline set current.
- [ ] Any pending audit fix that the phase builds on has been applied.

## After a phase
- [ ] Snapshot diff: every item outside the changed range unchanged, on every timeline (counts of missing / changed = 0).
- [ ] Timeline length as expected; if it changed, timeline markers moved, titles and voice lines moved, and notes say later timecodes have shifted.
- [ ] 1-frame TIFF renders of the first and last frame around each changed cut and the middle of each new shot: every shot starts on its cut, no black frames (luma well above black).
- [ ] Audio render if any audio moved: voice lines in sync with their shots, music lag per file unchanged, dips at the intended depth (measure with least-squares gain against the source so voices don't skew it).
- [ ] Your own render jobs deleted; the queue holds exactly what it held before.
- [ ] Project saved.
- [ ] Undo tested on a copy (for new scripts), and the undo command written in the note.
- [ ] For a new kind of change: on the copy, save, close, reopen, snapshot and diff. Some changes render in the session but are not saved (video `SetFades`).

## After a full render (each deliverable)
1. [ ] Job status complete **and** the file's timestamp is newer than the job start. Never measure a stale file.
2. [ ] Duration with ffprobe equals the timeline length exactly.
3. [ ] Format with ffprobe: codec and profile, resolution, frame rate, colour tags (Rec.709), audio codec, bitrate, sample rate, channels, moov atom at the front for web playback.
4. [ ] Loudness with `ebur128`: integrated LUFS, LRA, true peak, against the targets in the config.
5. [ ] `blackdetect` and `freezedetect`: only the expected black (the end card, planned fades).
6. [ ] Title frames exported as stills and checked by eye.
7. [ ] Beat sync measured on the render (before/after table) for films that were re-cut.
8. [ ] Speech-over-music margin per voice line (≥ 8 LU).
9. [ ] List of shots for the user's manual check: stabilized ones at full screen (crop and warp), punch-ins (sharpness).
10. [ ] The user's full viewing pass, start to finish. Never skip it; it was still outstanding at the end of the last delivery.

## Delivery jobs
- [ ] One job per deliverable, created by script, replaced on re-run, **not started** until the user asks.
- [ ] **Each job's MarkIn/MarkOut matches the full current timeline.** A job made before an edit keeps its old range and cuts the end off. Reset it with the user's OK.
- [ ] Output names and folder from the config.
- [ ] Start only those job IDs; wait a few seconds after adding; poll; if a job sits in "Ready", re-run it.
- [ ] A 10 s test render to check the format, then delete it.

## Reporting
- Each check: passed, failed (with the number), or not run (and why).
- An interrupted audit is reported as interrupted, with what is missing.
