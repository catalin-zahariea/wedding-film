# Workflow: how the editor wants the work run

Sources are session ids (8 hex characters) and note numbers from the edit this skill was built from. Status tags: **proven**, **tested-on-copy**, **intended** (see SKILL.md).

## 1. Questions

- **All questions in one message**, numbered, each with a suggested default and a one-line reason. The user often answers "Default" or "1. Default 2. X …", so make each default complete enough to act on. (00a16f4a turn 1–2; feedback memory)
- **Ask, don't assume, when the user skips a question.** Write the assumption into the plan as "assumed, you didn't answer", so it can be corrected later. The loudness target was assumed once and the assumption drifted between passes. (00a16f4a turn 2; 404b892e)
- **Ask per fix, never as one bundle.** A bundle of four fixes got one accepted; the other three came back later as separate phases. (404b892e turn 2–3)
- **Never make "keep as is" the default for a visible defect.** Show before and after stills and let the user pick; they overrode "keep" twice. (404b892e turn 6)
- **Ask about cameras by who they follow**, with a labelled still per camera. Folder names (often the camera operator's name) are misleading: one answer was given for the wrong camera because of them. (2dee446c turn 1–2)
- **State the cost of the automatic option** (for example a platform bitrate), then accept the user's choice. (404b892e turn 7)
- **Say what the API can't do in the same message as the questions**, with the workaround and the manual alternative (see `manual-steps.md`).

## 2. Phase plan

Present the plan as a table, then stop:

| Phase | What happens | Changes Resolve? | Waits on you for |
|---|---|---|---|
| 1 | … | test duplicate only / after your OK / yes | your OK on … |

- Order the phases so that nothing is wiped later: edit, then stabilization, then grade, then titles, then audio, then QC. Inside the edit, structural changes (shots removed or added, montage, song transitions) come before the global beat re-cut, so one final re-cut snaps everything, new material included. (00a16f4a turn 2; note 17)
- Every phase needs its own OK. "Yes, apply it" approves applying only, not re-rendering deliverables. (329b344b turn 1, 3)
- Write the decisions and the plan into a note in the wedding's notes folder before starting.

## 3. Backups (before every phase that changes Resolve)

- Save the project and export a `.drp`, export each timeline the phase touches as `.drt` (`Timeline.Export(path, resolve.EXPORT_DRT)`), and take a live snapshot. Store them in `<backup root>/<phase tag>/`. (00a16f4a turn 5; note 18) **proven**
- A tag folder that already holds a backup is never written over: a re-run phase goes to `<phase tag>_2`, `_3`, ... Record the folder the script prints last, not the tag you asked for.
- The live snapshot records every item on every track: media name, record start/end, native source start/end, speed, every Inspector property, `AudioVolume`, fades, clip colour, enabled state, item markers, plus timeline markers and track enabled states. (note 18, 20) **proven**
- For grade phases also back up the CDL data (JSON) and the script version that produced it. (grade lessons §3)
- For audio gain changes keep the delta each clip carries (`clip_gain_<timeline>.json`), so a delta of 0 restores them, re-runs are idempotent, and clips moved or split by a duck since follow. (note 11) **proven**
- Restoring one timeline: File → Import → Timeline from its `.drt`. Restoring everything: restore the `.drp`.

## 4. Scripts: apply and undo

- One script per phase change, with `apply|undo` (or named modes for the grade). It checks what is in the target range before acting, so a second `apply` does nothing and `undo` after `undo` does nothing. (note 19, 20) **proven**
- The script saves the items it removes as JSON next to the backup, and `undo` rebuilds them from that JSON. That JSON is never written over by a later run: a second `apply` either does nothing or writes its own file, and a finished `undo` renames its file `*.undone*`.
- After applying, take a second snapshot and diff it against the first. Report "every item outside the range is unchanged" with the counts, on every timeline in the project, not only the one edited. (note 19, 20) **proven**
- Pass timelines by name suffix, not full name: names with an en dash break shell arguments. (note 18)
- Test any new tool on a duplicate timeline ("ZZ … – delete me"): apply, snapshot, render-check, undo, diff against the duplicate's original state, then delete the duplicate. (note 18, 20) **proven**
- Never modify the user's working project for a test unless they said so; a separate throwaway project is safer for anything risky.
- Every `resolve_*` script acts only on the config's `resolve.project`, and refuses (changing nothing) when another project is open; it never switches projects itself. To work in a throwaway project, open it in Resolve and add `--project "<its name>"` to each `wfrun.py` command. `resolve_build setup` uses the named project if it is open and creates it only when it doesn't exist and nothing but Resolve's empty default project is open.
- Run long analyses (transcription, clock sync, motion scans) and every render in the background and report when they finish.

## 5. Previews

- Offline previews are cheap and fast; use them for structure, montage, music and grade choices. Say clearly that they are ungraded or low resolution when they are. (00a16f4a turn 8)
- Before applying anything visual, show stills: contact sheets with timecodes, before | after, one row per option. Use the same frames for every option and camera. (grade lessons §3; 404b892e turn 6)
- After applying, verify on Resolve's own output: 1-frame TIFF renders for picture (the still-export call only grabs V1), an audio-only render for sound. The offline model has been wrong in a consistent direction (optimistic whites, too bright). (grade lessons §3) **proven**

## 6. Reporting

A phase report has, in this order:
1. One line saying what changed and what did not (timelines, range).
2. The checks run and their results, as a table where it helps.
3. Surprises found along the way (a black gap no note explained, a pinned render range).
4. Undo command and backup folder.
5. One closing question: the OK for the next phase, or the choice that blocks it.

Keep numbers that the user can check by ear or eye (timecodes, frame offsets, dB). Avoid jargon in questions; explain a term once if you must use it.

## 7. Working modes

See SKILL.md for build mode and in-place mode. Practical consequences of in-place mode:
- Each change replaces items where they are (`live_items`-style helpers: non-ripple delete, re-append at the same record frame with the same native source range, speed, Inspector properties, colour, markers). (note 18) **proven**
- Ripple moves are done with `Timeline.MoveItems`, and timeline markers inside the moved range are deleted and re-added at their new frames. (note 20) **proven**
- Any timecode in earlier notes after a ripple point is now shifted; say so in the note. (note 20)

## 8. Resolve connection

- Use the interpreter Resolve ships (`ResolvePython.exe` on Windows; path in the config). Import `DaVinciResolveScript` and call `scriptapp("Resolve")`.
- If Resolve isn't running, start it and wait about 45 s before the API answers; the last project auto-loads, and `ProjectManager.LoadProject` works. (note 13; memory) **proven**
- Read the API stub (`DaVinciResolveScript.pyi` in Resolve's Developer/Scripting folder) to check whether a method exists; `hasattr` on the API objects is not reliable. (note 07, 20)

## 9. Notes and memory

- One numbered note per phase in the wedding's notes folder; the next session reads them in order.
- Keep the project memory short and current: state, offsets, decisions, where things are. Rewrite superseded lines instead of appending contradictions.
- Never write into the original media folders; all outputs go to the wedding's working folder.
