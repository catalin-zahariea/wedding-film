"""Clock sync: put every camera and recorder on the reference camera's clock. Read-only on media.

Audio (proven): an onset-strength "audio timeline" of the reference camera is built from its clip start
times; each clip of another camera (first 120 s) and each recorder file (3 min from the middle) is located
in it by normalised cross-correlation. A match counts when its peak is at least `min_peak_ratio` times the
best peak more than 5 s away. A camera's offset is the median of its accepted matches.

Visual pairs (proven by hand, semi-automatic here): for cameras without audio (drones), the user confirms
moments seen by both cameras; the offset is the mean over pairs. Clocks with 1 s resolution make this
about +/-1 s.

Offsets are seconds ADDED to a device's own clock to land on the reference clock.

    python scripts/wfrun.py clocksync --config wedding.toml            # audio cameras + recorders
    python scripts/wfrun.py clocksync --config wedding.toml --visual   # from <work>/sync/visual_pairs.json
"""
import json
import os
from datetime import datetime

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media

SR = 8000
HOP = 80            # 100 feature frames per second
WIN = 256
FPS = SR // HOP


def onset(x):
    """Spectral-flux onset strength, locally normalised over 2 s."""
    if len(x) < WIN * 2:
        return np.zeros(0, np.float32)
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(WIN)[None, :]
    mag = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux]).astype(np.float32)
    k = min(2 * FPS, len(flux))
    c = np.convolve(flux, np.ones(k) / k, mode="same")
    return flux - c


def ncc(template, signal, valid):
    """Normalised cross-correlation of template over signal; valid marks real (non-gap) samples."""
    t = (template - template.mean()) / (template.std() + 1e-9)
    L = len(t)
    nfft = 1 << int(np.ceil(np.log2(len(signal) + L)))
    corr = np.fft.irfft(np.fft.rfft(signal, nfft) * np.conj(np.fft.rfft(t, nfft)), nfft)[:len(signal) - L + 1]
    cs = np.concatenate([[0], np.cumsum(signal)])
    cs2 = np.concatenate([[0], np.cumsum(signal ** 2)])
    cv = np.concatenate([[0], np.cumsum(valid)])
    s = cs[L:] - cs[:-L]
    s2 = cs2[L:] - cs2[:-L]
    cover = (cv[L:] - cv[:-L]) / L
    std = np.sqrt(np.maximum(s2 / L - (s / L) ** 2, 1e-12))
    score = corr / (L * std)
    score[cover < 0.8] = 0      # the template must sit mostly over real reference audio
    return score


def build_reference(cfg, rows, ref_id, log=print):
    media.set_tools(cfg)
    root = cfg["paths"]["media_root"]
    A = [r for r in rows if r["camera"] == ref_id]
    t0 = min(datetime.fromisoformat(r["start_local"]) for r in A)
    t_end = max(datetime.fromisoformat(r["end_local"]) for r in A)
    n = int((t_end - t0).total_seconds() * FPS) + FPS * 60
    timeline = np.zeros(n, np.float32)
    valid = np.zeros(n, np.float32)
    for r in A:
        if r.get("slowmo_in_camera") or r["audio"] == "none":
            continue        # in-camera slow motion: audio not real-time
        f = onset(media.decode_audio(os.path.join(root, r["file"]), SR))
        i = int((datetime.fromisoformat(r["start_local"]) - t0).total_seconds() * FPS)
        timeline[i:i + len(f)] = f[:n - i]
        valid[i:i + len(f)] = 1
    log("reference timeline (%s): %.2f h" % (ref_id, n / FPS / 3600))
    return t0, timeline, valid


def locate(path, t0, timeline, valid, middle_s=None, head_s=120):
    """Where the file's t=0 lands on the reference clock. middle_s: use that many seconds from the middle."""
    f = onset(media.decode_audio(path, SR))
    if middle_s:
        mid = len(f) // 2
        off = max(0, mid - int(middle_s / 2 * FPS))
        f = f[off: off + int(middle_s * FPS)]
    else:
        off = 0
        f = f[:head_s * FPS]
    if len(f) < 10 * FPS:
        return None
    sc = ncc(f, timeline, valid)
    best = int(np.argmax(sc))
    peak = float(sc[best])
    sc2 = sc.copy()
    sc2[max(0, best - 5 * FPS): best + 5 * FPS] = 0
    ratio = peak / (float(sc2.max()) + 1e-9)
    a_time = t0.timestamp() + (best - off) / FPS
    return {"peak": round(peak, 3), "ratio": round(ratio, 2),
            "starts_on_ref_clock": datetime.fromtimestamp(a_time).isoformat(timespec="milliseconds"),
            "_a_time": a_time}


