"""Edit operations on live timelines: stabilization off by replacement, roll-edit plans, picture fades as
dissolves, beat markers on song clips. Standard library only (ResolvePython).
Methods proven on the source wedding (removal tested on copies there); this code is untested here until the
throwaway-project test. Every action takes apply|undo and saves what it changes next to the backup.

stab-off   replace every stabilized-looking item (or a listed set) without Stabilize(), keeping source range,
           speed, Inspector values, colour, markers. The API can't read the stabilization switch, so the list
           comes from a snapshot diff, an earlier stabilize log, or --all. Items with an odd 50p in-point and their
           own camera sound are listed: re-check lip sync.
recut      apply a beat re-cut plan from wf.cutsync (roll edits with SetLeftOffset/SetRightOffset trims).
fade       a Cross Dissolve to/from black at a shot edge against a gap (SetFades on video is NOT saved).
markers    bar and section markers on the song clips from grid.json; only this plugin's markers are replaced.

    ResolvePython.exe scripts/wfrun.py resolve_edit stab-off --config c.toml --timeline Highlight --items items.json apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_edit recut    --config c.toml --timeline Highlight --plan plan.json apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_edit fade     --config c.toml --timeline Highlight --at 101 --edge start --frames 62 apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_edit markers  --config c.toml --timeline Highlight --grid grid.json apply|undo
"""
import json
import os

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def _log_path(cfg, tl, what):
    d = wfconfig.backup_dir(cfg, "changes")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "%s_%s.json" % (what, RC.safe_name(tl.GetName())))


def stab_off(cfg, suffix, items_file, mode, log=print):
    """items_file: [{"track": 1, "start": frame, "name": clip}] (timeline frames relative to the start)."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    fps = cfg["resolve"]["timeline_fps"]
    lp = _log_path(cfg, tl, "stab_off")
    if mode == "apply":
        with open(items_file, encoding="utf-8") as f:
            want = json.load(f)
        done, sync_check = [], []
        for w in want:
            it = RI.find(tl, w["track"], w["start"], w.get("name"))
            if it is None:
                log("  not found (already replaced?): %s" % w)
                continue
            new, before = RI.replace_video(p, tl, it, track=w["track"], fps=fps)
            after = RI.item_info(new, st, "video", w["track"])
            if after["src_start"] != before["src_start"]:
                sync_check.append({"name": before["name"], "start": before["start"], "src_shift_frames": after["src_start"] - before["src_start"]})
            done.append(before)
        with open(lp, "w", encoding="utf-8") as f:
            json.dump(done, f, ensure_ascii=False, indent=1, default=str)
        log("%s: %d items replaced without stabilization; %d moved a native frame in the source (check lip sync if they carry sound): %s"
            % (tl.GetName(), len(done), len(sync_check), sync_check))
    else:
        with open(lp, encoding="utf-8") as f:
            done = json.load(f)
        for b in done:
            it = RI.find(tl, b["track"], b["start"], b["name"])
            if it is None:
                continue
            new, _ = RI.replace_video(p, tl, it, track=b["track"], fps=fps)
            new.Stabilize()          # undo puts stabilization back (default settings, as before)
        log("%s: %d items re-stabilized" % (tl.GetName(), len(done)))
    RC.save(pm)


def recut(cfg, suffix, plan_file, mode, log=print):
    """Roll edits from a wf.cutsync plan: for a V1 cut at frame f moved by d, the outgoing shot's end and the
    incoming shot's start both move by d (trims, no ripple). V2 edges move one-sided."""
    with open(plan_file, encoding="utf-8") as f:
        plan = json.load(f)
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    moves = plan["moves"] if mode == "apply" else [dict(m, d=-m["d"], frame=m["frame"] + m["d"]) for m in reversed(plan["moves"])]
    ok = 0
    for m in moves:
        f, d = m["frame"], m["d"]
        if m["cut"] == "V1":
            items = RI.clips(tl, "video", 1)
            a = next((it for it in items if it.GetEnd() - st == f), None)
            b = next((it for it in items if it.GetStart() - st == f), None)
            if not (a and b):
                log("  cut at %d not found" % f)
                continue
            # grow first, then shrink, so the two never overlap
            if d > 0:
                good = b.SetLeftOffset(b.GetLeftOffset() + d) and a.SetRightOffset(a.GetRightOffset() - d)
            else:
                good = a.SetRightOffset(a.GetRightOffset() - d) and b.SetLeftOffset(b.GetLeftOffset() + d)
        else:
            items = RI.clips(tl, "video", 2)
            if m["cut"] == "V2in":
                it = next((x for x in items if x.GetStart() - st == f), None)
                good = it and it.SetLeftOffset(it.GetLeftOffset() + d)
            else:
                it = next((x for x in items if x.GetEnd() - st == f), None)
                good = it and it.SetRightOffset(it.GetRightOffset() - d)
        ok += bool(good)
        if not good:
            log("  move failed: %s" % m)
    RC.save(pm)
    log("%s: %d/%d moves %s" % (tl.GetName(), ok, len(moves), "applied" if mode == "apply" else "undone"))


