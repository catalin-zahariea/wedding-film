# wedding-film

A Claude Code skill for editing a wedding film in **DaVinci Resolve 21 Studio** through its Python API. It takes a
wedding from raw camera cards to a delivered **Highlight** film (about 13 min), **Trailer** (about 3 min) and full
**Ceremony**, phase by phase. Each phase starts with questions, a plan and your OK, then a backup, a preview, an apply
with undo, and checks on a real render.

It holds what was learned editing one real wedding: the editor's way of working, the corrections they made (with
sources), the Resolve API's quirks, and the tools that worked, made config-driven. It holds no personal data and no
songs. That wedding appears only as a limited example config.

## Install

The skill is the `wedding-film/` folder. Link it into your personal skills folder so edits in the repo (including
lessons added by a refresh) take effect at once, with no copy to keep in step:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\skills"
```

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\wedding-film" -Target "C:\path\to\wedding-film-plugin\wedding-film"
```

- **Analysis Python:** `python -m pip install -r wedding-film/requirements.txt` installs the analysis packages. The skill never installs anything itself.
- **Check the machine:** `python wedding-film/scripts/doctor.py [--config <work>/wedding.toml]`. It is read-only and never starts Resolve.

## Start a new wedding

In Claude Code, in a folder of your choice, run `/wedding-film` (or just describe the wedding edit; the skill loads on
wedding-edit requests). It holds the ground rules, the pipeline order, the two working modes (build from data, or work
in place on live timelines) and which reference to read when. To go straight to a phase, pass its name:

1. `/wedding-film intake`: config, environment check, inventory, who each camera follows, all questions in one message, and the phased plan.
2. `/wedding-film structure`: clock sync (audio, plus confirmed visual pairs for the drone), ceremony transcript and line picks, Resolve project setup, structure plan and music brief.
3. `/wedding-film music`: bar, beat, phrase and accent grid, with click files to check by ear.
4. `/wedding-film assemble`: timelines built from shot lists (with the hand-edit guard).
5. `/wedding-film beat-cut` and `/wedding-film transitions`: repeated shots, montage, beat re-cut, song changes.
6. `/wedding-film stabilize`, then `grade`, then `titles`, then `audio`. This order matters: replacing items wipes their grade.
7. `/wedding-film qc-deliver`: render checks, delivery jobs, and renders only when you ask.
8. Afterwards, `/wedding-film refresh` reads the wedding's notes and sessions and proposes new lessons for your approval.

## Layout

```
wedding-film/                       the skill (link this folder into ~/.claude/skills)
  SKILL.md                          ground rules, pipeline, modes, phase table, which reference to read when
  phases/<phase>.md                 one file per phase (intake ... qc-deliver, refresh)
  references/                       workflow, taste defaults, API quirks, grade/audio/edit methods, QC, manual steps, lessons
  config/                           wedding.schema.json (all defaults) and wedding.template.toml
  examples/example-wedding.toml     the source wedding in limited form (first names, date, roles, quirks, offsets)
  scripts/wfrun.py                  runs any module: python scripts/wfrun.py <module> --config wedding.toml ...
  scripts/wf/                       offline modules (analysis Python) and resolve_* modules (Resolve's Python, stdlib only)
  scripts/doctor.py                 read-only environment and config check
  scripts/extract_transcripts.py    UTF-8 transcript extractor used by refresh
  tests/                            python -m unittest discover -s tests   (from wedding-film)
  evals/                            behaviour cases, run by hand
  requirements.txt
docs/TRIAGE.md                      every source script and where it went
docs/UNTESTED.md                    what is tested and what is not
refresh/last_refresh.md             what the last refresh covered
tools/privacy_check.py              runs before every commit (git hook): no personal data in the repo
tools/acceptance.py                 offline acceptance test against a real wedding's known answers
research/                           source notes, transcript extracts, local acceptance config (git-ignored)
```

## Testing

- **Unit and static tests:** `python -m unittest discover -s tests` from `wedding-film`. This covers the Resolve-side imports and API names, checked against the installed API stub.
- **Acceptance (offline, read-only on the media):** `python tools/acceptance.py --config research/acceptance/wedding.local.toml --expected research/acceptance/expected.json`.
- **Behaviour evals (by hand):** each case in `wedding-film/evals/` has a `prompt.md` to send in a fresh session and `graders/` to check the reply against.
- **Resolve-side modules:** these are untested until a run in a **throwaway Resolve project** (open it, and add `--project "<its name>"` to each `wfrun.py` command). See `docs/UNTESTED.md` for the order. Their project targeting and delivery-job handling are checked against a fake Resolve in `tests/test_resolve_fake.py`, apply → apply → undo for ducking, stabilization removal, re-cut, fades, gain and backup folders in `tests/test_resolve_undo.py`, and setup, build, the guard and titles in `tests/test_resolve_build.py`; render waits, failures and clean-up are in `tests/test_resolve_fake.py`.

## Privacy

`tools/privacy_check.py` scans everything git would commit for clip IDs, video links, and a word list kept in the
git-ignored `research/privacy_words.txt`. Install the pre-commit hook with `cp tools/pre-commit .git/hooks/pre-commit`. Only `examples/` may contain first names.
