"""Project setup, timeline building from data, the hand-edit guard, and title placement.
Standard library only (ResolvePython). Methods proven on the source wedding; untested here until the
throwaway-project test.

setup   in the config's project (or --project): used if open, created only if missing while nothing but the empty
        default project is open, else refused (never switches projects): timeline settings, one bin per
        camera with a sub-bin per day section, recorder/music bins, media imported with absolute paths, clip
        markers from a JSON file (tagged with customData so a re-run replaces only its own). A re-run imports
        only files not already in the pool (by file path), so the pool never holds duplicates.
        Playback frame rate is NOT settable through the API: tell the user (manual-steps.md).
build   a NEW timeline from an EDL JSON: {"name", "events": [{"track": "V1"|"A2", "clip": name, "src_in": s,
        "dur": s, "rec": s, "speed": 100}]}. endFrame is exclusive; slowed clips are appended at 100 % with the
        source span scaled, then SetSpeed. Never overwrites a timeline. Every clip is looked up before the
        timeline is created (a missing or doubled clip can't leave a half-built timeline), and a snapshot of the
        result is kept as <backup>/built/<timeline>.json: the reference the guard compares against.
        A build that stops after the timeline exists deletes that timeline again, so the re-run isn't blocked;
        if the process is killed instead, <backup>/built/<timeline>.building.json stays and the re-run says the
        timeline is a leftover to delete by hand. Refused while mode.locked_in_place is set, unless
        --although-locked (a film with no live timeline yet).
guard   diff a live timeline against that built snapshot: every item's position, length, source in, speed,
        Inspector values, colour, markers, enabled state, volume and fades, plus transitions. Without the snapshot
        it falls back to the EDL (weaker). Any difference -> refuse a rebuild and switch to in-place mode for good
        (set mode.locked_in_place in the config). The main-bus limiter is invisible to the API: always ask.
titles  place title comps (from wf.titles) on V3: SetMarkInOut, InsertFusionCompositionIntoTimeline (inserts on V1
        at the In mark; fails if any video track is locked), MoveItems to V3, ImportFusionComp (absolute path).
        Each run logs what it placed (<backup>/changes/titles_*); a re-run replaces this skill's earlier titles of
        the same ids; `titles undo` removes the newest run's. A title that can't be moved or loaded is deleted
        again, and the run fails if the timeline's end moved.

    ResolvePython.exe scripts/wfrun.py resolve_build setup  --config c.toml --markers markers.json
    ResolvePython.exe scripts/wfrun.py resolve_build build  --config c.toml --edl edl.json
    ResolvePython.exe scripts/wfrun.py resolve_build guard  --config c.toml --edl edl.json --timeline Highlight
    ResolvePython.exe scripts/wfrun.py resolve_build titles --config c.toml --timeline Highlight --ids names,date
    ResolvePython.exe scripts/wfrun.py resolve_build titles undo --config c.toml --timeline Highlight [--log <file>]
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


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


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
    have = {}
    for c in RI._walk(root):
        fp = c.GetClipProperty("File Path")
        if fp:
            have.setdefault(_norm(fp), []).append(c.GetName())
    doubled = {f: n for f, n in have.items() if len(n) > 1}
    if doubled:
        log("WARNING: %d files are in the media pool more than once (lookups by name will fail): %s"
            % (len(doubled), sorted(doubled)[:10]))

    def _import(files, what):
        new = [os.path.abspath(f) for f in files if _norm(f) not in have]
        got = mp.ImportMedia(new) or [] if new else []
        for f in new:
            have.setdefault(_norm(f), []).append(os.path.basename(f))
        log("%s: imported %d of %d new, %d already in the pool" % (what, len(got), len(new), len(files) - len(new)))
    for i, cam in enumerate(cfg["cameras"], 1):
        cb = _sub(mp, root, "%02d %s - %s" % (i, cam["label"] or cam["id"], cam["follows"]))
        groups = {}
        for row in rows:
            if row["camera"] == cam["id"]:
                groups.setdefault(_section(cfg, _ref_clock(cfg, row)), []).append(os.path.join(cfg["paths"]["media_root"], row["file"]))
        for sec, files in sorted(groups.items()):
            mp.SetCurrentFolder(_sub(mp, cb, sec))
            _import(files, "%s / %s" % (cam["id"], sec))
    mp.SetCurrentFolder(_sub(mp, root, "%02d Recorders" % (len(cfg["cameras"]) + 1)))
    for rec in cfg["recorders"]:
        base = os.path.join(cfg["paths"]["media_root"], rec["folder"])
        files = [os.path.join(dp, f) for dp, dn, fn in os.walk(base) for f in fn if f.lower().endswith((".wav", ".mp3", ".m4a"))]
        _import(files, "recorder %s" % rec["id"])
    _sub(mp, root, "Music")
    _sub(mp, root, "Timelines")
    if markers_file:
        tag = cfg["resolve"]["marker_tag"]
        with open(markers_file, encoding="utf-8") as f:
            marks = json.load(f)          # [{"clip": name, "t": s, "color": "Red", "name": "...", "note": "..."}]
        idx = RI.media_index(mp)
        n = 0
        for m in marks:
            it = RI.one(idx, m["clip"])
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


def building_marker_path(cfg, name):
    return os.path.join(wfconfig.backup_dir(cfg, "built"), RC.safe_name(name) + ".building.json")


def build(cfg, edl, log=print, although_locked=False):
    if cfg["mode"]["locked_in_place"] and not although_locked:
        raise RC.ResolveError("mode.locked_in_place is set (reason: %s): timelines are no longer built from data, because "
                              "a build drops whatever exists only in the live timeline. Change the live timeline in "
                              "place. Only for a film that has no live timeline yet, re-run with --although-locked. "
                              "Nothing was created." % (cfg["mode"]["locked_reason"] or "none recorded"))
    r, pm, p = RC.connect(cfg)
    marker = building_marker_path(cfg, edl["name"])
    if edl["name"] in RC.timelines(p):
        if os.path.exists(marker):
            with open(marker, encoding="utf-8") as marker_file:
                started = json.load(marker_file)["started"]
            raise RC.ResolveError("timeline %r is the half-built leftover of a build that was interrupted (started %s): "
                                  "it is not a finished version. Delete it in Resolve (Media Pool, right-click the "
                                  "timeline, Delete Selected), then re-run. Nothing was changed." % (edl["name"], started))
        raise RC.ResolveError("timeline %r exists: builds never overwrite; name the new version" % edl["name"])
    mp = p.GetMediaPool()
    idx = RI.media_index(mp)
    bad = {}
    for e in edl["events"]:
        n = len(idx.get(e["clip"], []))
        if n != 1:
            bad[e["clip"]] = n
    if bad:
        raise RC.ResolveError("every clip must be in the media pool exactly once before building (name: count): %s. "
                              "Nothing was created." % bad)
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as marker_file:
        json.dump({"name": edl["name"], "started": datetime.now().isoformat(timespec="seconds")}, marker_file)
    tl = mp.CreateEmptyTimeline(edl["name"])
    if not tl:
        os.remove(marker)
        raise RC.ResolveError("Resolve did not create timeline %r. Nothing was created." % edl["name"])
    try:
        p.SetCurrentTimeline(tl)
        fps = cfg["resolve"]["timeline_fps"]
        st = tl.GetStartFrame()
        for kind, pref in (("video", "V"), ("audio", "A")):
            need = max([int(e["track"][1:]) for e in edl["events"] if e["track"].startswith(pref)] or [1])
            while tl.GetTrackCount(kind) < need:
                tl.AddTrack(kind, "stereo") if kind == "audio" else tl.AddTrack(kind)
        n = 0
        for e in _events(edl):
            mpi = idx[e["clip"]][0]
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
        ref = built_path(cfg, tl.GetName())
        RI.write_snapshot(ref, RI.snapshot(tl))
    except Exception as failure:
        try:
            leftover_deleted = bool(mp.DeleteTimelines([tl]))
        except Exception:
            leftover_deleted = False
        if leftover_deleted:
            os.remove(marker)
        raise RC.ResolveError("build of %r stopped: %s: %s. %s" % (
            edl["name"], type(failure).__name__, failure,
            "The half-built timeline was deleted again: fix the cause and re-run." if leftover_deleted else
            "The half-built timeline could NOT be deleted: delete it in Resolve by hand, then re-run.")) from failure
    os.remove(marker)
    log("built %r: %d events, %.2f s; guard reference %s" % (edl["name"], n, (tl.GetEndFrame() - st) / fps, ref))
    return tl


def built_path(cfg, name):
    return os.path.join(wfconfig.backup_dir(cfg, "built"), RC.safe_name(name) + ".json")


DEFAULT_PROPS = {"ZoomX": 1.0, "ZoomY": 1.0, "Pan": 0.0, "Tilt": 0.0, "RotationAngle": 0.0, "CropLeft": 0.0,
                 "CropRight": 0.0, "CropTop": 0.0, "CropBottom": 0.0, "Opacity": 100.0}
CHECKED = ("name", "dur", "src_start", "speed", "enabled", "color", "volume", "fades", "props", "markers")


def _same(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) < 1e-3
    return a == b


def _key(d):
    return ("%s%d" % ({"video": "V", "audio": "A"}.get(d["kind"], "T" + d.get("on", "")[:1].upper()), d["track"]), d["start"])


def _skill_only(field, a, b, tag):
    """True when the only change is markers this skill adds itself (re-run `resolve_edit markers` after a rebuild)."""
    if field != "markers":
        return False
    changed = [k for k in set(a or {}) | set(b or {}) if not _same((a or {}).get(k), (b or {}).get(k))]
    return all((((a or {}).get(k) or (b or {}).get(k) or {}).get("customData") or "").startswith(tag) for k in changed)


def _diff_snapshots(ref, live, tag):
    """[(label, what)] between the built snapshot and the live timeline."""
    R = {_key(d): d for d in ref["items"]}
    L = {_key(d): d for d in live["items"]}
    out = []
    for k in sorted(set(R) - set(L)):
        out.append(("hand edit", "removed or moved: %s %s %s" % (k[0], k[1], R[k]["name"])))
    for k in sorted(set(L) - set(R)):
        d = L[k]
        who = "this skill?" if (k[0] == "V3" or d["kind"] == "transition" or d.get("color") == "Teal") else "hand edit"
        out.append((who, "added: %s %s %s (%s fr)" % (k[0], k[1], d["name"], d["dur"])))
    for k in sorted(set(R) & set(L)):
        for f in CHECKED:
            a, b = R[k].get(f), L[k].get(f)
            if not _same(a, b):
                out.append(("this skill (markers)" if _skill_only(f, a, b, tag) else "hand edit",
                            "%s %s %s: %s %s -> %s" % (k[0], k[1], L[k]["name"], f, _short(a), _short(b))))
    return out


def _short(v):
    t = json.dumps(v, ensure_ascii=False, default=str)
    return t if len(t) < 80 else t[:77] + "..."


def _diff_edl(cfg, edl, live, tag):
    """The weaker fallback: the EDL plus what a fresh build never has (transitions, colours, markers, disabled
    items, Inspector values away from their defaults)."""
    fps = cfg["resolve"]["timeline_fps"]
    want = {(e["track"], int(round(e["rec"] * fps)), e["clip"], int(round(e["dur"] * fps))): e for e in edl["events"]}
    have = {}
    for d in live["items"]:
        if d["kind"] in ("video", "audio"):
            have[("%s%d" % ("V" if d["kind"] == "video" else "A", d["track"]), d["start"], d["name"], d["dur"])] = d
    out = [("hand edit", "only in data: %s" % (x,)) for x in sorted(set(want) - set(have))]
    out += [("hand edit", "only live: %s" % (x,)) for x in sorted(set(have) - set(want))]
    for k in sorted(set(want) & set(have)):
        e, d = want[k], have[k]
        sf = d.get("src_fps") or fps
        if d["src_start"] != int(round(e["src_in"] * sf)):
            out.append(("hand edit", "%s: source in %s, data %s" % (k, d["src_start"], int(round(e["src_in"] * sf)))))
        if d["kind"] == "video" and not _same(float(d.get("speed") or 100.0), float(e.get("speed", 100.0))):
            out.append(("hand edit", "%s: speed %s, data %s" % (k, d.get("speed"), e.get("speed", 100.0))))
        if d["kind"] == "audio":
            if not _same(float(d.get("volume") or 0.0), float(e.get("volume", 0.0))):
                out.append(("hand edit", "%s: volume %s, data %s" % (k, d.get("volume"), e.get("volume", 0.0))))
            fades = {kk: int(v) for kk, v in (d.get("fades") or {}).items() if v}
            want_f = {kk: int(e.get(x, 0)) for kk, x in (("FadeIn", "fade_in"), ("FadeOut", "fade_out")) if e.get(x, 0)}
            if fades != want_f:
                out.append(("hand edit", "%s: fades %s, data %s" % (k, fades, want_f)))
        props = {p: v for p, v in (d.get("props") or {}).items() if p in DEFAULT_PROPS and not _same(v, DEFAULT_PROPS[p])}
        if props:
            out.append(("hand edit", "%s: Inspector %s" % (k, props)))
        if d.get("color"):
            out.append(("hand edit", "%s: clip colour %s" % (k, d["color"])))
        if d.get("enabled") is False:
            out.append(("hand edit", "%s: disabled" % (k,)))
        if d.get("markers"):
            mk = d["markers"]
            out.append(("this skill (markers)" if _skill_only("markers", {}, mk, tag) else "hand edit", "%s: %d markers" % (k, len(mk))))
    for d in live["items"]:
        if d["kind"] == "transition":
            out.append(("hand edit or this skill", "transition %s on %s%d at %d" % (d["type"], d["on"][:1].upper(), d["track"], d["start"])))
    return out


def guard(cfg, edl, suffix, log=print):
    """Live timeline vs the snapshot taken when it was built (or, without one, its EDL). Returns the differences;
    empty = safe to rebuild. Differences made by this skill's own scripts are labelled, but they refuse the
    rebuild too: a rebuild would lose them."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    live = RI.snapshot(tl)
    tag = cfg["resolve"]["marker_tag"]
    ref = built_path(cfg, tl.GetName())
    if os.path.exists(ref):
        with open(ref, encoding="utf-8") as f:
            diffs = _diff_snapshots(json.load(f), live, tag)
        log("compared with the snapshot taken at build time (%s)" % os.path.basename(ref))
    else:
        diffs = _diff_edl(cfg, edl, live, tag)
        log("no build-time snapshot for %r: compared with the EDL only (weaker: Inspector values are checked only for "
            "Zoom/Pan/Tilt/Rotation/Crop/Opacity)" % tl.GetName())
    if diffs:
        log("REFUSE REBUILD: %d differences; switch to in-place mode for good (mode.locked_in_place = true)" % len(diffs))
        for d in diffs[:40]:
            log("   [%s] %s" % d)
        if len(diffs) > 40:
            log("   ... %d more" % (len(diffs) - 40))
    else:
        log("live timeline matches its build: a rebuild loses nothing on the timeline")
    log("ALWAYS ASK: a main-bus limiter (or any Fairlight bus effect) is invisible to the API and a new timeline "
        "doesn't carry it.")
    return diffs


