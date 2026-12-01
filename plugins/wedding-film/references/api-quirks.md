# DaVinci Resolve 21 Studio: Python API facts and quirks

Every fact here was hit in a real edit (Windows, Resolve 21 Studio, bundled `ResolvePython.exe`). Status tags: **proven** (used for real and verified), **tested-on-copy**, **intended** / **unverified**. "Supersedes" marks a fact that replaced an earlier belief; `refresh` uses these to spot drift.

When in doubt, read the API stub `DaVinciResolveScript.pyi` in Resolve's `Support/Developer/Scripting/` folder, then test on a throwaway duplicate timeline.

## Contents
1. Connection and environment
2. Project, timelines, media
3. Placing items
4. Editing items
5. Markers
6. Stabilization
7. Audio items
8. Grade
9. Fusion, titles, fonts
10. Fades, transitions, effects
11. Rendering
12. Not possible through the API
13. Persistence and crashes

## 1. Connection and environment
- Run scripts with Resolve's own interpreter (`ResolvePython.exe`); `import DaVinciResolveScript as dvr; resolve = dvr.scriptapp("Resolve")`. (2dee446c turn 3) **proven**
- Resolve 21's `ResolvePython.exe` is an embedded Python 3.14 with a `._pth` file: isolated, **standard library only** (no numpy). Scripts it runs import only the standard library and the plugin's stdlib-only modules; heavy analysis runs in the analysis Python and hands over JSON. Reading the TOML config works (`tomllib`). (doctor check, B2) **proven** by file inspection
- If Resolve isn't running, start `Resolve.exe` and wait about 45 s before `scriptapp` answers; the last project auto-loads and `ProjectManager.LoadProject(name)` works. (note 13; memory) **proven**
- `hasattr` lies: a missing method returns `None` when called instead of raising. Check the stub. Example: `Timeline.DeleteMarkerAtFrame` exists, `DeleteMarkersByCustomData` does not. (note 07) **proven**
- The stub is incomplete: a method listed there exists, but one missing may still work. The Resolve 21 stub lists `TimelineItem.GetProperties/SetProperties` and `Project.GetSettings/SetSettings`; the singular `GetProperty/SetProperty` work and were used throughout. `tests/test_resolve_static.py` checks the plugin's calls against the stub with that exception. (B4 static check) **proven** by file inspection
- The stub's `ProjectSettings` lists a `timelinePlaybackFrameRate` key. Setting it through `SetSettings` was never tried; treat the playback rate as a manual step until a test shows otherwise. **unverified**
- Timeline names with an en dash break shell arguments (bash argv). Pass a name suffix and resolve it inside the script. (note 18) **proven**
- Write all text files as UTF-8 explicitly, and set `PYTHONIOENCODING=utf-8` for any script that prints names; Windows defaults break on dashes and accents.

## 2. Project, timelines, media
- `MediaPool.ImportMedia` needs absolute plain paths; the dict form returned `None`. (memory, 2026-11-21) **proven**
- `Project` playback frame rate can't be set through the API (it stayed 24). It is a manual step and it makes the viewer play cuts "out of step" until fixed. (note 03; f05b0d6c) **proven**
- `Timeline.DuplicateTimeline(name)` and `MediaPool.DeleteTimelines([tl])` work. (note 18) **proven**
- `Timeline.Export(path, resolve.EXPORT_DRT)` exports one timeline; saving the project and exporting gives the `.drp`. (00a16f4a turn 5) **proven**
- `Timeline.GetIsTrackEnabled` reads wrong unless that timeline is the current one. Set it current first. (00a16f4a) **proven**
- A deleted timeline still in a script's target list raised `StopIteration` before `SaveProject`, so nothing was saved. Resolve timelines fresh every run. (note 13) **proven**
- Walk the real items on each track (`GetItemListInTrack`), never the EDL events: an EDL walk missed a cover shot another script had added on V2. (note 13) **proven**

## 3. Placing items
- `MediaPool.AppendToTimeline([{mediaPoolItem, startFrame, endFrame, recordFrame, trackIndex, mediaType}])`: **`endFrame` is exclusive**. (memory, 2026-11-21) **proven**
- `Insert…IntoTimeline` returns `None` if any video track is locked. Workaround: `SetMarkInOut` (relative frames), insert at the In mark on V1, then `Timeline.MoveItems([item], {"trackIndex": n, "startFrame": abs})`. (memory, 2026-11-22) **proven**
- **Slowed clips:** append at 100 % with a source span of `L * source_fps / timeline_fps`, then `SetSpeed({"Percentage": p})`. The item keeps length L and the source is scaled. The key `"speed"` fails. (00a16f4a; e2b81a52 turn 19) **proven**
- **Odd 50p in-points:** `AppendToTimeline` can land one native frame (20 ms) from the in-point asked for; some clips only accept alternate frames. Read the in-point back and re-place it compensated; list any item with its own synced camera sound that moved. Supersedes "odd in-points always snap to even". (note 19, 20) **proven**
- **Audio-only append of a camera clip counts source frames at the clip's own rate** (50p); music files count at the timeline rate. Supersedes "audio items report source frames at 25 fps". (note 20) **proven**