def audio_sync(cfg, rows=None, min_clip_s=15.0, log=print):
    rows = rows or inv.load_rows(cfg)
    ref = wfconfig.reference_camera(cfg)
    ratio_min = cfg["clock_sync"]["min_peak_ratio"]
    t0, timeline, valid = build_reference(cfg, rows, ref["id"], log)
    root = cfg["paths"]["media_root"]
    matches, result = [], {"reference_camera": ref["id"], "cameras": {}, "recorders": {}}
    for cam in cfg["cameras"]:
        if cam["id"] == ref["id"] or cam["clock_method"] != "audio" or not cam["has_audio"]:
            continue
        offs = []
        for r in rows:
            if r["camera"] != cam["id"] or float(r["duration_s"]) < min_clip_s or r.get("slowmo_in_camera"):
                continue
            m = locate(os.path.join(root, r["file"]), t0, timeline, valid)
            if not m:
                continue
            e = {"source": cam["id"], "name": r["name"], "own_start": r["start_local"],
                 "offset_s": round(m["_a_time"] - datetime.fromisoformat(r["start_local"]).timestamp(), 2)}
            e.update({k: v for k, v in m.items() if not k.startswith("_")})
            matches.append(e)
            log(json.dumps(e))
            if m["ratio"] >= ratio_min:
                offs.append(e["offset_s"])
        if offs:
            med = float(np.median(offs))
            # a clip that only matched a similar-sounding moment elsewhere lands far away: list it, don't let it
            # widen the spread (the median already ignores it)
            inl = [o for o in offs if abs(o - med) <= 2.0]
            out_ = [o for o in offs if abs(o - med) > 2.0]
            spread = max(inl) - min(inl)
            iqr = float(np.percentile(inl, 75) - np.percentile(inl, 25))
            # clip start times are whole seconds on most cameras, so the full range is ~1 s; judge the IQR
            result["cameras"][cam["id"]] = {
                "offset_s": round(med, 2), "matches": len(offs), "agreeing": len(inl),
                "agreeing_range_s": round(spread, 2), "agreeing_iqr_s": round(iqr, 2), "outliers_s": out_,
                "spread_warning": bool(iqr > cfg["clock_sync"]["max_spread_s"] or len(inl) < 3)}
        else:
            result["cameras"][cam["id"]] = {"offset_s": None, "matches": 0}
    for rec in cfg["recorders"]:
        base = os.path.join(root, rec["folder"])
        files = inv.camera_files(cfg, dict(rec, exclude=[]))
        for path in files:
            m = locate(path, t0, timeline, valid, middle_s=180)
            if not m:
                continue
            e = {"source": rec["id"], "name": os.path.relpath(path, base)}
            e.update({k: v for k, v in m.items() if not k.startswith("_")})
            matches.append(e)
            log(json.dumps(e))
            if m["ratio"] >= ratio_min:
                result["recorders"].setdefault(rec["id"], []).append(
                    {"file": e["name"], "start_on_reference": m["starts_on_ref_clock"][11:], "ratio": m["ratio"]})
    return result, matches


def visual_offset(cfg, rows=None, pairs=None):
    """pairs: [{"camera": id, "clip": name, "t": s, "ref_clip": name, "ref_t": s}], times in seconds into each clip.
    The reference clip may belong to any camera whose offset is known (the reference camera has offset 0)."""
    rows = rows or inv.load_rows(cfg)
    if pairs is None:
        with open(wfconfig.work_path(cfg, cfg["clock_sync"]["visual_pairs_file"]), encoding="utf-8") as f:
            pairs = json.load(f)
    by_name = {r["name"]: r for r in rows}

    def row(name):
        if name in by_name:
            return by_name[name]
        hits = [n for n in by_name if os.path.splitext(name)[0] in n]
        if len(hits) == 1:
            return by_name[hits[0]]
        raise KeyError("clip %r not in the inventory (%d similar names)" % (name, len(hits)))
    offsets = {}
    for p in pairs:
        r, q = row(p["clip"]), row(p["ref_clip"])
        ref_cam = wfconfig.camera(cfg, q["camera"])
        ref_off = 0.0 if ref_cam["reference_clock"] else ref_cam["clock_offset_s"]
        if ref_off is None:
            raise ValueError("camera %s has no offset yet; sync it first" % q["camera"])
        ref_time = datetime.fromisoformat(q["start_local"]).timestamp() + ref_off + p["ref_t"]
        own_time = datetime.fromisoformat(r["start_local"]).timestamp() + p["t"]
        offsets.setdefault(p["camera"], []).append(ref_time - own_time)
    out = {}
    for cid, offs in offsets.items():
        out[cid] = {"offset_s": round(float(np.mean(offs)), 2), "pairs": len(offs),
                    "spread_s": round(float(max(offs) - min(offs)), 2), "each_s": [round(o, 2) for o in offs],
                    "accuracy_s": 1.0}
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Clock sync (read-only on media)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--visual", action="store_true", help="offsets from the confirmed visual pairs only")
    ap.add_argument("--out", help="output JSON (default <work>/sync/clock_sync.json)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    out = a.out or wfconfig.work_path(cfg, "sync", "clock_sync%s.json" % ("_visual" if a.visual else ""))
    media.ensure_dir(os.path.dirname(out))
    if a.visual:
        res = visual_offset(cfg)
        print(json.dumps(res, indent=1))
        json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
        return
    res, matches = audio_sync(cfg)
    json.dump({"result": res, "matches": matches}, open(out, "w", encoding="utf-8"), indent=1)
    print(json.dumps(res, indent=1))
    print("Write the offsets into the config (cameras[].clock_offset_s, recorders[].start_on_reference) after review.")