def _v3_at(tl, start, dur):
    st = tl.GetStartFrame()
    return next((x for x in RI.clips(tl, "video", 3) if x.GetStart() - st == start and x.GetDuration() == dur), None)


def _remove_titles(tl, entries, log):
    """Delete logged titles still where this skill put them; returns those not found."""
    gone = []
    for e in entries:
        it = _v3_at(tl, e["start"], e["dur"])
        if it is None or not tl.DeleteClips([it], False):
            gone.append(e["id"])
    if gone:
        log("   titles not found where they were placed (moved or deleted by hand; left alone): %s" % gone)
    return gone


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
    want = {t["id"] for t in titles}
    for lp, undone in RI.change_logs(cfg, tl, "titles"):        # a re-run replaces this skill's own earlier titles
        if undone:
            continue
        entries = RI.read_log(lp)
        old = [e for e in entries if e["id"] in want]
        if old:
            _remove_titles(tl, old, log)
            keep = [e for e in entries if e["id"] not in want]
            RI.mark_undone(lp)
            if keep:
                RI.new_change_log(cfg, tl, "titles", keep)
            log("   replaced earlier titles %s" % [e["id"] for e in old])
    while tl.GetTrackCount("video") < 3:
        tl.AddTrack("video")
    end0 = tl.GetEndFrame()
    tail = end0 + int(10 * fps)          # insert past the end, then move into place
    placed, failed = [], []
    try:
        for t in titles:
            at, dur = int(round(t["t"] * fps)), int(t["dur"])
            busy = [x.GetName() for x in RI.clips(tl, "video", 3) if x.GetStart() - st < at + dur and x.GetEnd() - st > at]
            if busy:
                failed.append((t["id"], "V3 already holds %s there" % busy))
                continue
            tl.SetMarkInOut(tail - st, tail - st + dur - 1)
            it = tl.InsertFusionCompositionIntoTimeline()
            tl.ClearMarkInOut()
            if not it:
                failed.append((t["id"], "insert failed"))
                continue
            moved = tl.MoveItems([it], {"trackIndex": 3, "startFrame": st + at})
            on_v3 = any(x.GetUniqueId() == it.GetUniqueId() for x in RI.clips(tl, "video", 3))
            if not (moved and on_v3 and it.GetStart() - st == at):
                tl.DeleteClips([it], False)                         # never leave it past the end of V1
                failed.append((t["id"], "move to V3 failed: deleted again"))
                continue
            comp = it.ImportFusionComp(t["comp"])
            names = it.GetFusionCompNameList() or []
            if not comp or not names:
                tl.DeleteClips([it], False)
                failed.append((t["id"], "comp %s did not load: deleted again" % t["comp"]))
                continue
            it.LoadFusionCompByName(names[-1])
            for n in names[:-1]:
                it.DeleteFusionCompByName(n)
            placed.append({"id": t["id"], "track": 3, "start": at, "dur": it.GetDuration()})
            log("TITLE %s: at %.2f s, %d fr on V3" % (t["id"], at / float(fps), it.GetDuration()))
    finally:
        lp = RI.new_change_log(cfg, tl, "titles", placed) if placed else None
        RC.save(pm)
    expect = max([end0] + [st + e["start"] + e["dur"] for e in placed])
    if tl.GetEndFrame() != expect:
        raise RC.ResolveError("the timeline's end moved from %d to %d (expected %d): something stayed past the end"
                              % (end0 - st, tl.GetEndFrame() - st, expect - st))
    log("%d titles placed (undo log %s)" % (len(placed), lp and os.path.basename(lp)))
    if failed:
        raise RC.ResolveError("titles not placed: %s" % failed)
    log("Check each title with a 1-frame TIFF render (the still export only grabs V1).")