## 4. Editing items
- `Timeline.DeleteClips([item], False)` deletes without rippling. (00a16f4a) **proven**
- `Timeline.MoveItems`, `TimelineItem.SetPosition`, `SetLeftOffset` and `SetRightOffset` work: ripple moves and trims are scriptable. Supersedes "no ripple through the API". (note 20) **proven**
- `GetLeftOffset` counts timeline frames scaled by speed; `GetSourceStartFrame` / `GetSourceEndFrame` give native source frames. Use the latter to rebuild an item. Supersedes "GetLeftOffset is in source frames". (note 18) **proven**
- `GetSpeed()` returns a dict. A drone clip may read 99.99999 %; round before comparing. (note 18) **proven**
- Replacing an item (non-ripple delete, then re-append at the same record frame with the same native source range, speed, Inspector properties, clip colour, enabled state and markers) reproduces it exactly, apart from stabilization. (note 18) **proven** on copies, used for real in later phases.
- Inspector property keys seen: `AnchorPointX/Y`, `Composite*`, `Crop*`, `Distortion`, `DynamicZoom*`, `FlipX/Y`, `LensCorrectionEnabled`, `MotionEstimation`, `Opacity`, `Pan`, `Pitch`, `ResizeFilter`, `RetimeAndScalingEnabled`, `RetimeProcess`, `RotationAngle`, `Scaling`, `Tilt`, `TransformEnabled`, `Yaw`, `ZoomGang`, `ZoomX`, `ZoomY`. (00a16f4a) **proven**
- Rebuilding a timeline wipes every grade and LUT on it; re-apply the grade with one script run afterwards. (eaa5d8f7 turn 2; 0d5bb7dc turn 4) **proven**

## 5. Markers
- Only one marker per frame. `AddMarker` on an occupied frame is skipped silently (3 bar markers were lost this way). Check the count after adding. (0d5bb7dc turn 1–2) **proven**
- `TimelineItem.AddMarker(frameId, …)`: `frameId` counts from the start of the **source media**, and is accepted up to the media length wherever the clip is trimmed. Clip markers follow trims, slips and moves. (note 08) **proven**
- Tag every scripted marker with `customData` (for example `"<plugin>:beat"`) so a re-run replaces only its own markers and leaves the user's. (note 03, 07) **proven**
- Timeline markers do not move with `MoveItems`; delete and re-add them at the new frames. (note 20) **proven**

## 6. Stabilization
- `TimelineItem.Stabilize()` is the only call, with default settings. It crops the frame slightly. (e2b81a52 turn 18) **proven**
- No property turns it off. To remove it, replace the item without calling `Stabilize()` (section 4). Tested on 5 kinds of clip: stabilized, stabilized with a punch-in, 50 % slow motion, a cover shot on V2, a drone clip; the crop is gone and everything else is identical. (00a16f4a turn 3; note 18) **tested-on-copy**; removal on the real timelines **intended**
- Stabilization survives `SetCDL` and `SetLUT` (0 px framing shift). (note 13) **proven**

## 7. Audio items
- Level: `SetProperty("AudioVolume", dB)`. The snapshot key is `AudioVolume`; an old key `Volume` always read False. (note 20; 0d5bb7dc turn 4) **proven**
- Fades: `GetFades()` / `SetFades({"FadeIn": n, "FadeOut": n})` in whole frames. (0d5bb7dc turn 4) **proven**
- Voice Isolation: `SetProperty("AudioVoiceIsolationEnabled", True)` and `SetProperty("AudioVoiceIsolationAmount", 30)`. (e2b81a52 turn 19) **proven**
- No volume keyframes. Ducking is done with split clips and per-piece volume (see `audio-method.md`). (0d5bb7dc turn 5) **proven**
- **Audio items on one track must not overlap, even by one frame**: Resolve shifts the later item. Overlapping fades therefore need the pieces on alternating tracks. (note 20) **proven**
- **Split pieces must be frame-exact**: compute each piece's source offset as one rounded number, `round((src - rec) * fps)`, and derive both source and record frames from it. Rounding source and record separately gave 1–2 frame flams and a 1-frame skip at a song join. (404b892e turn 4–5) **proven**
- **MP3 files play 51.2 ms late** (encoder delay). Shifting the source in-point by one frame (40 ms) leaves about 11 ms. AAC `.m4a` plays on time. Prefer `.m4a` or WAV for music. (404b892e turn 4; note 18) **proven**
- Clip gain can be set on every audio item through the API. (404b892e turn 8) **proven**

