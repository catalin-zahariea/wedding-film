"""Static checks of the Resolve-side modules (no Resolve needed):
- every API method they call exists in the installed API stub, except names proven to work although the stub
  doesn't list them;
- every module ResolvePython imports uses only the standard library (Resolve 21's Python is isolated).
Skips the stub check when the stub isn't installed.
"""
import ast
import glob
import io
import os
import re
import sys
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(SKILL, "scripts", "wf")
STUB = r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\DaVinciResolveScript.pyi"
PROVEN_NOT_IN_STUB = {"GetProperty", "SetProperty"}           # used on the source wedding, absent from the 21 stub
NOT_API = {"ResolveError", "ArgumentParser", "DictReader", "Popen"}
RESOLVE_SIDE = ["resolve_audio", "resolve_backup", "resolve_build", "resolve_conn", "resolve_edit", "resolve_grade",
                "resolve_items", "resolve_render", "config", "snapshot", "titles", "__init__"]


def _read(path, **kw):
    with io.open(path, encoding="utf-8", **kw) as f:
        return f.read()


def _src(name):
    return _read(os.path.join(WF, name + ".py"))


class StaticTests(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(STUB), "Resolve API stub not installed")
    def test_methods_in_stub(self):
        stub = _read(STUB, errors="replace")
        defs = set(re.findall(r"def\s+([A-Z]\w*)\s*\(", stub))
        missing = {}
        for f in glob.glob(os.path.join(WF, "resolve_*.py")):
            for m in re.findall(r"\.([A-Z][A-Za-z]+)\(", _read(f)):
                if m not in defs and m not in PROVEN_NOT_IN_STUB and m not in NOT_API:
                    missing.setdefault(m, set()).add(os.path.basename(f))
        self.assertEqual(missing, {})

    def test_resolve_side_is_stdlib_only(self):
        std = set(sys.stdlib_module_names) | {"DaVinciResolveScript"}
        local = set(RESOLVE_SIDE)
        for name in RESOLVE_SIDE:
            for n in ast.walk(ast.parse(_src(name))):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        self.assertIn(a.name.split(".")[0], std, "%s imports %s" % (name, a.name))
                elif isinstance(n, ast.ImportFrom):
                    if n.level == 0:
                        self.assertIn(n.module.split(".")[0], std, "%s imports %s" % (name, n.module))
                    else:
                        for a in n.names:
                            self.assertIn(a.name, local, "%s imports .%s (not Resolve-safe)" % (name, a.name))


if __name__ == "__main__":
    unittest.main()
