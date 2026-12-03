"""Live timeline items: snapshot, replace in place, place, ripple, transitions. Standard library only.
Ported from the source wedding's live_items (status: proven there on throwaway copies and the real timelines;
this port is untested against Resolve until the throwaway-project test).

Key facts (see references/api-quirks.md):
- replace = non-ripple delete + re-append at the same record frame with the same NATIVE source range
  (GetSourceStartFrame; GetLeftOffset counts timeline frames scaled by speed), at 100 % then SetSpeed, then every
  Inspector property, colour, enabled state and markers. The new item is never stabilized.
- AppendToTimeline can land a 50p in-point one native frame off: read back and re-place compensated.
- Audio items on one track must not overlap, even by one frame.
- Picture fades are Cross Dissolve transitions (AddTransition); SetFades on video items is not saved.
- Transitions are listed by GetItemListInTrack like clips; clips() filters them out.
"""
import json
import os
import re
import time

from . import config as wfconfig
from . import resolve_conn as RC


def _src_fps(mpi, default=25.0):
    try:
        return float(mpi.GetClipProperty("FPS") or default)
    except Exception:
        return float(default)


def is_transition(it):
    try:
        return it.GetProperty("TransitionType") or None
    except Exception:
        return None


def clips(tl, kind, track):
    return [it for it in tl.GetItemListInTrack(kind, track) or [] if not is_transition(it)]


def item_info(it, st, kind, track):
    mpi = it.GetMediaPoolItem()
    d = {"kind": kind, "track": track, "name": it.GetName(), "start": it.GetStart() - st, "end": it.GetEnd() - st,
         "dur": it.GetDuration(), "left_offset": it.GetLeftOffset(), "right_offset": it.GetRightOffset(),
         "src_start": it.GetSourceStartFrame(), "src_end": it.GetSourceEndFrame(), "enabled": it.GetClipEnabled(),
         "color": it.GetClipColor(), "markers": {str(k): v for k, v in (it.GetMarkers() or {}).items()},
         "media_id": mpi.GetUniqueId() if mpi else None, "file": mpi.GetClipProperty("File Path") if mpi else None,
         "src_fps": _src_fps(mpi) if mpi else None}
    if kind == "video":
        d["speed"] = (it.GetSpeed() or {}).get("Percentage", 100.0)
        d["props"] = it.GetProperty() or {}
        d["fusion"] = it.GetFusionCompCount()
        g = it.GetNodeGraph()
        d["nodes"] = g.GetNumNodes() if g else None
        d["lut"] = g.GetLUT(1) if g else None
        d["fades"] = it.GetFades()
    else:
        d["volume"] = it.GetProperty("AudioVolume")
        d["fades"] = it.GetFades()
    return d


def snapshot(tl):
    st = tl.GetStartFrame()
    out = []
    for kind in ("video", "audio"):
        for k in range(1, (tl.GetTrackCount(kind) or 0) + 1):
            for it in tl.GetItemListInTrack(kind, k) or []:
                tt = is_transition(it)
                if tt:
                    out.append({"kind": "transition", "track": k, "on": kind, "name": it.GetName(), "type": tt,
                                "start": it.GetStart() - st, "end": it.GetEnd() - st, "dur": it.GetDuration()})
                else:
                    out.append(item_info(it, st, kind, k))
    tracks = {kind: {str(k): {"name": tl.GetTrackName(kind, k), "enabled": tl.GetIsTrackEnabled(kind, k),
                              "locked": tl.GetIsTrackLocked(kind, k)} for k in range(1, (tl.GetTrackCount(kind) or 0) + 1)}
              for kind in ("video", "audio")}
    return {"name": tl.GetName(), "start_frame": st, "end": tl.GetEndFrame() - st,
            "markers": {str(k): v for k, v in (tl.GetMarkers() or {}).items()}, "tracks": tracks, "items": out}


def snapshot_project(p, suffixes=None):
    """Snapshot every timeline (or those ending with a suffix), each made current while read."""
    cur = p.GetCurrentTimeline()
    out = {}
    for name, tl in RC.timelines(p).items():
        if suffixes and not any(name.endswith(s) for s in suffixes):
            continue
        p.SetCurrentTimeline(tl)
        out[name] = snapshot(tl)
    if cur:
        p.SetCurrentTimeline(cur)
    return out


def write_snapshot(path, snap):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, path)      # never leave a half-written snapshot (a crash once zero-filled fresh files)


def find(tl, track, start_rel, name=None, kind="video"):
    st = tl.GetStartFrame()
    for it in clips(tl, kind, track):
        if it.GetStart() - st == start_rel and (name is None or it.GetName() == name):
            return it
    return None


