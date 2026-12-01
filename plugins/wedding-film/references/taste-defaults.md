# Taste defaults

What the editor wanted on the wedding this plugin was built from. Part A carries over to the next wedding as a default, still shown to the user at intake. Part B was decided for that wedding only and must be asked every time. Part C lists the reversals, so a default is never applied without knowing its history.

Sources are session ids and note numbers. Status tags: **proven**, **tested-on-copy**, **intended**.

## A. Carries over (default, shown at intake)

### Story and structure
- **The real ceremony audio is the voice spine.** No added narration. Voice lines sit over B-roll, never over someone else talking on camera. (note 04, approved as is)
- **Music drops out under the vows, rings and pronouncement**; natural sound plays. The emotional peak and the visual peak (for example the veil lift and the exit) each get a music build. (note 04)
- **The Trailer is cut from the Highlight's selects**, built second. (note 04)
- **The Ceremony film is an edited multicam film, not a raw cut.** The base angle is the camera with the clean ceremony view; cut to the other camera for reactions or when the base shakes; drone for the wide arrival and exit; shots at least about 4 s; cuts land between sentences; where no camera rolled, cut across the gap. (e2b81a52 turn 17) **proven**
- **No repeats and no gaps.** No two near-identical shots in a row (five dress shots in an opening were too many), and no black gaps on V1. (4913b2a6 turn 1; note 19) **proven**

### Picture
- **Slow motion only on key moments and fitting shots**, at 50 % from 50p sources, so every frame is real. 25p in-camera slow motion stays as shot. (e2b81a52 turn 18–19) **proven**
- **No automatic stabilization.** The editor removed all of it and stabilizes by hand where needed. The tool's job is to pick steady sections and to list shaky ones, not to stabilize. (4913b2a6 turn 1; 00a16f4a turn 2) See C2.
- **Fades:** a slow fade from black at the start and a fade to black at the end, with the music fading in step, then about 1 s of silent black. The approved durations were 2.5 s in and 3.5 s out. Made as dissolve transitions. (00a16f4a turn 2; note 21) **intended**

### Music and cutting
- **Original song files, one clip per song**, never a single rendered music bed. (0d5bb7dc turn 3) **proven**
- **Beat markers live on the song clips, not the timeline**, so they follow trims and slips. Bars and section changes only, one colour each, never every beat (about 1,300 markers were rejected). (0d5bb7dc turn 1, 3) **proven**
- **Fast songs: cuts on beats and downbeats. Slow songs: cuts on audible accents and phrase starts, about 1 frame early.** Cuts under dialogue stay on sentence breaks. Each cut moves at most ±18 frames, as a roll edit, only onto steady footage. (f05b0d6c turn 1–2; 00a16f4a turn 2) **proven** on one version, **intended** for the final pass
- **Song changes never stop dead or leave silence.** The outgoing song's natural tail fades over 2 to 4 s while the next rises under it, starting on a phrase or downbeat. Hit points (a burst of smoke on a beat) stay put. A party song may end on an echo tail, then 2 to 3 s of black, then the quiet closing scene fades in with the next song. (e2b81a52 turn 17; 00a16f4a turn 2) **proven** (crossfades), **tested-on-copy** (echo tail)
- **Party montage: varied, on the kick.** Two-bar holds on the key moments (entrance, cake, group shot), one bar, half bar, and one-beat bursts at phrase ends; stepped speed pieces instead of ramps; clean in-sync voice lines from the camera audio with the music dipped about 6 dB. Buried crowd roars are not usable. (f05b0d6c turn 1–2; note 20) **proven**

### Audio
- **Dialogue from the field recorder**, camera audio removed from the voice tracks, unless the recorder clips and the camera is clean. Some distortion on clipped lines was accepted. (f05b0d6c turn 1–2) **proven**
- **Speech at least 8 LU above the music.** (404b892e turn 3) **proven**
- **Ducking depths** (approved on a Trailer): ordinary voice −12 dB; vows and pronouncement −15 dB; speech over loud music −18 dB; ambient moments (veil, kiss) −8 dB; dip starts 0.35 s before a line and returns 0.65 s after. (0d5bb7dc turn 5) **proven**
- **Where the recorder has no audio**, the music plays on under the moment; no fade-out. (f05b0d6c turn 1–2)

