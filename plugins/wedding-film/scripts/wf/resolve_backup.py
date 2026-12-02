"""Backup before a phase: save the project, export a .drp, export each timeline as .drt, write a live snapshot.
Standard library only (ResolvePython). Ported from the source wedding (proven there); untested here.

    ResolvePython.exe scripts/wfrun.py resolve_backup --config c.toml --tag phase3_before [--timelines Highlight,Trailer]
    ResolvePython.exe scripts/wfrun.py resolve_backup --config c.toml --tag phase3_after --snapshot-only

Restore one timeline: File > Import > Timeline > <backup>/<timeline>.drt. Restore all: the .drp.
"""
import os

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def backup(cfg, tag, suffixes=None, snapshot_only=False, log=print):
    r, pm, p = RC.connect(cfg)      # refuses if another project is open; never switches projects
    out = wfconfig.backup_dir(cfg, tag)
    os.makedirs(out, exist_ok=True)
    if not snapshot_only:
        RC.save(pm)
        drp = os.path.join(out, "project.drp")
        ok = pm.ExportProject(p.GetName(), drp, False)
        log("drp %s %s" % (ok, os.path.exists(drp) and os.path.getsize(drp)))
        if not ok:
            raise RC.ResolveError("ExportProject failed")
        cur = p.GetCurrentTimeline()
        for name, tl in RC.timelines(p).items():
            if suffixes and not any(name.endswith(s) for s in suffixes):
                continue
            fn = os.path.join(out, RC.safe_name(name) + ".drt")
            ok = tl.Export(fn, r.EXPORT_DRT)
            log("drt %s %s %s" % (RC.safe_name(name), ok, os.path.exists(fn) and os.path.getsize(fn)))
            if not ok:
                raise RC.ResolveError("timeline export failed: %s" % name)
        if cur:
            p.SetCurrentTimeline(cur)
    snap = RI.snapshot_project(p)
    RI.write_snapshot(os.path.join(out, "live_snapshot.json"), snap)
    log("snapshot: %d timelines -> %s" % (len(snap), out))
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Backup before a phase (.drp + .drt + live snapshot)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--timelines", help="comma-separated name suffixes for .drt export (default: all)")
    ap.add_argument("--snapshot-only", action="store_true")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    backup(cfg, a.tag, a.timelines.split(",") if a.timelines else None, a.snapshot_only)
