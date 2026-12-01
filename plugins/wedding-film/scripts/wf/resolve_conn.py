"""Shared Resolve connection helper. Standard library only: runs in Resolve's bundled ResolvePython.

    from wf import resolve_conn as RC
    r, pm, p = RC.connect(cfg)                 # optionally launches Resolve and waits
    tl = RC.timeline(p, "Highlight")           # by unique name suffix (en dashes break shell arguments)

Status: the calls are the ones used on the source wedding (proven there); this module itself is untested
against Resolve until the throwaway-project test.
"""
import os
import re
import subprocess
import sys
import time


class ResolveError(RuntimeError):
    pass


def _import_dvr(cfg=None):
    try:
        import DaVinciResolveScript as dvr      # available inside ResolvePython
        return dvr
    except ImportError:
        pass
    # Outside ResolvePython: Resolve's documented module location
    for d in (os.environ.get("RESOLVE_SCRIPT_API", ""),
              r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"):
        mod = os.path.join(d, "Modules")
        if os.path.isdir(mod) and mod not in sys.path:
            sys.path.append(mod)
    import DaVinciResolveScript as dvr
    return dvr


def connect(cfg=None, launch=False, project=None, log=print):
    """Return (resolve, project_manager, project). launch=True starts Resolve.exe if the API doesn't answer and
    waits tools.resolve_launch_wait_s (about 45 s). project: load this project by name if it isn't current.
    Never creates or switches to a project the user is working in unless asked by name."""
    dvr = _import_dvr(cfg)
    r = dvr.scriptapp("Resolve")
    if r is None and launch:
        exe = cfg["tools"]["resolve_exe"] if cfg else r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"
        wait = cfg["tools"]["resolve_launch_wait_s"] if cfg else 45
        log("starting Resolve and waiting up to %d s" % (wait * 2))
        subprocess.Popen([exe])
        t0 = time.time()
        while r is None and time.time() - t0 < wait * 2:
            time.sleep(5)
            r = dvr.scriptapp("Resolve")
    if r is None:
        raise ResolveError("Resolve is not answering (is it running, with external scripting set to Local?)")
    pm = r.GetProjectManager()
    p = pm.GetCurrentProject()
    if project and (p is None or p.GetName() != project):
        p = pm.LoadProject(project)
        if p is None:
            raise ResolveError("could not load project %r" % project)
    if p is None:
        raise ResolveError("no project is open")
    return r, pm, p


def timelines(p):
    return {p.GetTimelineByIndex(i).GetName(): p.GetTimelineByIndex(i) for i in range(1, (p.GetTimelineCount() or 0) + 1)}


def timeline(p, suffix, make_current=True):
    """Timeline whose name ends with suffix (unique). Making it current matters: some getters (track enabled
    state) answer wrongly for a timeline that isn't current."""
    hits = [t for n, t in timelines(p).items() if n.endswith(suffix)]
    if len(hits) != 1:
        raise ResolveError("%d timelines end with %r: %s" % (len(hits), suffix, list(timelines(p))))
    if make_current:
        p.SetCurrentTimeline(hits[0])
    return hits[0]


def safe_name(name):
    """File-name-safe version of a timeline name (en dash and spaces replaced)."""
    return re.sub(r"[^\w.-]+", "_", name.replace("\u2013", "-")).strip("_")


_STUB = {}


def api_has(cls, method, cfg=None):
    """Check the API stub (.pyi) for a method; hasattr on API objects is not reliable (missing methods return None).
    True means the method exists. False is NOT proof it is missing: the Resolve 21 stub lists TimelineItem
    GetProperties/SetProperties, yet GetProperty/SetProperty (used throughout) work. Test on a copy."""
    path = cfg["tools"]["resolve_api_stub"] if cfg else r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\DaVinciResolveScript.pyi"
    if path not in _STUB:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                _STUB[path] = f.read()
        except OSError:
            _STUB[path] = ""
    txt = _STUB[path]
    m = re.search(r"class\s+%s\b.*?(?=\nclass\s|\Z)" % re.escape(cls), txt, re.S)
    return bool(m and re.search(r"def\s+%s\s*\(" % re.escape(method), m.group(0)))


def save(pm):
    ok = pm.SaveProject()
    if not ok:
        raise ResolveError("SaveProject failed")
    return ok
