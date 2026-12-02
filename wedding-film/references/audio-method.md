# Audio method: music, ducking, dialogue, voice lines, loudness

Sources: sessions 0d5bb7dc, f05b0d6c, e2b81a52, 404b892e, 00a16f4a; notes 07, 08, 11, 12, 18, 20. Status tags: **proven**, **tested-on-copy**, **intended**.

## 1. Music on the timeline
- **One clip per song, from the original file**, on its own music tracks (alternate two tracks so songs can overlap at transitions). Never a single rendered bed: it can't be inspected, moved or ducked per line. Ask early, because the choice decides how ducking works. (0d5bb7dc turn 3) **proven**
- **Format:** prefer `.m4a` or WAV. MP3s play 51.2 ms late in Resolve (encoder delay); if a song is only available as MP3, shift its source in-point by one frame (leaves about +11 ms) and say so in the notes. Re-measure the lag on an audio render: correlate the render against the source file per clip; ignore readings with correlation under 0.5 (dialogue on top), and use the file's median lag, because the delay belongs to the file. (404b892e turn 4; note 18) **proven**
- **Beat markers on the song clips**: bars in one colour, section changes in another, tagged with `customData`; never every beat. Markers on a clip follow it when it is trimmed or moved; when a song is split into pieces, copy the markers into each piece. (0d5bb7dc turn 1–3; note 20) **proven**
- **Click-check files** for the user's ear: each song with clicks mixed in (high click = downbeat, low tick = beat, double click = phrase start). The user OKs the grid before any cutting. Re-detecting the same grid twice only proves the code is deterministic, not that beat 1 is right; say so. (note 18) **proven**

## 2. Ducking without keyframes
The API has no volume keyframes, so the level changes by splitting the music clip.
- Split the song clip wherever the level must change. Put full-level pieces and ducked pieces on **alternating tracks** (audio items on one track can't overlap even by one frame) and overlap neighbours by the fade length, with fades on both, so the level glides. 0.4 s fades for speech ducks; 3 frames between montage pieces. (0d5bb7dc turn 5; 404b892e turn 4; note 20) **proven**
- **Frame-exact pieces:** compute each piece's offset once, `off = round((src - rec) * fps)`, and derive source and record from it; butt joins keep their offset. Verify on a render that every piece of a song shows the same lag. (404b892e turn 4–5) **proven**
- **Depths** (approved): ordinary voice −12 dB; vows and pronouncement −15 dB; speech over loud music −18 dB; ambient moments −8 dB; quick voice punctuations in a montage −6 dB. Dip starts 0.35 s before a line and returns 0.65 s after. Merge dips whose gaps are under about 1 s, or the music pumps. (0d5bb7dc turn 5; note 20) **proven**
- **Target:** speech at least 8 LU above the music, measured per line on a render. A trade-off the user picks (for example "no ducking") must be measured against this target in every section before delivery; seven of ten Trailer lines once sat 1–7 dB under the music. (404b892e turn 3; 0d5bb7dc turn 4) **proven**
- Colour the ducked music pieces differently (for example teal) so they're easy to see.

## 3. Dialogue
- **Source pick:** the field recorder for every voice line, unless it clips 0.5 % or more of samples and the camera audio is clean. Ambient lines (applause, kiss, veil, hug) ignore signal-to-noise. Hard flat-topping (about 1 ms) can't be repaired by declipping. (e2b81a52 turn 19) **proven**
- **Offline cleanup chain:** mono; declip if clipped; high-pass 80 Hz twice; noise reduction (afftdn, nr 10); EQ −3 dB at 250 Hz and +2 dB at 3.5 kHz; de-esser; compressor; loudness to −18 LUFS; limiter at 0.79. Then Resolve Voice Isolation at 30 on the line. (e2b81a52 turn 19) **proven**
- **Where the recorder has no audio**, let the music play under the moment; no fade-out, no voice. (f05b0d6c turn 1–2)
- Camera audio stays off the dialogue tracks except where chosen; disabled tracks stay disabled (check with the timeline current).

## 4. Camera voice lines in a montage
- **Search:** loudness bursts above the local level, broadband roars, and a full transcript of the camera audio in the section. Crowd roars under DJ music are usually buried; the clean material is voices. (note 20) **proven**
- **Shortlist** with time, line (in the original language), clip and an extras reel to listen to; transcription of short shouts is unreliable, so tell the user to trust their ears. (00a16f4a turn 8)
- Place each line **in sync with its own shot** on its own track ("Voices – camera"), with a dip under it. Check sync against the picture: 50p in-point rounding can leave a line one camera frame (20 ms) early, which is fine. Report line lengths if they differ from what the user asked for. (note 20) **proven**

## 5. Song transitions
- **Audit every song change** on every film: loudness (LUFS-M) per window across the boundary, and bar phase on both sides. Flag silences, dead stops, digital silence and loudness jumps (one change had 2 s of near silence then a +24 LU jump). (note 12; 4913b2a6 turn 1) **proven**
- **Default transition:** the outgoing song's natural tail fades over 2–4 s while the incoming starts on a phrase or downbeat under it. If moving a song start changes a section's sync, move the whole following section by the measured delta instead of re-cutting it, and check that the titles and voice lines moved with it. (0d5bb7dc turn 2) **proven**
- **Echo tail into black:** render the echo or delay offline from the real song audio, starting on a downbeat, and import it as a WAV clip; then 2–3 s of black; then the next scene fades in with the next song. Effects can't be added in Fairlight through the API. (note 21) **proven**: applied and checked on renders
- **Song entering from the next room:** two bars of the incoming song low-passed at 400 Hz, rising from −24 to −8 dB, placed on the song's own grid before its real start; then a short fade-in on the full-band song at the cut. (note 21) **proven**
- **Crossfade between two parts of one song:** cut both parts on a beat they share, with a short (about 7-frame) crossfade. (note 21) **proven**
- **Fades at the start and end of a film:** the music fades in step with the picture; leave about 1 s of silent black at the end. (00a16f4a turn 2) **intended**

## 6. Loudness
1. **Targets come from the config and are confirmed at intake** per deliverable (integrated LUFS, true-peak ceiling). Never hardcode them. (404b892e; 00a16f4a turn 2)
2. **The user adds the main-bus limiter by hand** (see `manual-steps.md`) and confirms the three checks (right timeline, Dynamics lit, limiter on at the ceiling).
3. **Audio-only render** of each film (see `api-quirks.md` §11), then ffmpeg `ebur128` for integrated, LRA and true peak. Check the file timestamp first.
4. **Verify the limiter on that render before raising any gain.** Once a limiter wasn't holding, the gain raise pushed peaks to 0.0 dBFS. (404b892e turn 9–10) **proven**
5. **Raise clip gain by script** on every audio clip of the film by the measured delta, from stored base volumes so re-runs are idempotent and 0 restores. (note 11) **proven**
6. Re-render, re-measure, report. Results last time: Highlight −14.4 LUFS / −1.6 dBTP, Trailer −14.5 / −1.6, Ceremony −15.9 / −1.7.
- Propose any level change the user didn't ask for (for example lowering one song by 1.2 dB) before applying it. (f05b0d6c turn 2)
