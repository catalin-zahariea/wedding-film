"""Audio in Resolve: idempotent clip gain, ducking by split pieces, voice isolation. Standard library only.
The methods are the source wedding's (proven there); this code is a port, untested until the throwaway-project test.

gain   every audio clip of a timeline to BASE + delta dB (BASE = its volume before any gain run). The delta each
       clip carries is kept in the backup folder, so re-runs are not cumulative, delta 0 restores, and clips
       moved or split since (duck pieces) are handled. Clip gain sits before the user's main-bus limiter:
       verify the limiter on a render before raising gain.
duck   no volume keyframes in the API: the music clip is split at the dips. Full-level pieces stay on the clip's
       own track, ducked pieces go on another track (items on one track can't overlap even by one frame), and
       neighbours overlap by the fade length with fades on both, so the level glides. Every piece's source is
       derived from ONE offset (src - rec, whole frames) so pieces stay frame-exact (no flams). The clip's own
       fade-in and fade-out stay on the first and last piece; clip markers are copied into each piece.
       undo restores the original item from the JSON saved by apply (<dips>_original.json), then renames that file
       <dips>_original.undone-<time>.json. apply also saves the gain delta the item carries, and undo adds any
       clip gain set by a gain run since, so the restored item stays in step with the gain state file. A second apply does nothing while the original is saved (undo first to
       change the dips); undo with nothing saved does nothing. Dips closer than the fade, or shorter than it, are
       refused before the song is touched.
isolate  Voice Isolation on the items of a track (amount from the config's method: 30).

Dips file (JSON): {"timeline": "<suffix>", "music_track": 2, "music_start": <frame of the item>, "duck_track": 6,
                   "fade_frames": 10, "dips": [{"rec0": f, "rec1": f, "db": -12, "text": "..."}]}
A dip may give "kind" (voice | vows | over_loud_music | ambient | punctuation) instead of "db": its depth then comes
from audio.duck_db in the config. rec0/rec1 are final: the script adds no lead or tail.

    ResolvePython.exe scripts/wfrun.py resolve_audio gain    --config c.toml --timeline Highlight --delta 4.3
    ResolvePython.exe scripts/wfrun.py resolve_audio duck    --config c.toml --dips dips.json apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_audio isolate --config c.toml --timeline Highlight --track 1 [--amount 30]
"""
import json
import os
import time

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def _gain_state_path(cfg, tl):
    return os.path.join(wfconfig.backup_dir(cfg), "clip_gain_%s.json" % RC.safe_name(tl.GetName()))


def _gain_key(track, start, name):
    return "A%d@%d@%s" % (track, start, name)


def _read_gain_state(cfg, tl):
    state_path = _gain_state_path(cfg, tl)
    if not os.path.exists(state_path):
        return {"delta": 0.0, "items": {}}
    with open(state_path, encoding="utf-8") as state_file:
        return json.load(state_file)


def _carried_gain(cfg, tl, track, start, name):
    state = _read_gain_state(cfg, tl)
    return float(state["items"].get(_gain_key(track, start, name), state["delta"]))


