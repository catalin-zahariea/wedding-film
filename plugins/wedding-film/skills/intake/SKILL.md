---
name: intake
description: Phase 0 of the wedding-film pipeline. Set up a new wedding edit in DaVinci Resolve - config file, environment check, media inventory, who each camera follows, all questions in one message, and a phased plan. Use when the user starts a new wedding, asks to set one up, or asks what is needed before editing.
---

# Intake

Goal: a validated `wedding.toml` in the wedding's work folder, the user's answers to every question, and a phased plan the user has OK'd.

## Steps
1. Ask for the media folder, a work folder outside it, and the music folder. Check the machine with `<python> ${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py`. It is read-only and installs nothing: list missing packages with their pip command for the user.
2. Copy `${CLAUDE_PLUGIN_ROOT}/config/wedding.template.toml` to `<work>/wedding.toml`. Fill in what the folders tell you; leave the ASK items for the questions.
3. Run `wfrun.py inventory` and show the per-camera summary and flags. Make a day contact sheet with `wfrun.py sheets day` and identify **who each camera follows** from labelled stills, never from folder names.
4. Send **all questions in one message**, numbered, each with a default and a one-line reason:
   - the per-wedding list in `${CLAUDE_PLUGIN_ROOT}/references/taste-defaults.md` part B, and the look questions in `${CLAUDE_PLUGIN_ROOT}/references/grade-method.md` section 1;
   - what the API can't do (`${CLAUDE_PLUGIN_ROOT}/references/manual-steps.md`), including the playback frame rate;
   - working mode: build from data or in place (last time: in place, with backups);
   - decisions the inventory raised (excluded folders, in-camera slow motion, a recorder with a wrong clock).
5. Write the answers into the config and a first note `<work>/notes/00_intake.md`; mark assumptions as "assumed, you didn't answer".
6. Validate with `doctor.py --config <work>/wedding.toml`: 0 FAIL.
7. Propose the phased plan as a table (phase | what happens | changes Resolve? | waits on you for) and stop for the OK.

## Never
- Write anything under the media folder, start Resolve, or pick songs (suggest only, with a licensing note).

## How to run the tools
- Analysis: `<tools.python> ${CLAUDE_PLUGIN_ROOT}/scripts/wfrun.py <module> --config <work>/wedding.toml ...`, with `PYTHONIOENCODING=utf-8`.
- Ground rules, modes and status tags: the `wedding-film` skill.
