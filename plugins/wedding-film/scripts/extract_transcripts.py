"""Extract the lesson-bearing parts of Claude Code session transcripts (.jsonl).

For each transcript writes <out>/<short-id>.md with, in order:
  - every genuine user message (system reminders stripped; tool results skipped)
  - AskUserQuestion questions and the user's answers (decisions)
  - the final assistant text of each turn (the report before the next user message)
User messages that look like corrections / rejections / reversals are flagged with [!].

Usage: PYTHONIOENCODING=utf-8 python extract_transcripts.py <transcripts_dir> <out_dir> [id_prefix ...]
Read-only on the transcripts.
"""
import io, json, os, re, sys

CORR = re.compile(r"\b(no|not|don'?t|doesn'?t|isn'?t|wrong|instead|too (dark|bright|much|many|red|contrast|fast|slow|loud|quiet)|"
                  r"revert|undo|go back|remove|why|still|again|bad|ugly|worse|didn'?t|shouldn'?t|never|stop|"
                  r"rather|prefer|actually|mistake|broken|off|out of sync|hate|don't like|not good)\b", re.I)
SR = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
MAX_REPORT = 6000


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text", ""))
    return "\n".join(out)


def clean_user(t):
    t = SR.sub("", t)
    t = re.sub(r"<(command-message|command-name|local-command-stdout|command-args)>.*?</\1>", "", t, flags=re.S)
    return t.strip()


def main():
    src, out = sys.argv[1], sys.argv[2]
    prefixes = sys.argv[3:]
    os.makedirs(out, exist_ok=True)
    for fn in sorted(os.listdir(src)):
        if not fn.endswith(".jsonl"):
            continue
        sid = fn[:8]
        if prefixes and sid not in prefixes:
            continue
        title, turns = None, []
        cur = None  # {"user":..., "asks":[], "last_text":...}
        ask_ids = {}
        with io.open(os.path.join(src, fn), encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                t = d.get("type")
                if t == "custom-title":
                    title = d.get("customTitle")
                if t not in ("user", "assistant") or d.get("isSidechain"):
                    continue
                msg = d.get("message") or {}
                content = msg.get("content")
                ts = (d.get("timestamp") or "")[:16]
                if t == "user":
                    # tool results (incl. AskUserQuestion answers)
                    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                        for b in content:
                            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in ask_ids and cur:
                                r = b.get("content")
                                r = text_of(r) if not isinstance(r, str) else r
                                cur["asks"].append(("A", r.strip()[:3000]))
                        continue
                    if d.get("isMeta"):
                        continue
                    u = clean_user(text_of(content))
                    if not u or u.startswith("[Request interrupted") and len(u) < 60:
                        if u and cur:
                            cur["interrupted"] = True
                        continue
                    cur = {"ts": ts, "user": u, "asks": [], "last_text": "", "interrupted": False}
                    turns.append(cur)
                else:
                    if cur is None:
                        continue
                    for b in content or []:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text" and b.get("text", "").strip():
                            cur["last_text"] = b["text"].strip()
                        elif b.get("type") == "tool_use" and b.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                            ask_ids[b.get("id")] = True
                            inp = b.get("input", {})
                            if b.get("name") == "AskUserQuestion":
                                qs = []
                                for q in inp.get("questions", []):
                                    opts = " | ".join(o.get("label", "") for o in q.get("options", []))
                                    qs.append(f"{q.get('question')}  [{opts}]")
                                cur["asks"].append(("Q", "\n".join(qs)))
                            else:
                                cur["asks"].append(("Q", "PLAN: " + str(inp.get("plan", ""))[:3000]))
        path = os.path.join(out, f"{sid}.md")
        with io.open(path, "w", encoding="utf-8") as w:
            w.write(f"# {sid} · {title}\n\n{len(turns)} user turns\n\n")
            for i, tr in enumerate(turns, 1):
                flag = "[!] " if CORR.search(tr["user"]) else ""
                w.write(f"## Turn {i} · {tr['ts']} {flag}{'(interrupted)' if tr['interrupted'] else ''}\n\n")
                w.write("**USER:**\n\n" + tr["user"][:8000] + "\n\n")
                for kind, txt in tr["asks"]:
                    w.write(("**ASKED:**\n\n" if kind == "Q" else "**USER ANSWERED:**\n\n") + txt + "\n\n")
                rep = tr["last_text"]
                if len(rep) > MAX_REPORT:
                    rep = rep[:MAX_REPORT] + "\n…[truncated]"
                w.write("**FINAL REPORT:**\n\n" + rep + "\n\n---\n\n")
        print(f"{sid} {title!r}: {len(turns)} turns -> {os.path.getsize(path)//1024} KB")


if __name__ == "__main__":
    main()
