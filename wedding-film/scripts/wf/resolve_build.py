"""Project setup, timeline building from data, the hand-edit guard, and title placement.
Standard library only (ResolvePython). Methods proven on the source wedding; untested here until the
throwaway-project test.

setup   in the config's project (or --project): used if open, created only if missing while nothing but the empty
        default project is open, else refused (never switches projects): timeline settings, one bin per
        camera with a sub-bin per day section, recorder/music bins, media imported with absolute paths, clip
        markers from a JSON file (tagged with customData so a re-run replaces only its own).
        Playback frame rate is NOT settable through the API: tell the user (manual-steps.md).
build   a NEW timeline from an EDL JSON: {"name", "events": [{"track": "V1"|"A2", "clip": name, "src_in": s,
        "dur": s, "rec": s, "speed": 100}]}. endFrame is exclusive; slowed clips are appended at 100 % with the
        source span scaled, then SetSpeed. Never overwrites a timeline.
guard   diff a live timeline against the EDL it was built from. Any difference -> refuse a rebuild and switch to
        in-place mode for good (set mode.locked_in_place in the config).
titles  place title comps (from wf.titles) on V3: SetMarkInOut, InsertFusionCompositionIntoTimeline (inserts on V1
        at the In mark; fails if any video track is locked), MoveItems to V3, ImportFusionComp (absolute path).

    ResolvePython.exe scripts/wfrun.py resolve_build setup  --config c.toml --markers markers.json
    ResolvePython.exe scripts/wfrun.py resolve_build build  --config c.toml --edl edl.json
    ResolvePython.exe scripts/wfrun.py resolve_build guard  --config c.toml --edl edl.json --timeline Highlight
    ResolvePython.exe scripts/wfrun.py resolve_build titles --config c.toml --timeline Highlight --ids names,date
"""
import csv
import json
import os
from datetime import datetime, timedelta

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def _rows(cfg):
    with open(wfconfig.work_path(cfg, "inventory", "inventory.csv"), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _ref_clock(cfg, r):
    cam = wfconfig.camera(cfg, r["camera"])
    off = 0.0 if cam["reference_clock"] else (cam["clock_offset_s"] or 0.0)
    return datetime.fromisoformat(r["start_local"]) + timedelta(seconds=off)


def _section(cfg, when):
    hhmm = when.strftime("%H:%M")
    for s in cfg["sections"]:
        if s["start"] <= s["end"]:
            if s["start"] <= hhmm < s["end"]:
                return s["name"]
        elif hhmm >= s["start"] or hhmm < s["end"]:
            return s["name"]
    return "other"


def _sub(mp, parent, name):
    for f in parent.GetSubFolderList() or []:
        if f.GetName() == name:
            return f
    return mp.AddSubFolder(parent, name)


UNTITLED = "Untitled Project"       # Resolve's default empty project


def setup(cfg, markers_file=None, log=print):
    """Set up the named project. Uses it if it is open; creates it only when it doesn't exist and nothing but
    Resolve's empty default project is open; otherwise refuses. Never switches away from an open project."""
    r = RC._import_dvr(cfg).scriptapp("Resolve")
    if r is None:
        raise RC.ResolveError("Resolve is not answering (is it running, with external scripting set to Local?)")
    pm = r.GetProjectManager()
    name = RC.target_project(cfg)       # wfrun.py --project <name> overrides the config (throwaway tests)
    if not name:
        raise RC.ResolveError("set resolve.project in the config")
    cur = pm.GetCurrentProject()
    cur_name = cur.GetName() if cur else None
    if cur_name == name:
        p = cur
    elif name in (pm.GetProjectListInCurrentFolder() or []):
        # it exists but another is open: never switch (a forgotten --project would import into the working one)
        raise RC.ResolveError("project %r exists but %r is open: open %r in Resolve yourself, then re-run. Nothing was "
                              "changed." % (name, cur_name, name))
    elif cur_name not in (None, UNTITLED):
        raise RC.ResolveError("project %r doesn't exist yet and %r is open: close it (or open Resolve's %r) so the new "
                              "project can be created without leaving yours. Nothing was changed." % (name, cur_name, UNTITLED))
    else:
        p = pm.CreateProject(name)
    if p is None:
        raise RC.ResolveError("could not open or create project %r" % name)
    log("setup in project %r" % name)
    R = cfg["resolve"]
    ok = p.SetSettings({"timelineFrameRate": str(R["timeline_fps"]), "timelineResolutionWidth": str(R["width"]),
                        "timelineResolutionHeight": str(R["height"]), "audioCaptureSampleRate": str(R["audio_sample_rate"])})
    log("project settings set: %s" % ok)
    log("NOTE: set Playback frame rate to %s by hand (Project Settings > Master Settings); the API can't." % R["timeline_fps"])
    mp = p.GetMediaPool()
    root = mp.GetRootFolder()
    rows = _rows(cfg)
    for i, cam in enumerate(cfg["cameras"], 1):
        cb = _sub(mp, root, "%02d %s - %s" % (i, cam["label"] or cam["id"], cam["follows"]))
        groups = {}
        for row in rows:
            if row["camera"] == cam["id"]:
                groups.setdefault(_section(cfg, _ref_clock(cfg, row)), []).append(os.path.join(cfg["paths"]["media_root"], row["file"]))
        for sec, files in sorted(groups.items()):
            mp.SetCurrentFolder(_sub(mp, cb, sec))
            got = mp.ImportMedia([os.path.abspath(f) for f in files]) or []
            log("%s / %s: imported %d of %d" % (cam["id"], sec, len(got), len(files)))
    mp.SetCurrentFolder(_sub(mp, root, "%02d Recorders" % (len(cfg["cameras"]) + 1)))
    for rec in cfg["recorders"]:
        base = os.path.join(cfg["paths"]["media_root"], rec["folder"])
        files = [os.path.join(dp, f) for dp, dn, fn in os.walk(base) for f in fn if f.lower().endswith((".wav", ".mp3", ".m4a"))]
        log("recorder %s: imported %d" % (rec["id"], len(mp.ImportMedia([os.path.abspath(f) for f in files]) or [])))
    _sub(mp, root, "Music")
    _sub(mp, root, "Timelines")
    if markers_file:
        tag = cfg["resolve"]["marker_tag"]
        with open(markers_file, encoding="utf-8") as f:
            marks = json.load(f)          # [{"clip": name, "t": s, "color": "Red", "name": "...", "note": "..."}]
        n = 0
        for m in marks:
            it = RI.media_by_name(mp, m["clip"])
            fps = RI._src_fps(it)
            fr = int(round(m["t"] * fps))
            for f0, mm in (it.GetMarkers() or {}).items():
                if int(f0) == fr and (mm.get("customData") or "").startswith(tag):
                    it.DeleteMarkerAtFrame(f0)
            n += bool(it.AddMarker(fr, m.get("color", "Yellow"), m.get("name", ""), m.get("note", ""), 1, tag + ":" + m.get("kind", "moment")))
        log("clip markers: %d of %d" % (n, len(marks)))
    RC.save(pm)


def _events(edl):
    return sorted(edl["events"], key=lambda e: (e["track"], e["rec"]))


def build(cfg, edl, log=print):
    r, pm, p = RC.connect(cfg)
    if edl["name"] in RC.timelines(p):
        raise RC.ResolveError("timeline %r exists: builds never overwrite; name the new version" % edl["name"])
    mp = p.GetMediaPool()
    tl = mp.CreateEmptyTimeline(edl["name"])
    p.SetCurrentTimeline(tl)
    fps = cfg["resolve"]["timeline_fps"]
    st = tl.GetStartFrame()
    for kind, pref in (("video", "V"), ("audio", "A")):
        need = max([int(e["track"][1:]) for e in edl["events"] if e["track"].startswith(pref)] or [1])
        while tl.GetTrackCount(kind) < need:
            tl.AddTrack(kind, "stereo") if kind == "audio" else tl.AddTrack(kind)
    n = 0
    for e in _events(edl):
        mpi = RI.media_by_name(mp, e["clip"])
        sf = RI._src_fps(mpi, fps)
        L = int(round(e["dur"] * fps))
        rec = int(round(e["rec"] * fps))
        s0 = int(round(e["src_in"] * sf))
        trk = int(e["track"][1:])
        if e["track"].startswith("V"):
            RI.place_video(p, tl, mpi, s0, rec, L, trk, e.get("speed", 100.0), fps=fps)
        else:
            RI.place_audio(p, tl, mpi, s0, rec, L, trk, e.get("volume", 0.0), {"FadeIn": e.get("fade_in", 0), "FadeOut": e.get("fade_out", 0)},
                           fps=fps)
        n += 1
    RC.save(pm)
    log("built %r: %d events, %.2f s" % (edl["name"], n, (tl.GetEndFrame() - st) / fps))
    return tl


def guard(cfg, edl, suffix, log=print):
    """Live timeline vs its EDL. Returns the list of differences; empty = safe to rebuild."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    snap = RI.snapshot(tl)
    fps = cfg["resolve"]["timeline_fps"]
    want = {(e["track"], int(round(e["rec"] * fps)), e["clip"], int(round(e["dur"] * fps))) for e in edl["events"]}
    have = {("%s%d" % ("V" if d["kind"] == "video" else "A", d["track"]), d["start"], d["name"], d["dur"])
            for d in snap["items"] if d["kind"] in ("video", "audio")}
    diffs = [("only in data", x) for x in sorted(want - have)] + [("only live", x) for x in sorted(have - want)]
    extra = [d for d in snap["items"] if d["kind"] == "audio" and d.get("volume") not in (None, 0, 0.0)]
    if extra:
        diffs.append(("live clip gains", len(extra)))
    if diffs:
        log("REFUSE REBUILD: %d differences; switch to in-place mode for good (mode.locked_in_place = true)" % len(diffs))
        for d in diffs[:30]:
            log("   %s %s" % d)
    else:
        log("live timeline matches its data: a rebuild loses nothing")
    return diffs


def place_titles(cfg, suffix, ids=None, log=print):
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    fps = cfg["resolve"]["timeline_fps"]
    st = tl.GetStartFrame()
    with open(wfconfig.work_path(cfg, "titles", "titles.json"), encoding="utf-8") as f:
        titles = [t for t in json.load(f) if not ids or t["id"] in ids]
    locked = [k for k in range(1, tl.GetTrackCount("video") + 1) if tl.GetIsTrackLocked("video", k)]
    if locked:
        raise RC.ResolveError("video tracks %s are locked: the insert would fail; unlock them first" % locked)
    while tl.GetTrackCount("video") < 3:
        tl.AddTrack("video")
    tail = tl.GetEndFrame() + int(10 * fps)          # insert past the end, then move into place
    for t in titles:
        tl.SetMarkInOut(tail - st, tail - st + t["dur"] - 1)
        it = tl.InsertFusionCompositionIntoTimeline()
        tl.ClearMarkInOut()
        if not it:
            log("TITLE insert failed: %s" % t["id"])
            continue
        moved = tl.MoveItems([it], {"trackIndex": 3, "startFrame": st + int(round(t["t"] * fps))})
        comp = it.ImportFusionComp(t["comp"])
        names = it.GetFusionCompNameList() or []
        if names:
            it.LoadFusionCompByName(names[-1])
            for n in names[:-1]:
                it.DeleteFusionCompByName(n)
        log("TITLE %s: at %.2f s, %d fr, V3 moved=%s, comp=%s" % (t["id"], (it.GetStart() - st) / fps, it.GetDuration(), moved, bool(comp)))
    RC.save(pm)
    log("Check each title with a 1-frame TIFF render (the still export only grabs V1).")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Project setup, build from data, hand-edit guard, titles")
    ap.add_argument("action", choices=["setup", "build", "guard", "titles"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--markers")
    ap.add_argument("--edl")
    ap.add_argument("--timeline")
    ap.add_argument("--ids")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "setup":
        setup(cfg, a.markers)
    elif a.action in ("build", "guard"):
        with open(a.edl, encoding="utf-8") as f:
            edl = json.load(f)
        if a.action == "build":
            build(cfg, edl)
        else:
            return 1 if guard(cfg, edl, a.timeline) else 0
    else:
        place_titles(cfg, a.timeline, a.ids.split(",") if a.ids else None)
