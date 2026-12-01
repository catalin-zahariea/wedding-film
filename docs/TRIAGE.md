# Script triage: the source wedding's scripts and where they went

The source wedding's `_assembly/scripts/` held 93 scripts. Each is listed with its fate. Script names that named a
reference film or venue are shown as `<ref A>` / `<ref B>`.

- **ported** = its method lives in a plugin module, config-driven.
- **merged** = folded into another module.
- **dropped** = wedding-specific, superseded, or a one-off.

Status is from the source wedding: **proven** = applied and checked there; **tested-on-copy**; **intended**.

## Offline (analysis Python)

| Original | Fate | Plugin module | Status / note |
|---|---|---|---|
| inventory.py | ported | `wf.inventory` | proven; acceptance: exact counts |
| clock_sync.py | ported | `wf.clocksync` (audio) | proven; acceptance: −1929.07 s, recorder 17:34:50.010 |
| fine_sync.py | merged | `wf.clocksync` (visual pairs), `wf.dialogue` (1 kHz envelope match) | proven; hardcoded drone offset replaced by confirmed pairs |
| contact_sheets.py, polish_contact.py, storyboard.py, swap_review.py | merged | `wf.sheets` | proven |
| transcribe.py, merge_transcript.py | merged | `wf.voices transcribe` | proven |
| polish_cheers.py, polish_party_audio.py | merged | `wf.voices search` | proven |
| wav_align.py, clean_dialogue.py | merged | `wf.dialogue` | proven |
| music_analysis.py, beat_grid.py, polish_beats.py, polish_grid_clicks.py | merged | `wf.music` | proven; acceptance: grid identical (0.0 ms) |
| motion_scan.py, steady.py | merged | `wf.motion` | proven |
| repick.py | dropped | (method in `edit-beat-method.md` §13, `wf.motion.best_window`) | default is now no auto-stabilization |
| polish_sync_table.py, verify_beat_sync.py, polish_cut_detect.py | merged | `wf.cutsync table` | proven |
| polish_beat_plan.py, beat_v4.py | merged | `wf.cutsync plan` | proven plan; acceptance: identical moves (84/84, 27/27) |
| polish_party_plan.py, polish_preview.py | ported | `wf.montage` (spec-driven) | proven; the shot list is now a per-wedding spec |
| polish_transition_audio.py | ported | `wf.transitions` | proven; acceptance: echo tail bit-identical |
| qc_delivery.py, audit_song_changes.py | merged | `wf.qc` | proven |
| audit_blacks.py | merged | `wf.grade clamp` and `wf.qc` | proven |
| grade_measure.py, grade_solve.py, grade_pairs.py | merged | `wf.grade measure/fit` | proven method |
| grade_match_v2.py / _v3 / _v4 (+ previews) | merged | `wf.grade` (CDL helpers, skin fix, saturation cap) | superseded versions; lessons kept |
| grade_<ref A>.py, grade_<ref B>.py, grade_<ref B>_soft.py (+ previews) | merged | `wf.grade fit` (the soft per-frame method) | proven method; reference-specific constants dropped |
| make_airy_lut.py, make_look_lut.py | merged | `wf.grade.write_cube` / `Look` | named-preset looks dropped (lesson 28) |
| grade_preview.py | merged | `wf.grade preview/scopes` | |
| audit_analyze.py, audit_dialogue_level.py, audit_dialogue_stems.py, audit_music_under_dialogue.py | merged | `wf.qc`, `wf.cutsync`, audio method | one-off audits; checks kept in `qc-checklist.md` |
| polish_snapdiff.py | ported | `wf.snapshot` | proven |
| build_edl.py, ceremony.py | dropped | (EDL format in `wf.resolve_build`) | shot lists are authored per wedding |
| music_bed.py, music_mix.py, make_trailer_mix.py, mix_check.py | dropped | — | the single rendered bed was rejected (lesson 16) |
| song_changes.py | dropped | `wf.qc songs` + transitions skill | wedding-specific song table |
| jumpcut_options.py, audit_jumpcut_sheet.py | merged | `wf.sheets` | method in `edit-beat-method.md` §9 |
| verify_final.py, verify_phase1.py, verify_phase3.py | dropped | `wf.snapshot`, `wf.qc`, `wf.cutsync` | one-off verifications |

## Resolve side (ResolvePython, standard library only)

| Original | Fate | Plugin module | Status / note |
|---|---|---|---|
| live_items.py | ported | `wf.resolve_items` | proven there; port untested |
| polish_backup.py, backup_project.py, polish_snapshot.py | merged | `wf.resolve_backup` | proven there |
| render_audio_check.py, render_frames.py, render_segment.py, setup_delivery.py, render_delivery.py | merged | `wf.resolve_render` | proven there; whole-queue fallback removed; job-range check added |
| resolve_grade.py | ported | `wf.resolve_grade` | proven there; modes are now fit names |
| loudness_gain.py, set_clip_volume.py | merged | `wf.resolve_audio gain` | proven there |
| trailer_duck.py, highlight_duck.py | merged | `wf.resolve_audio duck` | method proven there; the generic splitter is new code, untested |
| resolve_beat_markers.py, beat_markers.py | merged | `wf.resolve_edit markers` | proven there |
| polish_phase4_transitions.py | merged | `wf.resolve_edit fade` (dissolves), `wf.resolve_items.dissolve` | proven there (dissolves survive reload) |
| polish_phase5_beats.py | merged | `wf.resolve_edit recut` | tested on copies there |
| polish_replace_test.py | merged | `wf.resolve_edit stab-off` (replacement) | tested on copies there |
| resolve_setup.py | ported | `wf.resolve_build setup/build/titles` | proven there |
| make_titles.py | ported | `wf.titles` (generic comp writer) | proven there; the wedding's title designs dropped |
| check_hand_edits.py | ported | `wf.resolve_build guard` | proven there |
| audit_dump.py, audit_tracks.py | merged | `wf.resolve_items.snapshot` (tracks included) | proven there |
| resolve_music_clips.py, music_clips.py | merged | `wf.resolve_build build` (songs as clips) | proven there |
| picture_fixes.py, polish_phase2_dress.py, polish_phase3_party.py, master_highlight.py | dropped | — | wedding-specific appliers; their methods are in the edit skills |