def gain(cfg, suffix, delta, log=print):
    """Every audio clip to base + delta dB, where base = its volume before any gain run. The state file records the
    delta each item carries (by track, start and name); an item not in it (moved, split by a duck, or new since
    the last run) is taken to carry the last run's delta, which holds for moved items and duck pieces but not for
    a clip added by hand after a gain run: those are listed for the user to check."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    bp = _gain_state_path(cfg, tl)
    items = {_gain_key(k, it.GetStart() - st, it.GetName()): it for k in range(1, tl.GetTrackCount("audio") + 1)
             for it in RI.clips(tl, "audio", k)}
    state = _read_gain_state(cfg, tl)
    last = float(state["delta"])
    carried = {k: float(state["items"].get(k, last)) for k in items}
    guessed = [k for k in items if k not in state["items"]] if state["items"] else []
    ok = 0
    try:
        for k, it in items.items():
            cur = float(it.GetProperty("AudioVolume") or 0)
            if it.SetProperty("AudioVolume", round(cur - carried[k] + delta, 2)):
                carried[k] = float(delta)
                ok += 1
    finally:
        os.makedirs(os.path.dirname(bp), exist_ok=True)
        with open(bp + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"delta": float(delta), "items": carried}, f, ensure_ascii=False, indent=1)
        os.replace(bp + ".tmp", bp)
        RC.save(pm)
    log("%s: %d/%d clips at base %+.1f dB (was %+.1f); state %s" % (tl.GetName(), ok, len(items), delta, last, os.path.basename(bp)))
    if guessed and last:
        log("  %d clips are new or moved since the last gain run and were taken to carry its %+.1f dB "
            "(right for moved clips and duck pieces; check any clip added by hand): %s" % (len(guessed), last, guessed[:20]))


def _pieces(item_start, item_end, dips, fade):
    """[(rec0, rec1, ducked_db or None)] covering the item; ducked pieces overlap their neighbours by `fade`."""
    out, cur = [], item_start
    for d in sorted(dips, key=lambda d: d["rec0"]):
        a, b = max(item_start, d["rec0"]), min(item_end, d["rec1"])
        if b <= a:
            continue
        out.append((cur, min(item_end, a + fade), None))
        out.append((a, min(item_end, b + fade), d["db"]))
        cur = b
    out.append((cur, item_end, None))
    return [(a, b, db) for a, b, db in out if b > a]


def _check_dips(dips, fade, item_start, item_end):
    """Refuse dips whose pieces would overlap on one track (Resolve rejects that only after the song is deleted).
    Full-level pieces need each dip at least `fade` long; ducked pieces need `fade` frames between dips."""
    cut = []
    for d in sorted(dips, key=lambda d: (d["rec0"], d["rec1"])):
        if d["rec1"] <= d["rec0"]:
            raise RC.ResolveError("dip ends before it starts: %s" % d)
        a, b = max(item_start, d["rec0"]), min(item_end, d["rec1"])
        if b > a:
            cut.append((a, b, d))
    if not cut:
        raise RC.ResolveError("no dip falls inside the music item (frames %d-%d)" % (item_start, item_end))
    bad = []
    for i, (a, b, d) in enumerate(cut):
        if b - a < fade and b < item_end:
            bad.append("dip %d-%d is shorter than the %d-frame fade" % (a, b, fade))
        if i and a < cut[i - 1][1] + fade:
            bad.append("dips %d-%d and %d-%d are less than %d frames apart" % (cut[i - 1][0], cut[i - 1][1], a, b, fade))
    if bad:
        raise RC.ResolveError("nothing changed: %s. Merge dips that close (or shorten fade_frames)." % "; ".join(bad))


def dips_with_depths(cfg, dips):
    config_depths = cfg["audio"]["duck_db"]
    resolved = []
    for dip in dips:
        if "db" not in dip:
            if dip.get("kind") not in config_depths:
                raise RC.ResolveError("dip %s has no db, and its kind %r is not one of audio.duck_db in the config (%s). "
                                      "Nothing changed." % (dip, dip.get("kind"), sorted(config_depths)))
            dip = dict(dip, db=config_depths[dip["kind"]])
        resolved.append(dip)
    return resolved


def _undone_path(bk):
    return wfconfig.free_path(os.path.splitext(bk)[0] + ".undone-%s.json" % time.strftime("%Y%m%d-%H%M%S"))


def duck(cfg, dips_file, mode, log=print):
    """apply twice = once (the saved original is never written over); undo twice = once. After a successful
    undo the saved original is renamed *.undone-<time>.json, so the next apply starts clean."""
    with open(dips_file, encoding="utf-8") as f:
        spec = json.load(f)
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, spec["timeline"])
    st = tl.GetStartFrame()
    fade = int(spec.get("fade_frames", round(cfg["audio"]["duck_fade_s"] * cfg["resolve"]["timeline_fps"])))
    bk = os.path.splitext(dips_file)[0] + "_original.json"
    mt, dt = spec["music_track"], spec["duck_track"]
    if mode == "apply":
        if os.path.exists(bk):
            log("%s: already applied (%s holds the original): nothing changed. To change the dips, run undo first."
                % (tl.GetName(), os.path.basename(bk)))
            return
        it = RI.find(tl, mt, spec["music_start"], kind="audio")
        if it is None:
            raise RC.ResolveError("no music item at frame %d on A%d (already applied?)" % (spec["music_start"], mt))
        info = RI.item_info(it, st, "audio", mt)
        info["gain_delta"] = _carried_gain(cfg, tl, mt, info["start"], info["name"])
        mpi = it.GetMediaPoolItem()
        mid = mpi.GetUniqueId() if mpi else None
        ducked = [x for x in RI.clips(tl, "audio", dt) if x.GetMediaPoolItem() and x.GetMediaPoolItem().GetUniqueId() == mid
                  and x.GetStart() - st < info["end"] and x.GetEnd() - st > info["start"]]
        if ducked:
            raise RC.ResolveError("A%d already holds %d ducked pieces of this song inside frames %d-%d, but %s is missing: "
                                  "the song looks split already. Nothing changed; restore from the phase backup."
                                  % (dt, len(ducked), info["start"], info["end"], os.path.basename(bk)))
        dips = dips_with_depths(cfg, spec["dips"])
        _check_dips(dips, fade, info["start"], info["end"])
        with open(bk, "x", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1, default=str)
        off = info["src_start"] - info["start"]          # ONE whole-frame offset for every piece
        vol, fades = float(info["volume"] or 0), info["fades"] or {}
        pcs = _pieces(info["start"], info["end"], dips, fade)
        if not tl.DeleteClips([it], False):
            raise RC.ResolveError("delete failed")
        for i, (a, b, db) in enumerate(pcs):
            fi = int(fades.get("FadeIn", 0)) if i == 0 else fade
            fo = int(fades.get("FadeOut", 0)) if i == len(pcs) - 1 else fade
            mk = {f: m for f, m in info["markers"].items() if a + off <= float(f) < b + off}
            RI.place_audio(p, tl, mpi, a + off, a, b - a, dt if db is not None else mt, vol + (db or 0.0),
                           {"FadeIn": fi, "FadeOut": fo}, "Teal" if db is not None else info["color"] or None, mk,
                           cfg["resolve"]["timeline_fps"])
        log("%s: music item split into %d pieces (%d ducked)" % (tl.GetName(), len(pcs), sum(1 for x in pcs if x[2] is not None)))
    else:
        if not os.path.exists(bk):
            log("%s: nothing to undo (no %s): nothing changed" % (tl.GetName(), os.path.basename(bk)))
            return
        with open(bk, encoding="utf-8") as f:
            info = json.load(f)
        gone = [it for k in (mt, dt) for it in RI.clips(tl, "audio", k)
                if info["start"] <= it.GetStart() - st < info["end"] and it.GetMediaPoolItem() and it.GetMediaPoolItem().GetUniqueId() == info["media_id"]]
        if gone and not tl.DeleteClips(gone, False):
            raise RC.ResolveError("delete failed")
        mpi = RI.media_by_id(p.GetMediaPool(), info["media_id"])
        restored_volume = float(info["volume"] or 0)
        gain_since_apply = 0.0
        if info.get("gain_delta") is not None:
            gain_since_apply = _carried_gain(cfg, tl, mt, info["start"], info["name"]) - float(info["gain_delta"])
            restored_volume = round(restored_volume + gain_since_apply, 2)
        RI.place_audio(p, tl, mpi, info["src_start"], info["start"], info["dur"], mt, restored_volume,
                       {k: int(v) for k, v in (info["fades"] or {}).items()}, info["color"] or None, info["markers"],
                       cfg["resolve"]["timeline_fps"])
        RC.save(pm)
        done = _undone_path(bk)
        os.rename(bk, done)                              # only once the original is back on the timeline
        log("%s: %d pieces removed, original item restored (undo data kept as %s)"
            % (tl.GetName(), len(gone), os.path.basename(done)))
        if gain_since_apply:
            log("  restored at %+.2f dB: the saved %+.2f dB plus the %+.2f dB of clip gain set since the duck was applied"
                % (restored_volume, float(info["volume"] or 0), gain_since_apply))
        return
    RC.save(pm)


def isolate(cfg, suffix, track, amount=30, log=print):
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    n = 0
    for it in RI.clips(tl, "audio", track):
        n += bool(it.SetProperty("AudioVoiceIsolationEnabled", True)) and bool(it.SetProperty("AudioVoiceIsolationAmount", amount))
    RC.save(pm)
    log("%s A%d: voice isolation %d on %d items" % (tl.GetName(), track, amount, n))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Audio in Resolve: gain, ducking, voice isolation")
    ap.add_argument("action", choices=["gain", "duck", "isolate"])
    ap.add_argument("mode", nargs="?", choices=["apply", "undo"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--timeline")
    ap.add_argument("--delta", type=float)
    ap.add_argument("--dips")
    ap.add_argument("--track", type=int, default=1)
    ap.add_argument("--amount", type=int, default=30)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "gain":
        gain(cfg, a.timeline, a.delta)
    elif a.action == "duck":
        duck(cfg, a.dips, a.mode or "apply")
    else:
        isolate(cfg, a.timeline, a.track, a.amount)
