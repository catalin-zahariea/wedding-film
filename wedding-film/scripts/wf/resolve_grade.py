"""Apply a fitted grade (or reset) on node 1 of every V1/V2 video item. Standard library only (ResolvePython).
Ported from the source wedding's resolve_grade (proven there); untested here until the throwaway-project test.

- Timelines: the config's deliverables by default, or the name suffixes given with --timelines (a test duplicate,
  an older version). Every other timeline in the project is left alone and listed. A full timeline name wins
  over longer names with the same ending; otherwise a suffix that matches no timeline, or more than one, stops
  the run before anything changes.

- The grade comes from a fit folder written by wf.grade: <work>/grade/<name>/cdl.json and luts/*.cube.
  Modes are fit names (e.g. bright_soft_v1); undo = apply the previous name; `reset` = identity CDL, no LUT.
- LUTs are copied into <resolve_lut_root>/<lut_subfolder>/ and the LUT list refreshed; SetLUT takes the path
  relative to the LUT root.
- Walks the real items on V1/V2 (never EDL events), matches each to its grade key by clip + native source range;
  an item without its own key (a cover shot) takes the same clip's nearest key and is reported as a fallback.
- Node 1 is scripted; the user's tweaks on node 2 survive. Before `reset`, items with more than one node are
  listed: they hold hand grades the user may want to keep.
- Re-run after any timeline rebuild or item replacement: both wipe grades.

    ResolvePython.exe scripts/wfrun.py resolve_grade --config c.toml --mode bright_soft_v1 [--timelines Highlight,Trailer] [--limit 5 | --at 39.0]
    ResolvePython.exe scripts/wfrun.py resolve_grade --config c.toml --mode reset
"""
import json
import os
import shutil

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI

IDENT = {"NodeIndex": "1", "Slope": "1 1 1", "Offset": "0 0 0", "Power": "1 1 1", "Saturation": "1"}


def key_of(clip, src_in, used):
    return ("%s_%.2f_%.2f" % (os.path.splitext(clip)[0], src_in, used)).replace(".", "p")


def key_clip_part(clip):
    return os.path.splitext(clip)[0].replace(".", "p")


def install_luts(cfg, fit_dir, p, log=print):
    sub = cfg["resolve"]["lut_subfolder"]
    if not sub:
        raise RC.ResolveError("set resolve.lut_subfolder in the config")
    dst = os.path.join(cfg["tools"]["resolve_lut_root"], sub)
    os.makedirs(dst, exist_ok=True)
    n = 0
    for f in os.listdir(os.path.join(fit_dir, "luts")):
        if f.endswith(".cube"):
            shutil.copy2(os.path.join(fit_dir, "luts", f), os.path.join(dst, f))
            n += 1
    p.RefreshLUTList()
    log("installed %d LUTs in %s" % (n, dst))


def target_timelines(cfg, p, suffixes=None):
    wanted_suffixes = suffixes or [d["timeline"] for d in cfg["deliverables"]]
    every_timeline = RC.timelines(p)
    chosen = {}
    for suffix in wanted_suffixes:
        matching_names = RC.matching_timeline_names(every_timeline, suffix)
        if len(matching_names) != 1:
            raise RC.ResolveError("%d timelines end with %r (%s): name the timelines to grade with --timelines. "
                                  "Nothing was changed." % (len(matching_names), suffix, list(every_timeline)))
        chosen[matching_names[0]] = every_timeline[matching_names[0]]
    return chosen


def apply(cfg, mode, suffixes=None, limit=None, at=None, log=print):
    r, pm, p = RC.connect(cfg)
    fps = cfg["resolve"]["timeline_fps"]
    targets = target_timelines(cfg, p, suffixes)
    left_alone = [name for name in RC.timelines(p) if name not in targets]
    log("timelines: %s%s" % (list(targets), "; left alone: %s" % left_alone if left_alone else ""))
    C = {}
    if mode != "reset":
        fit_dir = wfconfig.work_path(cfg, "grade", mode)
        with open(os.path.join(fit_dir, "cdl.json"), encoding="utf-8") as f:
            C = json.load(f)
        install_luts(cfg, fit_dir, p, log)
    by_clip = {}
    for k in C:
        stem, si, u = k.rsplit("_", 2)
        by_clip.setdefault(stem, []).append((float(si.replace("p", ".")), k))
    done = 0
    report = {}
    for name, tl in targets.items():
        p.SetCurrentTimeline(tl)
        st = tl.GetStartFrame()
        items = [(t, it) for t in (1, 2) for it in RI.clips(tl, "video", t)]
        ok = fail = fallback = multi = 0
        for t, it in items:
            if limit is not None and done >= limit:
                break
            if at is not None and abs((it.GetStart() - st) / fps - at) > 0.06:
                continue
            g = it.GetNodeGraph()
            if g is None:
                fail += 1
                done += 1
                log("  no node graph: %s V%d %.2fs %s (left alone)" % (name, t, (it.GetStart() - st) / fps, it.GetName()))
                continue
            if (g.GetNumNodes() or 1) > 1:
                multi += 1
                if mode == "reset":
                    log("  %s V%d %.2fs %s has %d nodes (hand grade?): node 1 only is reset" % (name, t, (it.GetStart() - st) / fps, it.GetName(), g.GetNumNodes()))
            if mode == "reset":
                good = bool(it.SetCDL(IDENT)) and bool(g.SetLUT(1, ""))
            else:
                mpi = it.GetMediaPoolItem()
                sf = RI._src_fps(mpi, fps) if mpi else fps
                src_in = it.GetSourceStartFrame() / sf
                used = (it.GetSourceEndFrame() - it.GetSourceStartFrame()) / sf
                k = key_of(it.GetName(), src_in, used)
                if k not in C:
                    cands = by_clip.get(key_clip_part(it.GetName()), [])
                    if not cands:
                        log("  no grade for %s V%d %.2fs %s" % (name, t, (it.GetStart() - st) / fps, it.GetName()))
                        fail += 1
                        continue
                    k = min(cands, key=lambda c: abs(c[0] - src_in))[1]
                    fallback += 1
                c = C[k]
                a = it.SetCDL({"NodeIndex": "1", "Slope": " ".join("%.4f" % v for v in c["slope"]),
                               "Offset": " ".join(["%.4f" % c["offset"]] * 3), "Power": " ".join(["%.4f" % c["power"]] * 3),
                               "Saturation": "%.3f" % c["sat"]})
                b = g.SetLUT(1, c.get("lut", ""))
                good = bool(a) and bool(b)
            ok += good
            done += 1
            if not good:
                fail += 1
                log("  failed %s V%d %.2fs %s" % (name, t, (it.GetStart() - st) / fps, it.GetName()))
        report[name] = {"items": len(items), "set": ok, "failed": fail, "fallback": fallback, "multi_node": multi}
        log("%s: %s" % (name, report[name]))
    RC.save(pm)
    return report


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Apply a fitted grade on node 1, or reset")
    ap.add_argument("--config", required=True)
    ap.add_argument("--mode", required=True, help="fit name under <work>/grade/, or reset")
    ap.add_argument("--timelines", help="comma-separated name suffixes (default: the config's deliverables)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--at", type=float, help="only the item starting at this timeline second")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    apply(cfg, a.mode, a.timelines.split(",") if a.timelines else None, a.limit, a.at)
