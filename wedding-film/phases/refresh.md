# Refresh

Keep this skill current - read a finished wedding's notes and session transcripts, and write a "new lessons since last refresh" report for the user to approve. Never edits the skill on its own. Use when the user asks to refresh, update or teach the wedding-film skill from a recent edit.

Goal: a report the user approves line by line; only approved lines are then written into the references, as a separate step.

The skill's source repo, `<repo>`, is the folder that holds the real skill folder. `<skill>` may be a link into it, so resolve it first: `python -c "import os,sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))" <skill>`. Edit files only there.

## Inputs (read-only)
- The wedding's notes folder (numbered notes) and its project memory.
- Session transcripts (`.jsonl`) of the wedding's edit. **Never read them raw**: extract them with `<skill>/scripts/extract_transcripts.py <transcripts dir> <out dir> [session ids]`, using `encoding='utf-8'` and `PYTHONIOENCODING=utf-8`. It keeps user messages, questions and answers, and each turn's final report, with likely corrections flagged [!].
- The skill's references, and the last refresh report (`<repo>/refresh/last_refresh.md`) for its date.

## Steps
1. List what is new since the last refresh: notes and sessions after its date.
2. For each candidate lesson write:
   - what happened, the source (session id and turn, or note number), and the status (proven / tested-on-copy / intended);
   - the reference it changes and the exact proposed text;
   - whether it **supersedes** an existing line; quote that line.
3. Flag contradictions with current references, any API fact that was disproved (look for "supersedes", "not saved", "fails", "found"), and any default the user reversed.
4. Check the proposed text for personal data: no names, clip ids, quotes, songs or venues; roles only. Run `<repo>/tools/privacy_check.py` after writing.
5. Write the report to `<repo>/refresh/<date>_report.md` and stop. Ask the user to approve, edit or drop each item.
6. Only after approval: edit the references, run the tests (`python -m unittest discover -s tests` from `<repo>/wedding-film`), update `<repo>/refresh/last_refresh.md`, and commit with the report.

## Never
- Edit any reference before approval, copy personal data into the skill, or write into the wedding's folders.
