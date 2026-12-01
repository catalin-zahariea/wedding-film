---
name: transitions
description: Song transitions in the wedding-film pipeline - audit every song change by loudness and bar phase, then propose a transition for each (tail fade, crossfade on a shared beat, next-room entry, echo tail into black). Use when the user asks about song changes, silences or jumps between songs, or smoother music transitions.
---

# Song transitions

Read `${CLAUDE_PLUGIN_ROOT}/references/audio-method.md` section 5.

1. Audit every song change on every film from a render: `qc songs --file <render> --at <times> --cuts <cuts.json>` (LUFS-M dip and jump, 1 s steps, seconds below -40, nearest cut), plus the bar phase on both sides from the grid. Flag silences, dead stops, digital silence and jumps.
2. Propose a table with one row per change: what happens now, the proposal, the frames that move. Options:
   - the outgoing tail fades over 2-4 s under the incoming song, on a phrase;
   - a short crossfade between two parts of a song on a shared beat;
   - the incoming song from the next room (`transitions nextroom`);
   - an echo tail into black (`transitions echo --at <downbeat> --bpm <tempo>`), black, then the next scene with a dissolve from black.
3. Make BEFORE/AFTER previews of each segment (`resolve_render segment` on a throwaway copy, or `montage preview`).
4. After the OK and the backup, apply. Picture fades are dissolves (`resolve_edit fade`), never video SetFades. If a length changes, ripple everything after it with markers and check the delivery job ranges.
5. Prove the new kind of change survives save, close and reopen on a copy.

## How to run the tools
- Analysis with `<tools.python>`, Resolve modules with `<tools.resolve_python>`: `${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py <module> --config <work>/wedding.toml ...`.
- Ground rules: the `wedding-film` skill.
