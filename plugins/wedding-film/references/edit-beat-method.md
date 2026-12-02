# Edit method: from cards to a cut on the music

Sources: notes 01–07, 09, 11, 12, 17–20; sessions e2b81a52, 0d5bb7dc, f05b0d6c, 404b892e, 00a16f4a. Status tags: **proven**, **tested-on-copy**, **intended**. Camera roles below are examples ("the bride's camera", "the groom's camera", "drone", "recorder"); the config names them.

## Contents
1. Inventory
2. Clock sync
3. Transcript and line picks
4. Resolve setup
5. Structure plan
6. Music grid
7. Assembly
8. Ceremony film
9. Picture fixes and repeated content
10. Montage
11. Song transitions
12. Beat re-cut
13. Stabilization
14. Titles and fades
15. Versions and timelines

## 1. Inventory (read-only on the cards)
- Per clip, from ffprobe plus camera sidecars (Sony XML, DJI SRT logs): camera, body, resolution, frame rate, codec, bit depth, colour profile, audio, duration, start time on its own clock. Write a CSV and a JSON summary. (note 01) **proven**
- **Flags to raise:** in-camera slow motion (Sony S&Q clips at 25p whose file length is 2× real time; no real-time audio); clips under 2 s (accidental starts); cards with extra folders that must be excluded (ask); clips past midnight (fine); sample-rate mismatches; a recorder whose clock is plainly wrong. (note 01)
- **Colour profile per camera** (Rec.709 vs log) decides whether a normalising step is needed before any look LUT.
- **Day timeline:** one frame per clip on contact sheets for the whole day, on the reference camera's clock, then sections (getting ready, ceremony, aperitivo, couple shoot, dinner, party) checked by eye. Note who each camera followed in each section. (note 01) **proven**

## 2. Clock sync
- Pick one reference camera (the one that covered the ceremony with clean audio). All other times are expressed on its clock.
- **Cameras with audio:** onset-flux cross-correlation of overlapping clips. Keep matches whose peak ratio is at least 1.5; the camera's offset is the median of those. The last wedding had 19 pairs agreeing within ±0.3 s. Run it in the background. (note 01; clock_sync data) **proven**
- **Recorder:** the same audio match against the reference camera gives its start on that clock; the recorder's own date may be wrong. It may start mid-ceremony; say what it misses. (note 01) **proven**
- **Recorder dropouts and drift (found on a real wedding):** match each recorder file in windows across its whole length (120 s every 240 s), never in one window from the middle, and compare the per-window starts. Two lavalier-type recorders lost about 0.6 s every ~30 s. A single window hid this, and a coarse fit read it as a 2 % clock-rate error. Real clocks drift by tens of ppm, so a start that moves faster than about 1000 ppm (3.6 s per hour) means dropouts or an edit, not a clock. `clocksync` reports each file as `steady`, `drift` (ppm), `dropouts` or `steps`. A start change of up to 1 s between windows matched in different reference clips comes from the clips' whole-second start times, not from the recorder, and still counts as steady. So `clocksync` also gives the start measured against each reference clip (`by_reference_clip`): place a line with the start of the reference clip it sits under, never with a start averaged over clips. On the source wedding the two ceremony clips gave starts 0.06 s apart (1.5 frames at 25 fps), and only the vows clip's start was right for the vows. When the clips disagree, write them into `recorders[].starts_by_reference_clip`; `dialogue map` then uses the line's own clip. **proven** (the clip difference, by hand in the source edit) For `dropouts` and `steps` it also builds a segment map from 8 s windows every 2 s: runs of constant start, each placed on its own. Place any line from such a file with the segment that contains it, and check it by ear. The segment map is tested on synthetic data only. Silent or zero-filled reference stretches used to score 20,000–90,000 and pass as matches; `ncc` now scores 0 there and rejects any score above 1. **proven** (the dropouts, by hand)
- **Drone (no audio): semi-automatic.** Propose shared moments as paired contact sheets (for example a veil lift or an exit seen from the ground and the air); the user confirms the pairs; the offset is the mean of the confirmed pairs, accurate to about ±1 s because both clocks record whole seconds. Two pairs that agree are enough. An automatic frame-similarity search is optional and experimental. (note 01) **proven** (by hand)
- Placement on a timeline is to the nearest frame. For sample-accurate sync of one pair, Resolve's Auto Sync Audio (based on waveform) is a manual option. (note 03)

