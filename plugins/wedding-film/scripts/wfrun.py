"""Run a wedding-film module:  python scripts/wfrun.py <module> [args]

Offline modules run with the analysis Python; modules named resolve_* run with Resolve's
bundled ResolvePython. Example:  python scripts/wfrun.py inventory --config wedding.toml

--project <name> (anywhere in the arguments): the Resolve project the resolve_* modules may act on,
instead of the config's resolve.project, for example a throwaway test project. They refuse to act if
another project is open.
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

def take_project(argv):
    """Remove `--project <name>` / `--project=<name>` from argv; return (argv, name or None)."""
    out, name, i = [], None, 0
    while i < len(argv):
        a = argv[i]
        if a == "--project":
            if i + 1 >= len(argv):
                sys.exit("--project needs a project name")
            name, i = argv[i + 1], i + 2
            continue
        if a.startswith("--project="):
            name = a.split("=", 1)[1]
        else:
            out.append(a)
        i += 1
    return out, name


if __name__ == "__main__":
    sys.argv, _project = take_project(sys.argv)
    if _project:
        os.environ["WF_RESOLVE_PROJECT"] = _project
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        mods = sorted(f[:-3] for f in os.listdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wf"))
                      if f.endswith(".py") and not f.startswith("_"))
        print(__doc__ + "\nModules: " + ", ".join(mods))
        sys.exit(0)
    mod = importlib.import_module("wf." + sys.argv[1])
    sys.exit(mod.main(sys.argv[2:]) or 0)