def fade(cfg, suffix, at_frame, edge, frames, mode, track=1, log=print):
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    items = RI.clips(tl, "video", track)
    it = next((x for x in items if (x.GetStart() - st if edge == "start" else x.GetEnd() - st) == at_frame), None)
    if it is None:
        raise RC.ResolveError("no V%d item %s at frame %d" % (track, edge, at_frame))
    mine = [t for t, a, b in RI.transitions_on(tl, track) if (a == at_frame if edge == "start" else b == at_frame)]
    if mine:
        tl.DeleteClips([t for t in mine], False)
    if mode == "apply":
        RI.dissolve(it, edge, frames)
        log("%s: %d-frame dissolve %s black at %d" % (tl.GetName(), frames, "from" if edge == "start" else "to", at_frame))
    else:
        log("%s: dissolve at %d removed" % (tl.GetName(), at_frame))
    RC.save(pm)


def markers(cfg, suffix, grid_file, mode, log=print):
    """Bar markers (one colour) and section markers (another) on each song clip, at the song's own times:
    TimelineItem.AddMarker counts frames from the start of the source media. Replaces only markers whose
    customData starts with the plugin's tag."""
    with open(grid_file, encoding="utf-8") as f:
        G = json.load(f)
    tag = cfg["resolve"]["marker_tag"] + ":beat"
    fps = cfg["resolve"]["timeline_fps"]
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    n_items = n_added = 0
    for k in range(1, tl.GetTrackCount("audio") + 1):
        for it in RI.clips(tl, "audio", k):
            mpi = it.GetMediaPoolItem()
            song = os.path.basename(mpi.GetClipProperty("File Path") or "") if mpi else ""
            if song not in G:
                continue
            n_items += 1
            for f, m in (it.GetMarkers() or {}).items():
                if (m.get("customData") or "").startswith(tag):
                    it.DeleteMarkerAtFrame(f)
            if mode != "apply":
                continue
            g = G[song]
            secs = {round(s["start"], 1) for s in g["sections"]}
            used = set()
            for i, t in enumerate(g["bars"]):
                fr = int(round(t * fps))
                if fr in used:
                    continue          # one marker per frame: a second one is silently skipped
                sec = any(abs(t - s) < 0.3 for s in secs)
                if it.AddMarker(fr, "Mint" if sec else "Sky", "section" if sec else "bar %d" % (i + 1), "", 1, tag):
                    used.add(fr)
                    n_added += 1
    RC.save(pm)
    log("%s: %d song clips, %d markers %s" % (tl.GetName(), n_items, n_added, "added" if mode == "apply" else "removed"))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Edit operations on live timelines (apply|undo)")
    ap.add_argument("action", choices=["stab-off", "recut", "fade", "markers"])
    ap.add_argument("mode", choices=["apply", "undo"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--items")
    ap.add_argument("--plan")
    ap.add_argument("--at", type=int)
    ap.add_argument("--edge", choices=["start", "end"])
    ap.add_argument("--frames", type=int)
    ap.add_argument("--grid")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "stab-off":
        stab_off(cfg, a.timeline, a.items, a.mode)
    elif a.action == "recut":
        recut(cfg, a.timeline, a.plan, a.mode)
    elif a.action == "fade":
        fade(cfg, a.timeline, a.at, a.edge, a.frames, a.mode)
    else:
        markers(cfg, a.timeline, a.grid or wfconfig.work_path(cfg, "music", "grid.json"), a.mode)