## 3. Transcript and line picks
- Transcribe the cleanest ceremony audio (often the camera, not a clipped recorder) with Whisper large-v3; timestamps are ±0.3 s and words can be wrong, so every line must be listened to before use. (note 02) **proven**
- Build the ceremony's structure from the audio (processional, readings, rituals, vows, rings, pronouncement, kiss, register, exit) and confirm the key moments in picture.
- **Rank the strongest lines** in groups (openers, their story, warmth and humour, readings, vows, after the vows), with clip and offset, and mark the ones that also suit the Trailer (short, stand alone). Suggest a voice arc for each film. (note 02) **proven**
- Never put real quotes from one wedding into shared material.

## 4. Resolve setup
- A new project (never one the user is working in): timeline resolution and frame rate from the config, audio 48 kHz. Playback frame rate is a manual step. (note 03) **proven**
- **Bins:** one per camera with sub-bins per day section, one for the recorder, music, selects, timelines. (note 03)
- **Clip markers** from a JSON file the user can edit: key moments (red, checked in picture), sections (yellow), shortlisted lines (green, with rank and trailer flag in the note); `(?)` for moments taken from audio only. Each tagged with `customData`, so a re-run replaces only its own. (note 03) **proven**
- **A reference sync timeline** of the ceremony: each camera on its own track, placed by the clock offsets, recorder on its own audio track, timeline markers mirroring the clip markers. It is reference only, not an edit. (note 03) **proven**

## 5. Structure plan
- Find the film's spine in the ceremony text itself (one wedding's officiant described "two separate lives" meeting, and the two cameras had followed exactly that). Build the Highlight's sections around it, with target times, picture, sound or voice, and music cue per section. (note 04) **proven**, approved as is.
- Rules of thumb that were approved: voice over B-roll only; music drops under vows, rings and pronouncement; slow motion only for emotional beats; the two set-pieces each get a music build. Name which sections flex first if the music forces a change; the ceremony shouldn't. (note 04)
- **Trailer:** one track, one build, a peak around two thirds in; its beats reuse the Highlight's strongest lines.
- **Music brief** for the user: per cue, the length needed, feel and tempo range, and where a swell or drop must land. Instrumental music keeps the voices clear. Never pick or bundle songs; suggest only, with a licensing note. (note 04)

## 6. Music grid
- **Bars from where the bass and harmony change**, not from a fixed tempo. Then beats (bars split evenly by the meter), phrase starts and audible accents (onsets that stand out). Handle odd meters (a 15/8 song with 2.73 s bars, a 3/4 song) and rubato (free-tempo piano): on rubato songs, use section and phrase markers, because a bar grid can be half a beat off inside phrases. (0d5bb7dc turn 1–2; note 07, 18) **proven**
- **Reliability report per song:** bar length spread (p10–p90), share of bars within 0.1 s of an audible note, grid-vs-note median offset. A kick-locked dance song can show the grid about 30 ms before the onset peak because the grid sits on the kick's attack; that is correct. (note 18) **proven**
- Name the uncertain spots (which beat is beat 1 in a 3/4 song; half-beat drift in a free-tempo song) and send click-check files for the user's ear. (note 18)

## 7. Assembly
- Build mode: each film is built from a JSON shot list (clip, source in, length, record frame, track, speed), so a rebuild is one script run. In-place mode: see `workflow.md` §7. (note 05) **proven**
- Video on V1, cover shots on V2, titles on V3; dialogue on A1, songs alternating on two music tracks, ducked pieces on further tracks, camera voice lines on their own track.
- Slow motion: append at 100 % with the source span scaled, then set the speed (see `api-quirks.md` §3). 50 % on 50p sources only.

