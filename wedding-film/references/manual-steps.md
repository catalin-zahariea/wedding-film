# Manual steps (what the user does by hand)

Things the Resolve 21 API can't do, with the exact UI path. Tell the user about them in the first message of the phase that needs them, not halfway through. UI paths are from Resolve 21 Studio on Windows. Sources: sessions 404b892e, 00a16f4a; notes 03, 11, 12.

| Step | When | Exact path | Check |
|---|---|---|---|
| Set the playback frame rate | Project setup | File → Project Settings → Master Settings → Playback frame rate → the timeline rate (for example 25) → Save | Cuts no longer play "out of step" in the viewer |
| Add the main-bus limiter | Before measuring loudness, once per timeline | Open the timeline on the Edit page (double-click it in the Media Pool) → Fairlight page (music-note icon) → Mixer (top right) → the main bus strip (M1 / Main 1) → double-click its Dynamics graph → Limiter on, threshold at the ceiling (for example −1.5 dB), release about 100 ms → close; leave the main fader at 0 dB | Timeline name at the top of the Fairlight page is the right one; the M1 Dynamics graph is lit, not bypassed; the Limiter section's own on button is lit. Then an audio render confirms peaks hold |
| Install fonts | Before rendering titles with new fonts | Right-click each font file → Install (for this user), then quit and restart Resolve | A 1-frame render of each title shows the font, not an error |
| Turn stabilization off on one clip (fallback to the scripted replacement) | Any time | Select the clip → Inspector → Video → Stabilization → switch off (about 10 s per clip) | Frame no longer cropped |
| Stabilize a shot | When the user wants it | Select the clip → Inspector → Video → Stabilization → on, choose mode and strength → Stabilize | Check at full screen for warp |
| Add a glow | After the grade is applied | Color page → a timeline node (or a shared node on all clips) → OpenFX → Glow, with low gain, high threshold and wide radius; the exact numbers come with the grade preview | Whites don't bloom on the brightest shots |
| Film grain, vignette, power windows | If wanted | Color page → OpenFX / Window palette, on node 2 or a timeline node (node 1 is overwritten by the grade script) | — |
| Restrict the H.265 bitrate | Only if the automatic rate isn't enough | Deliver page → select the job → Video → Quality → Restrict to … Kb/s → Update job | ffprobe shows the new bitrate |
| Set the AAC audio bitrate | When `qc file` fails the audio bitrate check, or before the first delivery render | Deliver page → select the job → Audio → Codec AAC → Data Rate → the kb/s in `delivery.audio_bitrate_kbps` → Update job | ffprobe shows the new audio bitrate |
| Low-pass or other Fairlight effect on one clip | If a rendered WAV isn't wanted | Fairlight page → select the clip → Effects Library → Audio FX → drag the effect onto the clip | Listen |
| Cross-dissolve by hand (fallback) | Only if the scripted `AddTransition` fails | Edit page → select the cut → Ctrl+T (default transition) or drag from Effects → Video Transitions | — |
| Listen to the click files | Before any beat cutting | Open each `<song>_grid.wav` (high click = downbeat, low tick = beat, double click = phrase start) at the spots the report names | Downbeats land on beat 1 |
| Restore one timeline | If a phase must be rolled back by hand | File → Import → Timeline → the phase's `.drt` backup | Timeline matches the snapshot |
| Restore the whole project | Last resort | Project Manager → right-click → Restore Project → the phase's `.drp` (or import it as a new project) | — |
| Check stabilized and punched-in shots | Before sign-off | Play each listed timecode at full screen | No crop, warp or softness the user dislikes |
| Full viewing pass | Before delivery | Watch each film start to finish | — |
| Clear a bot check on a reference site | Reference sampling in the built-in browser | The user solves it in the browser pane; never bypass it | Frames can be read |

**Provenance.** The paths for the playback frame rate, the limiter and its three checks, the stabilization switch, the glow, the H.265 bitrate, the click files, restoring a timeline and the viewing passes were used in the edit. The rows for stabilizing a shot, the AAC bitrate, grain/vignette/windows, a Fairlight effect, a cross-dissolve, restoring a whole project and the exact font-install clicks are general Resolve and Windows knowledge, not yet used in an edit: confirm them on screen the first time.
