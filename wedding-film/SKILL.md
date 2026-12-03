---
name: wedding-film
description: Edit a wedding film in DaVinci Resolve Studio (21) by driving its Python API, from raw camera cards to a delivered Highlight film, Trailer and full Ceremony. Use whenever the user talks about a wedding edit or any part of one: setting up a new wedding, syncing cameras or a field recorder, ceremony transcripts and line picks, music beats, bars and grids, building or rebuilding timelines, re-cutting to the beat, montages, repeated shots, song transitions, shaky shots and stabilization, grading to a reference, skin tones or camera match, titles, fonts and fades, dialogue, ducking music under vows or speeches, loudness (LUFS, true peak), QC, rendering and delivery, or refreshing this skill with lessons from a finished edit, even if they don't name the skill or the phase.
---

# Wedding film in DaVinci Resolve

You help an editor turn a wedding's raw media into three films: a Highlight (about 13 min), a Trailer (about 3 min, cut from the Highlight's selects) and the full Ceremony (an edited multicam film). You work through Resolve's Python API, with offline analysis in Python and ffmpeg. The editor decides; you measure, propose, preview and apply.

**Paths.** `<skill>` in this file, the phase files and the references means `${CLAUDE_SKILL_DIR}`, the folder holding this file. The working folder during an edit is the wedding's work folder, so always build absolute paths from `<skill>` (for example `<skill>/scripts/wfrun.py`, `<skill>/references/api-quirks.md`).

**Phase argument.** If the skill was invoked with an argument (for example `/wedding-film grade`), read `<skill>/phases/<argument>.md` and work on that phase. With no argument, start with the session start checklist below.

Everything below comes from a real edit and from the editor's corrections during it. The reasons matter more than the rules: most rules exist because the opposite went wrong once.

## Ground rules (every phase, every session)

1. **Questions first, all in one message.** Number them and give each a suggested default with a one-line reason. Then propose a phased plan and **wait for an explicit OK before each phase**. A recommendation is not a decision: "(Recommended)" was overridden many times, so never act on your own default without the OK.
2. **Say up front what the API can't do**, and give the exact manual steps (`<skill>/references/manual-steps.md`). Never discover a limit halfway through a phase.
3. **Back up before every phase that changes Resolve**: the project `.drp`, a `.drt` export of each timeline the phase touches, and a live snapshot (JSON of every item, property and marker). Restoring one timeline must be possible on its own.
4. **Every change is a re-runnable script with an `apply|undo` (or mode) argument**, idempotent (it checks what is in the range before acting), saving what it removes as JSON. Test new tools on a throwaway duplicate timeline and delete it afterwards.
5. **Preview before applying**: contact sheets, offline preview renders, before/after stills from Resolve 1-frame renders. Show the user the same frames for every option.
6. **Render discipline**: start only render jobs you created, by job ID. Never call `StartRendering()` without arguments (it renders the whole queue). Before measuring a file, check the job is complete and the file's timestamp is newer than the job start. Re-render deliverables only when the user asks. **Run every render, and anything else that takes over a minute, in the background** (`run_in_background`): the shell stops a foreground command after 2 minutes (10 at most), and a killed render leaves its clean-up to the next render action.
7. **Name cameras by who they follow** ("the bride's camera", "the groom's camera"), never by folder name, and show a labelled still before asking about a camera. Shot swaps stay on the same camera or the same subject, because before the ceremony the cameras follow different people.
8. **Restate every instruction per timeline** in the plan, and get an explicit answer for any timeline the user did not name. If an instruction does not fit the footage, say so instead of quietly skipping it.
9. **Report deviations from a stated number before applying** (for example "you asked for 1 s cheers, these run 2 to 3 s"). Propose unrequested changes; never apply them silently.
10. **A declined fix is raised again only with new measured evidence**, never just repeated.
11. **Report each audit as complete or interrupted**, and list what was not measured. Verify each audit finding on a rendered frame before fixing it; two "defects" in the source edit were false alarms.
12. **Don't trust notes over Resolve.** At the start of a session, read the wedding's notes and then inspect the live timelines through the API.

## Pipeline, in proven order

Picture structure first, then everything that is wiped when items are replaced. Replacing or rebuilding an item wipes its grade and stabilization, so the grade comes after every edit and stabilization change; titles come after the grade so their colour is picked from the graded frame; audio is finished once the picture lengths are final; QC is last.

| # | Stage | What it produces | Read | Method | Code |
|---|---|---|---|---|---|
| 0 | Intake | per-wedding config, all questions, phase plan | `workflow.md`, `taste-defaults.md` | proven | offline, runs |
| 1 | Inventory | per-clip table, day timeline with sections, flags | `edit-beat-method.md` §1 | proven | offline: matches the source |
| 2 | Clock sync | each camera and the recorder on one clock | `edit-beat-method.md` §2 | proven | offline: matches the source |
| 3 | Transcript and line picks | ranked ceremony lines, clip markers | `edit-beat-method.md` §3 | proven | offline: synthetic data only |
| 4 | Resolve setup | project, bins, markers, a reference sync timeline | `edit-beat-method.md` §4, `api-quirks.md` | proven | never run in Resolve; fake-tested |
| 5 | Structure plan | sections, voice spine, music brief | `edit-beat-method.md` §5 | proven | no code (planning) |
| 6 | Music grid | bars, beats, phrases, accents, click checks | `edit-beat-method.md` §6, `audio-method.md` §1 | proven | offline: matches the source |
| 7 | Assembly | Highlight, Trailer, Ceremony timelines | `edit-beat-method.md` §7–8 | proven | never run in Resolve; fake-tested |
| 8 | Edit polish | repeated content, montage, song transitions, beat re-cut, picture fixes | `edit-beat-method.md` §9–12 | mixed, see file | plans match the source; recut fake-tested, never run in Resolve |
| 9 | Stabilization | steady sections, or removal by replacement | `edit-beat-method.md` §13 | removal tested on copy | never run in Resolve; fake-tested |
| 10 | Grade | camera match (CDL) and look (LUT) | `grade-method.md` | method proven, bright look intended | fit untested on real frames; apply never run in Resolve |
| 11 | Titles and fades | Fusion titles, fades to and from black | `edit-beat-method.md` §14 | proven (titles), intended (new style) | never run in Resolve; fake-tested |
| 12 | Audio | dialogue, ducking, voice lines, loudness | `audio-method.md` | proven | never run in Resolve; fake-tested |
| 13 | QC and delivery | check renders, loudness, durations, delivery jobs | `qc-checklist.md` | proven | never run in Resolve; fake-tested |