def _walk(folder):
    for c in folder.GetClipList() or []:
        yield c
    for s in folder.GetSubFolderList() or []:
        yield from _walk(s)


def media_by_id(mp, uid):
    for c in _walk(mp.GetRootFolder()):
        if c.GetUniqueId() == uid:
            return c
    return None


def media_by_name(mp, name):
    hits = [c for c in _walk(mp.GetRootFolder()) if c.GetName() == name]
    if len(hits) != 1:
        raise ValueError("%s: %d media pool items" % (name, len(hits)))
    return hits[0]


def _append(p, mpi, s, span, st, rec, track, media_type):
    res = p.GetMediaPool().AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": s, "endFrame": s + span,
                                              "recordFrame": st + rec, "trackIndex": track, "mediaType": media_type}])
    if not (res and res[0]):
        raise RC.ResolveError("append failed at %d on track %d" % (rec, track))
    return res[0]


def place_video(p, tl, mpi, src_start, rec_start, length, track=1, speed=100.0, props=None, color=None, markers=None, fps=25):
    """Video-only item: src_start in native source frames, rec_start/length in timeline frames (relative)."""
    st = tl.GetStartFrame()
    span100 = int(round(length * _src_fps(mpi, fps) / fps))
    new = _append(p, mpi, src_start, span100, st, rec_start, track, 1)
    got = new.GetSourceStartFrame()
    if got != src_start and abs(got - src_start) == 1:
        if not tl.DeleteClips([new], False):
            raise RC.ResolveError("delete failed")
        new = _append(p, mpi, src_start + (src_start - got), span100, st, rec_start, track, 1)
    if abs(speed - 100) > 0.01:
        new.SetSpeed({"Percentage": speed})
    for k, v in (props or {}).items():
        if new.GetProperty(k) != v:
            new.SetProperty(k, v)
    if color:
        new.SetClipColor(color)
    for f, m in (markers or {}).items():
        new.AddMarker(float(f), m["color"], m["name"], m["note"], m["duration"], m.get("customData", ""))
    return new


def _track_of(tl, it):
    for k in range(1, tl.GetTrackCount("video") + 1):
        if any(x.GetUniqueId() == it.GetUniqueId() for x in clips(tl, "video", k)):
            return k
    raise ValueError("item not on a video track")


def replace_video(p, tl, it, src_start=None, rec_start=None, length=None, speed=None, track=None, mpi=None, fps=25):
    """Delete a video item (no ripple) and append it again; same media/source/position/length/speed unless
    overridden. Never stabilized. Returns (new_item, info_before)."""
    st = tl.GetStartFrame()
    trk = track or _track_of(tl, it)
    before = item_info(it, st, "video", trk)
    mpi = mpi or it.GetMediaPoolItem()
    if not tl.DeleteClips([it], False):
        raise RC.ResolveError("delete failed")
    new = place_video(p, tl, mpi, before["src_start"] if src_start is None else src_start,
                      before["start"] if rec_start is None else rec_start, before["dur"] if length is None else length,
                      trk, before["speed"] if speed is None else speed, before["props"], before["color"],
                      before["markers"] if mpi.GetUniqueId() == before["media_id"] else None, fps)
    if before["enabled"] is False:
        new.SetClipEnabled(False)
    return new, before


def place_audio(p, tl, mpi, src, rec, n, trk, vol, fades, color=None, markers=None, fps=25):
    """Audio-only item: src in the clip's own frame units (camera clips at their rate, music at the timeline
    rate), rec/n in timeline frames. Asserts it landed exactly (items on one track must not overlap)."""
    st = tl.GetStartFrame()
    span = int(round(n * _src_fps(mpi, fps) / fps))
    it = _append(p, mpi, src, span, st, rec, trk, 2)
    it.SetProperty("AudioVolumeEnabled", True)
    it.SetProperty("AudioVolume", float(vol))
    it.SetFades(fades)
    if color:
        it.SetClipColor(color)
    for f, m in (markers or {}).items():
        it.AddMarker(int(f), m["color"], m["name"], m["note"], m["duration"], m.get("customData", ""))
    got = (it.GetStart() - st, it.GetDuration())
    if got != (rec, n):
        raise RC.ResolveError("audio placed at %s, wanted %s" % (got, (rec, n)))
    return it


