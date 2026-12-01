"""Run a wedding-film module:  python scripts/wfrun.py <module> [args]

Offline modules run with the analysis Python; modules named resolve_* run with Resolve's
bundled ResolvePython. Example:  python scripts/wfrun.py inventory --config wedding.toml
"""
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        mods = sorted(f[:-3] for f in os.listdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wf"))
                      if f.endswith(".py") and not f.startswith("_"))
        print(__doc__ + "\nModules: " + ", ".join(mods))
        sys.exit(0)
    mod = importlib.import_module("wf." + sys.argv[1])
    sys.exit(mod.main(sys.argv[2:]) or 0)
