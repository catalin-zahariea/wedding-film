# Grade method: camera match (CDL) and look (LUT)

The pipeline below was built, applied and checked on renders several times. The final look the editor asked for (bright, low contrast, from scratch) was never applied, so treat its targets as **intended** and prove them on Resolve renders. Read `lessons.md` §Grade before showing the first preview: every past rejection came from a measurement fault, not a taste change.

Sources: sessions 2dee446c, 7bec2f8b, 329b344b, eaa5d8f7, 0d5bb7dc; notes 08, 10, 12–15.

## Contents
1. Intake questions
2. Preconditions
3. Measuring
4. Hard gate: black-clamp test
5. Camera match (CDL)
6. Look (LUT)
7. Glow and other spatial effects
8. Preview and check
9. Apply, undo, modes
10. Dead ends

## 1. Intake questions (all in one message)
1. **Brightness in numbers.** Face luma (for example .41 or .47)? Median frame p50? Does "match the reference" mean its brightness or its density? Show two reference stills and two of ours side by side and ask which is closer.
2. **Blacks.** Lift or hold? Maximum share of pure-black pixels per shot (default under 0.5 %)? Exempt shots (backlit, dark suits)?
3. **Whites.** Roll-off ceiling: about .88, .95, or pure white?
4. **Contrast.** Per-frame IQR target from the reference (one reference measured about .37), or softer?
5. **Skin.** Hue (18–25°), saturation cap (about .40 in the mids), natural or paler? Protected colours (hair, lips, dresses)?
6. **Night and party light.** As shot, neutral-cool, or like the reference? How much to lift night?
7. **Cameras.** Each camera by the person it follows, with a labelled still. Confirm before any numbers.
8. **Balance.** Match cameras only, or also even out per-shot outliers? Keep these two steps separate.
9. **Reference scope.** Which films and which aspects (brightness, contrast, colour, skin, night)? If two conflict, which wins?
10. **Hand edits.** Any Color-page edits to keep? Default: none, full scripted reset on node 1.
11. **Gates.** Approve offline previews, then Resolve test frames, then apply? Re-render deliverables now or later?
12. **Greens and yellows.** Olive and muted, natural, or desaturated?
13. **Backup.** Confirm every apply starts with a `.drp` and a CDL backup.
If the user removed a previous grade, ask what was wrong with it; the reason was never recorded last time.

## 2. Preconditions
- **The edit and stabilization are final.** Replacing an item wipes its grade. (00a16f4a turn 1)
- **No audit fix is pending on the CDL you build on.** A fix proposed in an audit note was never applied, and the next grade inherited clipped blacks. (grade R3; note 12)
- **Footage is normalised to Rec.709 before any look LUT**; never put a look LUT straight onto log. Check each camera's profile in the inventory. (eaa5d8f7 turn 1)

## 3. Measuring
- **Reference frames:** sample many frames across the whole reference film (60 worked; four thumbnails showed no getting-ready or ceremony and misled). Exclude white flashes, black frames and black-and-white frames. In the built-in browser, draw the video to a canvas and read pixels with `getImageData`; run long loops async and poll (tool calls time out at about 45 s). If the site shows a bot check, ask the user to clear it; never bypass it. (329b344b turn 3; 7bec2f8b turn 1) **proven**
- **Own frames:** ffmpeg with the BT.709 matrix, video-to-full range, 320×180, 16-bit `.npy`. Key frames by `{clip}_{src_in}_{used}`. (grade lessons §3) **proven**
- **Per-frame statistics, never pooled.** For each frame compute luma p1/p10/p25/p50/p75/p90/p99; report the median over frames of each, and the median per-frame IQR as contrast. Pooled numbers matched the reference while every frame was too contrasty. (note 15) **proven**
- Also per luma band (8 bands): R/G, B/G and saturation. Skin mask: hue 5–45°, saturation .15–.65, luma .2–.85. Greens: hue and saturation.
- **Match faces, not whole frames.** Whole-frame matching made faces too dark when the venue was brighter than the reference's. (7bec2f8b turn 4)
- **Camera pairs:** moments filmed by two cameras at once (40–80 in a ceremony). Metric: median |A − B| of p50. (grade lessons §3)

## 4. Hard gate: black-clamp test (before any preview)
- For each shot, count pixels where `x * slope + offset ≤ 0` per channel on its stored frames. Reject a fit that pushes more than 0.5 % of a shot's pixels to zero. (note 12; 00a16f4a turn 1) **proven**: this test reproduced the audit numbers exactly.
- Keep each channel's zero point below the shot's darkest 0.1 %, and power ≥ 0.8. A negative offset with power near 0.5 puts the zero point at the shot's darkest pixels; the LUT can't recover what the CDL clamped. (note 12)
- Report the result per camera (shots over the limit, median share) with every preview.