def ripple(tl, delta, frm, log=print):
    """Move every item starting at or after frame frm (all tracks) by delta frames, plus timeline markers."""
    st = tl.GetStartFrame()
    mov = [it for kind in ("video", "audio") for k in range(1, (tl.GetTrackCount(kind) or 0) + 1)
           for it in (tl.GetItemListInTrack(kind, k) or []) if it.GetStart() - st >= frm]
    if not mov:
        return 0
    before = {it.GetUniqueId(): it.GetStart() for it in mov}
    leftmost = min(it.GetStart() for it in mov)
    if not tl.MoveItems(mov, {"startFrame": float(leftmost + delta)}):
        raise RC.ResolveError("MoveItems failed")
    bad = [it.GetName() for it in mov if it.GetStart() != before[it.GetUniqueId()] + delta]
    if bad:
        raise RC.ResolveError("not moved correctly: %s" % bad)
    mk = {int(f): m for f, m in (tl.GetMarkers() or {}).items() if int(f) >= frm}
    for f in sorted(mk, reverse=delta > 0):
        m = mk[f]
        tl.DeleteMarkerAtFrame(f)
        if not tl.AddMarker(f + delta, m["color"], m["name"], m["note"], m["duration"], m.get("customData", "")):
            raise RC.ResolveError("marker %d" % f)
    log("   rippled %d items and %d timeline markers by %+d fr" % (len(mov), len(mk), delta))
    return len(mov)


def dissolve(it, position, frames, alignment=None):
    """Cross Dissolve on one edge of a video item (to/from black against a gap, or into a neighbour).
    position 'start' | 'end'. Saved with the project, unlike SetFades on video."""
    alignment = alignment or ("right" if position == "start" else "left")
    t = it.AddTransition({"type": "Cross Dissolve", "category": "simple", "position": position,
                          "alignment": alignment, "duration": int(frames)})
    if not t:
        raise RC.ResolveError("AddTransition failed on %s (%s)" % (it.GetName(), position))
    return t


def transitions_on(tl, track=1, kind="video"):
    st = tl.GetStartFrame()
    return [(it, it.GetStart() - st, it.GetEnd() - st) for it in tl.GetItemListInTrack(kind, track) or [] if is_transition(it)]


# ---------------------------------------------------------------- change logs (undo data, one file per apply run)
def change_logs(cfg, tl, what):
    """This timeline's undo logs for one action, oldest first: [(path, undone)]. One file per apply run in
    <backup>/changes/: <what>_<timeline>.<NNN>-<time>.json, renamed <...>.undone.json once undone."""
    d = wfconfig.backup_dir(cfg, "changes")
    pat = re.compile(re.escape("%s_%s" % (what, RC.safe_name(tl.GetName()))) + r"\.(\d+)-[\d-]+(\.undone)?\.json$")
    out = []
    for fn in os.listdir(d) if os.path.isdir(d) else []:
        m = pat.match(fn)
        if m:
            out.append((int(m.group(1)), fn, bool(m.group(2))))
    return [(os.path.join(d, fn), undone) for n, fn, undone in sorted(out)]


def new_change_log(cfg, tl, what, data):
    """Write one apply run's undo data to a new file; an existing log is never written over."""
    d = wfconfig.backup_dir(cfg, "changes")
    os.makedirs(d, exist_ok=True)
    nums = [int(re.search(r"\.(\d+)-[\d-]+(?:\.undone)?\.json$", pth).group(1)) for pth, u in change_logs(cfg, tl, what)]
    n = max(nums or [0]) + 1
    while True:
        lp = os.path.join(d, "%s_%s.%03d-%s.json" % (what, RC.safe_name(tl.GetName()), n, time.strftime("%Y%m%d-%H%M%S")))
        try:
            with open(lp, "x", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1, default=str)
            return lp
        except FileExistsError:
            n += 1


def read_log(lp):
    with open(lp, encoding="utf-8") as f:
        return json.load(f)


def mark_undone(lp):
    done = wfconfig.free_path(os.path.splitext(lp)[0] + ".undone.json")
    os.rename(lp, done)
    return done


def log_to_undo(cfg, tl, what, log_file=None):
    """(path, undone) of the run an undo should revert: log_file if given, else the newest; (None, None) if none.
    Undo after undo does nothing: the newest log is then already undone (older runs only through log_file)."""
    if log_file:
        return log_file, ".undone" in os.path.basename(log_file)
    logs = change_logs(cfg, tl, what)
    return logs[-1] if logs else (None, None)


def media_index(mp):
    """{clip name: [media pool items]} in one walk of the pool (one lookup per event was O(events x clips) RPCs)."""
    idx = {}
    for c in _walk(mp.GetRootFolder()):
        idx.setdefault(c.GetName(), []).append(c)
    return idx


def one(idx, name):
    hits = idx.get(name, [])
    if len(hits) != 1:
        raise ValueError("%s: %d media pool items" % (name, len(hits)))
    return hits[0]
