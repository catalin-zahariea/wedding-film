---
name: refresh
description: Keep the wedding-film plugin current - read a finished wedding's notes and session transcripts, and write a "new lessons since last refresh" report for the user to approve. Never edits the plugin on its own. Use when the user asks to refresh, update or teach the wedding-film plugin from a recent edit.
---

# Refresh

Goal: a report the user approves line by line; only approved lines are then written into the references, as a separate step.

## Inputs (read-only)
- The wedding's notes folder (numbered notes) and its project memory.
- Session transcripts (`.jsonl`) of the wedding's edit. **Never read them raw**: extract them with `${CLAUDE_PLUGIN_ROOT}/scripts/extract_transcripts.py <transcripts dir> <out dir> [session ids]`, using `encoding='utf-8'` and `PYTHONIOENCODING=utf-8`. It keeps user messages, questions and answers, and each turn's final report, with likely corrections flagged [!].
- The plugin's references, and the last refresh report (`<plugin data or repo>/refresh/last_refresh.md`) for its date.

## Steps
1. List what is new since the last refresh: notes and sessions after its date.
2. For each candidate lesson write:
   - what happened, the source (session id and turn, or note number), and the status (proven / tested-on-copy / intended);
   - the reference it changes and the exact proposed text;
   - whether it **supersedes** an existing line; quote that line.
3. Flag contradictions with current references, any API fact that was disproved (look for "supersedes", "not saved", "fails", "found"), and any default the user reversed.
4. Check the proposed text for personal data: no names, clip ids, quotes, songs or venues; roles only. Run `tools/privacy_check.py` in the plugin repo after writing.
5. Write the report to `refresh/<date>_report.md` and stop. Ask the user to approve, edit or drop each item.
6. Only after approval: edit the references, bump the plugin version, run the tests and `claude plugin validate`, and commit with the report.

## Never
- Edit any reference before approval, copy personal data into the plugin, or write into the wedding's folders.