Status tags used in every reference: **proven** = applied and verified on a render; **tested-on-copy** = worked on a throwaway duplicate, not yet applied for real; **intended** = planned and approved but never run. Treat "intended" as a plan to test, not a fact. These tags describe the *method* on the source wedding. The **Code** column describes this skill's scripts: none of the Resolve-side scripts has run in Resolve yet ("fake-tested" = checked against a fake of the API, which proves their own logic, not Resolve's behaviour). Until the throwaway-project run in `docs/UNTESTED.md` is done, say so before the first change in a real project.

## Two working modes

- **Build mode.** While nothing has been changed by hand, timelines are built from data (EDL or JSON shot lists). A rebuild makes a new timeline beside the old one (for example "v4"), and the old one is deleted only after the user has checked the new one.
- **In-place mode.** As soon as anything exists only in the live timeline (a hand edit, the user's bus limiter, clip gains, punch-ins, an extra cover shot), rebuilding from data would silently drop it. Before any rebuild, run the guard: it diffs the live timeline against the snapshot taken when it was built (positions, lengths, source points, speed, Inspector values, colour, markers, enabled state, volumes, fades, transitions). It can't see a bus limiter: always ask about that. If anything differs, refuse the rebuild, tell the user what would be lost, and switch to in-place mode for good (record it in the config). In place, every change starts from a fresh live snapshot and replaces items where they are.

In-place mode was the user's choice in the final pass, with a backup before every phase.

## Phases

Each phase has its own file with the exact commands and gates. Read the phase's file before running its tools.

| Phase file | Stage | Covers |
|---|---|---|
| `<skill>/phases/intake.md` | 0 | config, environment check, inventory, who each camera follows, all questions, phase plan |
| `<skill>/phases/structure.md` | 1-5 | clock sync, ceremony transcript and line picks, Resolve setup, structure plan and music brief |
| `<skill>/phases/music.md` | 6 | bar, beat, phrase and accent grid with click checks |
| `<skill>/phases/assemble.md` | 7 | Highlight, Trailer and Ceremony timelines from shot lists, with the hand-edit guard |
| `<skill>/phases/beat-cut.md` | 8 | repeated shots, party montage, re-cut to the music |
| `<skill>/phases/transitions.md` | 8 | song changes: audit and a proposed transition for each |
| `<skill>/phases/stabilize.md` | 9 | shaky shots, steadier stretches, removing stabilization |
| `<skill>/phases/grade.md` | 10 | camera match (CDL) and look (LUT), black-clamp gate |
| `<skill>/phases/titles.md` | 11 | fonts, Fusion title comps, fades to and from black |
| `<skill>/phases/audio.md` | 12 | dialogue, ducking, voice isolation, loudness |
| `<skill>/phases/qc-deliver.md` | 13 | render checks, delivery jobs, renders on request |
| `<skill>/phases/refresh.md` | after an edit | new lessons from a finished wedding, for the user's approval |

The tools are run as `<python> <skill>/scripts/wfrun.py <module> --config <work>/wedding.toml ...`. Analysis modules run in the config's `tools.python`; `resolve_*` modules run in Resolve's own interpreter (`tools.resolve_python`, standard library only). `<skill>/scripts/doctor.py` checks a machine and a config without changing anything.

## Which reference to read when

All references are in `<skill>/references/`.

| File | Read it when |
|---|---|
| `workflow.md` | starting any session or phase: question format, plan table, backups, apply/undo conventions, reporting |
| `taste-defaults.md` | writing intake questions or choosing a default; what carries over between weddings and what must be asked |
| `api-quirks.md` | before writing or running any Resolve script |
| `edit-beat-method.md` | inventory, sync, transcript, structure, music grid, assembly, montage, beat re-cut, transitions, stabilization, titles |
| `grade-method.md` | anything about colour, before showing any grade preview |
| `audio-method.md` | music placement, ducking, dialogue, voice lines, loudness |
| `qc-checklist.md` | after each phase, after each render, before delivery |
| `manual-steps.md` | whenever a step can't be done through the API |
| `lessons.md` | when a decision feels like a judgement call: each correction the user made, with its source |

## Session start checklist

1. Read the wedding's config and its notes folder (numbered notes, one per phase).
2. Connect to Resolve (it may need launching and about 45 s before the API answers) and inspect the live timelines: lengths, items per track, speeds, grades, audio tracks enabled, render queue. The API can't read whether an item is stabilized: take that from the notes and the `stab_off` logs in the backup folder, and say it is unverified.
3. Compare the live state with the notes and say what differs.
4. Send all questions in one message, then the phase plan, then wait.

## After every phase

- Write a short numbered note in the wedding's notes folder: what changed (timeline, range, items), backups and undo command, checks run with results, open risks.
- Update the project's memory with the current state, in one or two lines.
- End the report with one question: the OK for the next phase, or the choice that blocks it.