### Colour
- **Match to a reference, not to a named preset.** A preset picked from a list ("warm filmic") put a yellow cast on the white dress. (eaa5d8f7 turn 1) **proven**
- **Match cameras to a common target per time of day, never to the camera that runs hot.** (0d5bb7dc turn 3–4) **proven**
- **The look the editor asked for last:** bright and airy, low contrast, lifted shadows (not milky), no crushed blacks, no clipped highlights, clean near-neutral whites, peachy skin that is never red, muted olive greens, slightly desaturated yellows, a very faint glow (added by hand). Night neutral to slightly cool with party light kept as shot; golden hour warm. (4913b2a6 turn 1; 00a16f4a turn 2; eaa5d8f7 turn 1–2) **intended**: never applied in this form. See C1.
- **Skin is the priority.** Cap camera saturation (1.15) and check skin hue and saturation against a skin reference before anything else. (2dee446c turn 6–7) **proven**

### Titles
- **Elegant and restrained**: a refined high-contrast serif with a light script, or spaced small caps. Free for commercial use (OFL or similar). Colour, size and position sampled from the shot underneath, away from faces and busy areas; gentle fade, blur or tracking animation. Shown as mock-ups on the real frames before building. (4913b2a6 turn 1; 00a16f4a turn 1) **intended**
- **Editable Fusion comps**, one per title, with the fonts installed per user. (e2b81a52 turn 19) **proven**

### Process
- **Work in place with a backup before each phase** (the last choice), not on duplicates. (00a16f4a turn 2) **proven**
- **Preview, approve, apply, then check on a Resolve render.** Deliverables are re-rendered only on request. (329b344b turn 1, 3) **proven**

## B. Decided per wedding: always ask

| Topic | What to ask | What the last wedding chose (example only) |
|---|---|---|
| Deliverables | lengths, resolution, frame rate, codec, letterbox | ~13 min, ~3 min, full ceremony; 1080p25 H.265, no letterbox |
| Loudness | integrated LUFS and true-peak ceiling per deliverable | −14.5 LUFS / ≤ −1.5 dBTP (assumed, never answered; earlier −14 ±0.5 / ≤ −1), ceremony about −16 |
| Language | ceremony and title language, subtitles | original language, no subtitles |
| Master | which existing cut is the master, before touching either | the older cut, not the recommended newer one |
| Where to work | in place or duplicates | in place |
| Trimming content | how many of a repeated subject to keep, where freed time goes | keep 3 dress shots, give the time to other getting-ready shots |
| Montage length | how much a section may grow | up to +15 s |
| Voice lines | which candidate lines to use | the clean in-sync lines, all of the shortlist |
| Ducking | per film: ducked or not | Trailer ducked; Highlight first left unducked, later ducked under three speech moments |
| Grade | reference film(s), and numbers: face luma, blacks, white roll-off, contrast (IQR), skin, night lift | see `grade-method.md` §1 |
| Titles | wording, fonts to avoid | wording kept |
| Delivery bitrate | Resolve's automatic rate or a restricted one | automatic (about 10 Mb/s) accepted |
| Clipped recorder | use the camera audio or accept distortion | accepted distortion at first, camera audio later where clean |

## C. Reversals to know

- **C1. Grade brightness flipped three times.** Airy and brighter → "match the reference's density" (too dark, blacks clipping) → a much brighter reference (too much contrast) → a softer version → "remove all colour correction", reason not recorded → "generally bright, low contrast, from scratch". Each reversal came from a measurement fault (pooled statistics, a black-clamping CDL, stretched shots), not from changing taste. The real dislikes were darkness and clipped blacks. At intake, ask why the last grade was removed if the user mentions it, and get numeric targets. (grade lessons R2–R5; 00a16f4a turn 2)
- **C2. Stabilization.** First applied by default to shaky shots (with steadier sections picked first), then the editor asked for all of it removed and does it by hand. Default now: off. (e2b81a52 turn 18; 4913b2a6 turn 1)
- **C3. Ducking.** The Highlight duck was declined once ("Leave it") and the offer was dropped; a later audit measured speech masked by the music and the duck was approved. Rule: re-raise only with new measured evidence (here the speech-over-music margin). (0d5bb7dc turn 6; 404b892e turn 3–4)
- **C4. Music bed vs originals.** A single ducked bed was built and rejected in favour of original files; that made the Trailer speech inaudible until the originals were split into ducked pieces. Ask early, and measure the cost of the choice in every section. (0d5bb7dc turn 3–5)
- **C5. New project vs in place.** The first brief said "only a new project or duplicate timelines"; later the editor chose in place for grades and then for everything, with backups. Ask each time. (feedback memory; 00a16f4a turn 2)