## 8. Ceremony film
- An edited multicam film: the base angle is the camera with the clean ceremony view and audio; cut to the other camera for reactions (the groom's face during the vows) or when the base shakes; drone for the wide arrival and exit; shots at least about 4 s; cuts between sentences, never inside a word; where no camera rolled (one stretch was 42 s), cut across it. Cover cut-ins go on V2 over the base angle. (e2b81a52 turn 17) **proven**

## 9. Picture fixes and repeated content
- **Jump cuts** (same framing on both sides of a cut): options are a cover shot from another angle (a drone cover at 50 %), or a punch-in on one side (112 % with a small tilt), or keeping it. Show before and after stills for each and let the user pick per cut. (404b892e turn 6) **proven**
- **Repeated content:** list every shot of a subject in a section with timecodes and thumbnails, mark near-identical pairs, suggest keepers for variety (a detail, a wide, one in motion), and fill the freed time with other shots from the same section, cut on the music. Scan V1 for black gaps at the same time; one 1.76 s gap was found that no note explained. (00a16f4a turn 5; note 19) **proven**
- **Verify each finding on a rendered frame first.** A "repeated frame" was a hidden through-edit on a 50p clip, and a "jump cut" was already covered. (404b892e turn 6)

## 10. Montage (party)
- Plan from the song's bar grid: mix 2-bar holds on the key moments, 1-bar, half-bar and 1-beat bursts at phrase ends; follow the section's 4-bar phrases. Use the night's story order (entrance, toasts, dancing, games, cake, group shot, late dancing). (f05b0d6c turn 1–2; note 20) **proven**
- Speed changes as stepped constant-speed pieces from 50p sources, each piece starting where the previous ends. (note 20) **proven**
- A song's own stop or break is a place for a voice line in the silence. A song may play past its usual end for one more phrase to land the last shot. (note 20) **proven**
- Show an offline preview render (ungraded, low resolution) plus the voice-line shortlist and an extras reel before applying. (00a16f4a turn 8)
- If the section length changes, ripple everything after it with `MoveItems`, move the timeline markers, and check titles and voice lines moved too. Report the new length and that later timecodes in older notes have shifted. (note 20) **proven**

## 11. Song transitions
See `audio-method.md` §5. Audit first, then a table with one proposal per song change, each with an offline BEFORE/AFTER preview of the segment. (memory phase 4) **tested-on-copy**

## 12. Beat re-cut
- **Measure first.** For every cut not under dialogue: song and song time at the cut (lag-corrected), offset in frames to the nearest beat, downbeat, phrase start and audible accent (− = before the note), and whether it sits under dialogue. Compare with a **random-cut baseline** over the same stretch: accents can be so dense that random cuts hit 30–56 % of them, so the accent rate alone overstates sync; report phrase and downbeat hits too. (00a16f4a turn 3; note 18) **proven**
- **Targets:** fast songs on beats and downbeats; slow songs on audible accents and phrase starts; about 1 frame early. Cuts under dialogue stay on sentence breaks. (f05b0d6c; note 17)
- **Moves:** roll edits (both shots keep their sync), at most ±18 frames, only onto steady footage, using spare head or tail frames. Leave cuts under long held notes with no accent nearby. On one version this took slow-song cuts within 2 frames of an accent from 37 % to 76 % and from 58 % to 88 %. (f05b0d6c turn 1–2) **proven** on that version; the global re-cut of the final pass is **intended**
- **Verify on a real render**, not on the saved timeline: render the audio, measure where each cut sits against what the render plays, and give a before/after table (cut timecode, nearest target, offset in frames). (f05b0d6c; 00a16f4a turn 1)

## 13. Stabilization
- **Default: none.** The editor stabilizes by hand where needed. List the shaky shots with timecodes. (4913b2a6 turn 1)
- **Shake score** for picking steady sections: Lucas–Kanade optical flow with a partial affine fit at 320×180, 25 fps; measure jitter, pan, zoom and roll; score `jitter/0.25 + max(0, pan − 12)/10 + zoom/6 + roll/0.12`; drone shots use jitter and roll only; a window's score is its 90th percentile. (e2b81a52 turn 19) **proven**
- **Fix order for a shaky shot:** (1) the steadiest stretch of the same clip; (2) the same moment from another angle; (3) only for clearly shaky shots, a different shot from the same camera and subject. Cut positions don't move, so sync holds. (e2b81a52 turn 18) **proven**
- **Removing existing stabilization:** replace each stabilized item without `Stabilize()` (see `api-quirks.md` §6), keeping speed, source range, zoom, markers. List items with an odd 50p in-point and their own camera sound, and re-check their lip sync. Give the user the list of timecodes either way. (00a16f4a turn 1–3; note 19) **tested-on-copy**

## 14. Titles and fades
- **Titles** are Fusion comps generated by a script from the config (wording, language, fonts), imported with an absolute path and placed on V3 (see `api-quirks.md` §3, §9). Fonts free for commercial use; new fonts need a per-user install and a Resolve restart. (e2b81a52 turn 19) **proven**
- **New style:** propose 2–3 font pairings shown as still mock-ups on the real frame each title will sit on; sample colour from the frame's tones; keep away from faces and busy areas; subtle tracking; soft shadow or none; slow fade, blur or tracking in and out. Check composites with 1-frame TIFF renders. Do this after the grade. (00a16f4a turn 1) **intended**
- **Fades from and to black** as Cross Dissolve transitions against a black gap (`AddTransition`); `SetFades` on video is not saved. Music fades in step; about 1 s of silent black at the end. Check the end title still renders after any ripple, and prove the fade survives a reopen. (note 21) **proven** for the night-pool join; the opening and end fades are **intended**

## 15. Versions and timelines
- In build mode, a new version is a new timeline beside the old one, with a JSON backup of its shot list; delete old timelines only after the user has checked the new ones, and export a `.drt` first. (f05b0d6c turn 2; 404b892e turn 2) **proven**
- Ask which cut is the master before touching either; a recommendation is not a decision. (404b892e turn 2)
