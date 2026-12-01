# Lessons from the editor's corrections

Each entry: what happened → the lesson → source (session id and turn, or note number). The other references state the rules; this file keeps the reason behind them, for judgement calls. Specific clips, songs and people from the source wedding are replaced by roles.

## Process
1. **The recommended option was overridden again and again** (which cut is master, keep vs delete, "keep as is" for visible defects, a ProRes master, duplicates vs in place, the grade's starting point). → Never act on a default without an explicit answer. (404b892e turn 2, 6, 7; 00a16f4a turn 2)
2. **A bundle of four fixes got one accepted**; the rest came back later. → Ask per fix. (404b892e turn 2–3)
3. **"Also in the trailer" didn't fit the trailer's footage**; the change was applied to one film and the other was reported "unchanged, as agreed" although the user hadn't agreed. → When an instruction doesn't fit, say so and get an explicit answer per timeline. (00a16f4a turn 2, 6)
4. **Cheers asked for at about 1 s ran 2 to 3 s.** The user accepted after being told. → Report any deviation from a stated number before applying. (00a16f4a turn 8–9)
5. **A song was lowered 1.2 dB without asking** and reported afterwards. → Propose unrequested changes first. (f05b0d6c turn 2)
6. **A fix was offered and declined, then later approved** once an audit measured the problem. → Re-raise only with new measured evidence. (0d5bb7dc turn 6; 404b892e turn 3–4)
7. **Each complaint in the polish brief was a default the first pass applied silently**: a hard cut from black, five near-identical shots, uniform one-bar party cuts, stabilization everywhere, songs stopping dead. → Check each default against the brief before acting, and list the defaults you're applying. (4913b2a6 turn 1)
8. **A camera question was answered for the wrong camera** because it was phrased by folder name. → Name cameras by who they follow and show a labelled still. (2dee446c turn 1–2)
9. **A first stabilization pass swapped one person's shots for the other's.** → Swaps stay on the same camera or subject. (e2b81a52 turn 18)
10. **The live timelines had drifted from their data** (music clips, gains, punch-ins, a cover shot, the user's limiter). → Diff before any rebuild; if anything differs, work in place for good. (00a16f4a turn 1; note 17)
11. **An audit was cut short** and left a status line only. → Report audits as complete or interrupted, with what wasn't measured. (aba6d620 turn 1)
12. **Two audit findings were false alarms** (a hidden through-edit, a jump cut already covered). → Verify each finding on a rendered frame first. (404b892e turn 6)
13. **A black gap of 1.76 s sat in an opening that notes said had no gaps.** → Scan for gaps whenever a section is touched; report surprises. (note 19)

## Edit and music
14. **Beat markers were put on the timeline**; the user wanted them on the song clips. → Markers on the clip they describe, so they follow trims. (0d5bb7dc turn 3)
15. **About 1,300 beat markers were rejected.** → Bars and sections only, colour-coded. (0d5bb7dc turn 1)
16. **One rendered music bed was rejected.** → One clip per song from the original files; ask early. (0d5bb7dc turn 3)
17. **Cuts sat on the bar grid but between audible notes on slow songs**; on the master, a slow song's cuts hit a note barely more often than random cuts would. → Slow songs cut on audible accents, about 1 frame early, measured against a random baseline. (f05b0d6c turn 1–2; 00a16f4a turn 3)
18. **Sync judged on timeline data looked right while the viewer played cuts "out of step"**: the playback frame rate was wrong and MP3s play 51 ms late. → Verify sync on a real render; set the playback rate by hand. (f05b0d6c; note 18)
19. **A song boundary moved and the next section lost sync.** → Move the whole following section by the measured delta and check titles and lines moved with it. (0d5bb7dc turn 2)
20. **Ducked pieces were 1–2 frames out of step with their neighbours** and a song join skipped a frame. → One rounding, `round((src − rec) × fps)`, and verify on a render. (404b892e turn 4–5)
21. **The party was all one-bar shots and the crowd roars were buried.** → Vary shot lengths on the phrase structure; use clean voices in sync. (00a16f4a turn 7–8; note 20)
22. **Uniform default stabilization was later removed entirely.** → Default off; the tool lists shaky shots and picks steady sections. (4913b2a6 turn 1)
23. **The re-detected beat grid matched the old one**, which proved only that the code is deterministic. → Say what a check does and doesn't prove; send click files for the ear. (note 18)

## Audio
24. **With original songs and no ducking, 7 of 10 Trailer voice lines sat 1–7 dB under the music** and peaks went over 0 dBTP. → Measure the cost of a trade-off in every section before delivery. (0d5bb7dc turn 4–5)
25. **A limiter wasn't holding and a gain raise pushed peaks to 0.0 dBFS.** → Verify the limiter on a render before raising gain; give the user the three checks. (404b892e turn 9–10)
26. **The loudness target drifted between passes** (−14 ±0.5 / −1 dBTP vs −14.5 / −1.5) because a question went unanswered. → Targets live in the config and are confirmed at intake. (404b892e; 00a16f4a turn 2)
27. **A clipped recorder can't be repaired** (hard flat-tops). → Pick the camera audio where it's clean; tell the user what is permanent. (e2b81a52 turn 19)

## Grade
28. **A named preset put a yellow cast on the white dress.** → Match to a reference still or film, and measure against it. (eaa5d8f7 turn 1)
29. **Matching every camera to the hottest one** would have made the film too bright. → Common target per time of day. (0d5bb7dc turn 3–4)
30. **A saturation boost to 1.35 made shaded skin red and dense.** → Cap camera saturation at 1.15; check skin against a skin reference. (2dee446c turn 6–7)
31. **Blacks clipped on most shots of one camera across three versions**: the CDL had a negative offset with power 0.5, and the fix proposed in an audit was never applied. → Run the black-clamp test before any preview; apply pending audit fixes first. (7bec2f8b turn 5–6; note 12)
32. **A grade that matched the reference on pooled numbers was too dark and contrasty frame by frame.** → Per-frame quantiles, median over frames. (329b344b turn 2–4; note 15)
33. **Stretching every shot to fixed black and white points** made the film dark and contrasty. → Keep part of each shot's own deviation; separate the camera match from outlier evening. (329b344b turn 3; note 14)
34. **Faces came out too dark when whole frames were matched** to a reference shot at a darker venue. → Match faces. (7bec2f8b turn 4)
35. **The night LUT turned party-light shots blue.** → Coloured-light shots get a tone-only LUT. (329b344b; note 14)
36. **The offline preview was brighter than Resolve's render.** → Approve on Resolve check frames, not the model. (note 13; 329b344b turn 4)
37. **After four grades, the user removed all colour correction**; the reason was never recorded. → Ask why at the next grade intake, and get numeric targets. (329b344b turn 5)

## Rendering and QC
38. **A loudness check called `StartRendering()` with no arguments** and rendered all three deliverables before the limiter was in. → Start only your own job IDs; no fallback. (404b892e turn 8; note 11)
39. **The first measurement was of an old file** because the test render hadn't started. → Check job status and file timestamp before measuring. (404b892e turn 10)
40. **Render jobs stalled in "Ready"**, especially the first of a batch. → Poll, re-run, count outputs. (eaa5d8f7 turn 2; 00a16f4a turn 9)
41. **The delivery job kept its old in/out range after the film grew by 10 s**, so a re-render would have cut the end title. → Check job ranges after every length change. (note 20)
42. **Picture fades set with `SetFades` looked right in renders but were gone after Resolve reopened.** → A change is done only when it survives save, close and reload on a copy; use dissolve transitions for picture fades. (note 21)
43. **A crash zero-filled the files written in its last seconds.** → Write files atomically (temporary name, then rename) and keep backups outside the folder in use. (note 21)