## 8. Grade
- Each item's node 1: `SetCDL({...})` then `SetLUT(1, path)`; the node applies the CDL first, then the LUT. (note 08) **proven**
- `SetLUT` takes a path relative to the LUT folder (`C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT\` on Windows). Copy LUTs into a subfolder there and call `Project.RefreshLUTList()` (or restart) so Resolve sees them. (note 13, 14) **proven**
- The timeline node graph reads 0 nodes and can't be used; OFX (glow, grain, vignette) and power windows can't be added. (note 08; 0d5bb7dc turn 4) **proven**
- A full reset is identity CDL and no LUT on node 1. Count nodes per item first: if any item has more than one node, the user has hand grades to keep. (note 14, 15) **proven**
- Node 2 tweaks survive a scripted re-apply on node 1. (grade lessons §3) **proven**

## 9. Fusion, titles, fonts
- `ImportFusionComp` needs an absolute path. (memory, 2026-11-22) **proven**
- A Fusion title whose font isn't installed renders "could not be processed". New fonts need a per-user install and a Resolve restart. (e2b81a52 turn 19) **proven**
- `ExportCurrentFrameAsStill` captures only V1. Check composites (titles, covers, fades) with 1-frame TIFF render jobs. (memory; 00a16f4a) **proven**

## 10. Fades, transitions, effects
- **Picture fades are Cross Dissolve transitions: `TimelineItem.AddTransition({"type": "Cross Dissolve", "category": "simple", "position": "start"|"end", "alignment": "right"|"left", "duration": frames})`** against a black gap. They survive save, close and reload. Supersedes "no transitions through the API". (note 21) **proven**
- **`TimelineItem.SetFades` on VIDEO items renders during the session but is NOT saved**: the fades were gone after Resolve was reopened. Audio fades set the same way are saved. Supersedes "SetFades works on video items". (note 21) **proven**
- Transitions are listed by `GetItemListInTrack` like clips; filter them (`GetProperty("TransitionType")`) and record them as their own kind in snapshots. (note 21) **proven**
- No opacity keyframes through the API.
- No variable speed ramps: use stepped constant-speed pieces (100 → 50 → 100 %), each starting where the previous one ends. (00a16f4a turn 1; note 20) **proven**
- No Fairlight effects (echo, EQ, low-pass) and no bus plugins (the main-bus limiter). Render effects offline from the real song audio and import them as WAV clips; the limiter is a manual step. (00a16f4a turn 1; 404b892e turn 8) **proven**

## 11. Rendering
- `StartRendering()` with no arguments renders the **whole queue**. Always pass your own job IDs. (404b892e turn 8) **proven**
- Wait a few seconds after `AddRenderJob` before `StartRendering(jobId)`. A job can stay "Ready" without rendering, often the first job of a batch; poll the status and the file timestamp and re-run if the file didn't change. (memory; 00a16f4a turn 9; eaa5d8f7 turn 2) **proven**
- **A job's MarkIn/MarkOut stays pinned after the timeline length changes.** A delivery job made before an edit will cut the end off. Before any re-render after an edit, reset the job to the full timeline, with the user's OK. (note 20) **proven** (found, not yet fixed)
- H.265 rejects `VideoQuality` (any value) and a bitrate setting; Resolve's automatic rate (about 10 Mb/s at 1080p25) is what you get through the API. (404b892e turn 7; note 11) **proven**
- Audio-only render: format "mov", codec "ProRes422P", `ExportVideo` False and `AudioCodec` "lpcm"; the "wav" format exposes no codecs to the API. (memory, 2026-11-22) **proven**
- Delete your own test jobs after rendering; check the queue holds only what it held before. (note 18–20) **proven**

## 12. Not possible through the API (manual steps in `manual-steps.md`)
Playback frame rate (unverified, see section 1) · main-bus limiter and other bus plugins · Fairlight effects · OFX (glow, grain, vignette) · power windows · timeline nodes · opacity and volume keyframes · variable speed ramps · turning stabilization off on an item · H.265 bitrate.

## 13. Persistence and crashes
- **Prove that a change is saved, not just rendered**: on a copy, apply, save, close the project, reopen, snapshot and diff. The video `SetFades` loss was found only after a crash and a reopen. (note 21) **proven**
- A crash zero-filled the files written in its last seconds (snapshots, move logs). Write files to a temporary name and rename (the plugin's snapshot writer does), and keep backups outside the folder being written. (note 21) **proven**
