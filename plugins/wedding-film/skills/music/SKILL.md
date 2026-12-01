---
name: music
description: Phase 6 of the wedding-film pipeline - analyse the chosen songs into a bar, beat, phrase and accent grid with click-check files for the user's ear. Use when the user has chosen or sent the music, or asks to detect beats, bars or the downbeat, or to check the grid.
---

# Music grid

Read `${CLAUDE_PLUGIN_ROOT}/references/edit-beat-method.md` section 6 and `${CLAUDE_PLUGIN_ROOT}/references/audio-method.md` section 1.

1. For each song, agree with the user and put in the config's `[[music]]` entry:
   - a **bar length hint** checked by ear (`bar_s`), beats per bar, and tracked pulses (a 15/8 bar tracks as 5);
   - `rubato` for free tempo, `steady_kick` for programmed drums, and `feel` (slow = cut on accents and phrases; fast = cut on beats);
   - prefer `.m4a` or WAV: MP3 plays 51 ms late in Resolve.
2. Run `wfrun.py music --clicks`. It writes `<work>/music/grid.json` and click files `<song>_grid.wav` (high click = downbeat, low tick = beat, double click = phrase start).
3. Report per song: bars, bar length p10-p90, share of bars near an audible note, grid-vs-note median. Name the uncertain spots (beat 1 in a 3/4 song, drift in free tempo) with the exact times to listen to.
4. Say what the check does not prove: a deterministic re-run only proves the code is stable. Wait for the user's OK by ear before any cutting.

## How to run the tools
- `<tools.python> ${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py music --config <work>/wedding.toml ...`, `PYTHONIOENCODING=utf-8`.
- Ground rules: the `wedding-film` skill.