def titles_undo(cfg, suffix, log_file=None, log=print):
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    lp, undone = RI.log_to_undo(cfg, tl, "titles", log_file)
    if lp is None or undone:
        log("%s: nothing to undo (%s)" % (tl.GetName(), "no titles log" if lp is None else os.path.basename(lp) + " already undone"))
        return
    entries = RI.read_log(lp)
    gone = _remove_titles(tl, entries, log)
    RC.save(pm)
    RI.mark_undone(lp)
    log("%s: %d titles removed" % (tl.GetName(), len(entries) - len(gone)))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Project setup, build from data, hand-edit guard, titles")
    ap.add_argument("action", choices=["setup", "build", "guard", "titles"])
    ap.add_argument("mode", nargs="?", choices=["apply", "undo"], default="apply", help="titles only")
    ap.add_argument("--log", help="titles undo: the run log to revert (default: the newest)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--markers")
    ap.add_argument("--edl")
    ap.add_argument("--timeline")
    ap.add_argument("--ids")
    ap.add_argument("--although-locked", action="store_true",
                    help="build: allow it while mode.locked_in_place is set (only for a film with no live timeline yet)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "setup":
        setup(cfg, a.markers)
    elif a.action in ("build", "guard"):
        with open(a.edl, encoding="utf-8") as f:
            edl = json.load(f)
        if a.action == "build":
            build(cfg, edl, although_locked=a.although_locked)
        else:
            return 1 if guard(cfg, edl, a.timeline) else 0
    elif a.mode == "undo":
        titles_undo(cfg, a.timeline, a.log)
    else:
        place_titles(cfg, a.timeline, a.ids.split(",") if a.ids else None)