## 5. Camera match (CDL)
- **Cohorts:** camera × time-of-day group × indoor. Time groups come from the config (clock-time boundaries for day, aperitivo, golden hour, night; the last wedding used about 18:30, 20:15 and 21:15 in June). (grade lessons §3)
- **Target: a common base per time group, never the hottest camera.** A camera on a Rec.709-like profile ran about a stop hot; matching to it would have made the film too bright. (0d5bb7dc turn 3–4) **proven**
- **Keep each shot's own character:** move each shot only part of the way, keeping about 40 % of its deviation in the mids and 60 % in blacks and whites. Keeping 100 % pushed the CDL to extremes; stretching every shot toward .02/.95 made the film too dark and contrasty. (329b344b turn 3–4; note 14–15) **proven**
- **Limits that held:** mids −0.15 / +0.10; zero point t0 in [max(0.010, 0.5·q0), 0.06]; white point t2 in [0.80, 0.985]. Saturation per shot 0.85–1.15, group factor 0.90–1.12, **cap 1.15**. Boosting to 1.35 to offset a flat profile made shaded skin dense and red. (2dee446c turn 6–7; note 10)
- **White balance:** 70 % toward the time group's neutral, limited to ±6 %. Golden hour and night keep their warmth: the time groups with `warm = true` in the config (the group names mean nothing to the fit; the last group is the night group). The fit log lists the warm groups and says when there are none.
- **Face pass:** pull face luma 90 % toward the time group's median, only beyond ±0.03. Exclude the drone (warm roofs read as skin). (329b344b)
- **Skip shots under coloured party light** in the match. (note 10)
- **Outliers:** even out under- and over-exposed shots only after the camera match, as a separate, reported step. (329b344b turn 1)

## 6. Look (LUT)
- 33³ `.cube`, Rec.709 / gamma 2.4 in and out, generated by a script so it can be re-tuned. (eaa5d8f7 turn 1) **proven**
- **Tone:** PCHIP curve fitted frame by frame to the reference's per-frame quantiles; anchors for black (about .03) and white roll-off (about .92); mids anchored so face luma hits the target. `grade fit` does this when `grade.targets.face_luma_day` / `face_luma_night` are set: it moves the mid quantiles at most ±0.12 away from the reference, drone shots don't count, and it needs at least 3 shots with faces. When that limit stops it short, the fit log says "NOT reached": the reference and the face number disagree, so ask which one wins instead of forcing either. (grade lessons §3; note 15)
- **Colour:** R/G and B/G gains per luma band with luma kept; band saturation fitted; greens rotated toward olive (70–89°); yellows slightly desaturated if asked.
- **Skin:** hue moved 50–60 % toward 18–22°; saturation target by luma [.36, .33, .22, .13, .08] at [0, .5, .75, .9, 1], pulled 70–85 %. Protect burgundy hair (about 355°) and lips. (2dee446c; note 10)
- **Night:** same contrast, neutral to slightly cool, skin target .36–.40, p50 cap about .44 (lift if asked). **Coloured-light night shots get their own LUT with tone only, colour as shot**; the night LUT pushed them blue. (329b344b; note 14)
- One LUT per (time group × camera) where a camera needs its own skin handling.

## 7. Glow and other spatial effects
A glow is spatial, so it can't live in a LUT, and the API can't add OFX or timeline nodes. Give the user exact settings: Resolve's Glow OFX on a timeline node or a shared node, low gain, high threshold, wide radius; check on the brightest shots that whites don't bloom. Grain, vignette and power windows are manual too. (00a16f4a turn 1) **intended**

## 8. Preview and check
- **Offline previews** for every option: ungraded | previous | new, and camera A vs camera B at the same moment, same frames for every group. Include the scope table: per camera and time group, before and after, median per-frame p1/p10/p50/p90/p99, IQR, face luma, skin hue and saturation, black-clamp count; flag outliers.
- **The offline model is optimistic.** Whites read .867 in the model and .865–.926 in Resolve; one version rendered darker in Resolve than in the preview. So after the user approves the preview, render 24–32 check frames from Resolve (a fixed frame list, 1-frame TIFF jobs), compare with the same table, and show those before calling it done. (note 13; 329b344b turn 4) **proven**

## 9. Apply, undo, modes
- Back up the `.drp` and the current CDL JSON first. (grade lessons §3)
- One apply script with named modes (one per grade version, plus `reset`), defaulting to the latest approved. Undo is running it with the previous mode. Name modes after what they are (`bright_soft_v1`), not after a venue or film.
- The script walks the real items on every video track, matches each to its grade key, and reports applied / unmatched per timeline; a cover shot borrows the grade key of its neighbour shot of the same camera. (note 13) **proven**
- Node 1 is scripted and overwritten on every run; the user's own tweaks go on node 2 and survive. (0d5bb7dc turn 4)
- Re-run after any timeline rebuild. A test limit argument (one item or the first N) helps on the first run. (note 13)

## 10. Dead ends
- Pooled brightness and contrast checks.
- Boosting saturation to compensate for a flat camera profile.
- Widened CDL limits (negative offset with power 0.5).
- Whole-frame brightness matching instead of faces.
- Stretching each shot toward fixed black and white points.
- The night LUT on coloured-light shots.
- A reference made of a few thumbnails.
- Walking EDL events instead of live items.
- A named preset instead of a reference.
