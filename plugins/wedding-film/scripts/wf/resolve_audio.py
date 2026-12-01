"""Audio in Resolve: idempotent clip gain, ducking by split pieces, voice isolation. Standard library only.
The methods are the source wedding's (proven there); this code is a port, untested until the throwaway-project test.

gain   every audio clip of a timeline to BASE + delta dB. BASE is stored on the first run in the backup folder,
       so re-runs are not cumulative and delta 0 restores it. Clip gain sits before the user's main-bus limiter:
       verify the limiter on a render before raising gain.
duck   no volume keyframes in the API: the music clip is split at the dips. Full-level pieces stay on the clip's
       own track, ducked pieces go on another track (items on one track can't overlap even by one frame), and
       neighbours overlap by the fade length with fades on both, so the level glides. Every piece's source is
       derived from ONE offset (src - rec, whole frames) so pieces stay frame-exact (no flams). The clip's own
       fade-in and fade-out stay on the first and last piece; clip markers are copied into each piece.
       undo restores the original item from the JSON saved by apply.
isolate  Voice Isolation on the items of a track (amount from the config's method: 30).

Dips file (JSON): {"timeline": "<suffix>", "music_track": 2, "music_start": <frame of the item>, "duck_track": 6,
                   "fade_frames": 10, "dips": [{"rec0": f, "rec1": f, "db": -12, "text": "..."}]}

    ResolvePython.exe scripts/wfrun.py resolve_audio gain    --config c.toml --timeline Highlight --delta 4.3
    ResolvePython.exe scripts/wfrun.py resolve_audio duck    --config c.toml --dips dips.json apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_audio isolate --config c.toml --timeline Highlight --track 1 [--amount 30]
"""
import json
import os

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def gain(cfg, suffix, delta, log=print):
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    bp = os.path.join(wfconfig.backup_dir(cfg), "clip_volumes_%s.json" % RC.safe_name(tl.GetName()))
    items = {"A%d@%d@%s" % (k, it.GetStart() - st, it.GetName()): it for k in range(1, tl.GetTrackCount("audio") + 1)
             for it in RI.clips(tl, "audio", k)}
    if not os.path.exists(bp):
        os.makedirs(os.path.dirname(bp), exist_ok=True)
        with open(bp, "w", encoding="utf-8") as f:
            json.dump({k: it.GetProperty("AudioVolume") for k, it in items.items()}, f, ensure_ascii=False, indent=1)
    with open(bp, encoding="utf-8") as f:
        base = json.load(f)
    ok = miss = 0
    for k, it in items.items():
        if k not in base:
            miss += 1
            log("  not in base (left alone): %s" % k)
            continue
        ok += bool(it.SetProperty("AudioVolume", round(float(base[k] or 0) + delta, 2)))
    RC.save(pm)
    log("%s: %d/%d clips at base %+.1f dB, %d unknown; base %s" % (tl.GetName(), ok, len(items), delta, os.path.basename(bp)))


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


def duck(cfg, dips_file, mode, log=print):
    with open(dips_file, encoding="utf-8") as f:
        spec = json.load(f)
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, spec["timeline"])
    st = tl.GetStartFrame()
    fade = int(spec.get("fade_frames", round(cfg["audio"]["duck_fade_s"] * cfg["resolve"]["timeline_fps"])))
    bk = os.path.splitext(dips_file)[0] + "_original.json"
    mt, dt = spec["music_track"], spec["duck_track"]
    if mode == "apply":
        it = RI.find(tl, mt, spec["music_start"], kind="audio")
        if it is None:
            raise RC.ResolveError("no music item at frame %d on A%d (already applied?)" % (spec["music_start"], mt))
        info = RI.item_info(it, st, "audio", mt)
        with open(bk, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1, default=str)
        mpi = it.GetMediaPoolItem()
        off = info["src_start"] - info["start"]          # ONE whole-frame offset for every piece
        vol, fades = float(info["volume"] or 0), info["fades"] or {}
        pcs = _pieces(info["start"], info["end"], spec["dips"], fade)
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
        with open(bk, encoding="utf-8") as f:
            info = json.load(f)
        gone = [it for k in (mt, dt) for it in RI.clips(tl, "audio", k)
                if info["start"] <= it.GetStart() - st < info["end"] and it.GetMediaPoolItem() and it.GetMediaPoolItem().GetUniqueId() == info["media_id"]]
        if gone and not tl.DeleteClips(gone, False):
            raise RC.ResolveError("delete failed")
        mpi = RI.media_by_id(p.GetMediaPool(), info["media_id"])
        RI.place_audio(p, tl, mpi, info["src_start"], info["start"], info["dur"], mt, float(info["volume"] or 0),
                       {k: int(v) for k, v in (info["fades"] or {}).items()}, info["color"] or None, info["markers"],
                       cfg["resolve"]["timeline_fps"])
        log("%s: %d pieces removed, original item restored" % (tl.GetName(), len(gone)))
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
