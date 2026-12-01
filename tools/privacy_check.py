"""Scan the repository for personal data from source weddings before committing.

Checks every file git would commit (tracked + untracked, not ignored) for:
  - camera clip ids (C1234, PICT1234, DJI_0012), video links
  - every word or phrase in research/privacy_words.txt (git-ignored, one per line,
    case-insensitive, or case-sensitive with a "cs:" prefix; lines starting with # are comments). The list stays out of git,
    so the names it holds never enter the repository.
Files under any examples/ folder may contain first names (the agreed example config);
they are still checked for clip ids and links.

Usage: python tools/privacy_check.py      (exit 1 if anything is found)
"""
import io, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERNS = [
    ("clip id", re.compile(r"(?<![A-Za-z0-9])(?:C\d{4}|PICT\d{4}|DJI_?\d{4})(?!\d)")),
    ("dated clip id", re.compile(r"DJI_\d{8,14}", re.I)),
    ("video link", re.compile(r"youtu\.?be|vimeo\.com", re.I)),
]
WORDS_FILE = os.path.join(ROOT, "research", "privacy_words.txt")
SKIP = {"tools/privacy_check.py"}


def load_words():
    if not os.path.exists(WORDS_FILE):
        print(f"note: {WORDS_FILE} not found, checking patterns only")
        return []
    out = []
    for line in io.open(WORDS_FILE, encoding="utf-8"):
        w = line.strip()
        if w and not w.startswith("#"):
            out.append(w)
    return out


def files():
    res = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", check=True)
    return [f for f in res.stdout.splitlines() if f and f not in SKIP]


def main():
    words = load_words()
    word_res = []
    for w in words:
        cs = w.startswith("cs:")
        w = w[3:] if cs else w
        word_res.append((w, re.compile(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", 0 if cs else re.I)))
    hits = 0
    for rel in files():
        path = os.path.join(ROOT, rel)
        try:
            text = io.open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        example = "/examples/" in "/" + rel.replace("\\", "/")
        for n, line in enumerate(text.splitlines(), 1):
            for label, rx in PATTERNS:
                for m in rx.finditer(line):
                    print(f"{rel}:{n}: {label}: {m.group(0)}"); hits += 1
            if example:
                continue
            for w, rx in word_res:
                if rx.search(line):
                    print(f"{rel}:{n}: listed word: {w}"); hits += 1
    print(f"{hits} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
