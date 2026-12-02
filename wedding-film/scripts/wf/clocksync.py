"""Clock sync: put every camera and recorder on the reference camera's clock. Read-only on media.

Audio (proven): an onset-strength "audio timeline" of the reference camera is built from its clip start
times; each clip of another camera (first 120 s) is located in it by normalised cross-correlation. A match counts
when its peak is at least `min_peak_ratio` times the best peak more than 5 s away. A camera's offset is the median
of its accepted matches; if they all disagree with that median, the offset is None and the candidates are listed.

Recorders: each file is matched in windows across its whole length (120 s every 240 s), not one window, and the
per-window starts are reported. Starts that agree give one start ("steady"); a slow linear change is clock drift
("drift", in ppm); a change too fast for a clock (over 1000 ppm) or in steps means the recorder dropped audio or was
edited ("dropouts"/"steps"). Then a fine pass (8 s windows every 2 s near the expected place) builds a segment map:
runs of constant start, each placed on its own. Found on a real wedding: two lavalier-type recorders lost about
0.6 s every ~30 s; one window from the middle hid it, and a coarse fit read it as a 2 % clock error. The fine pass
is checked on synthetic data only; on real media, confirm a segment map by ear.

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


def ncc(template, signal, valid, quiet_frac=0.05):
    """Normalised cross-correlation of template over signal; valid marks real (non-gap) samples.

    Guards against false matches (found on a real wedding: silent or zero-filled reference stretches scored
    20,000-90,000 and passed as matches): sums in float64 (float32 running sums over hours of audio lose the small
    variance of a quiet stretch), score 0 where the reference window holds less than `quiet_frac` of the typical
    window's energy, and score 0 above 1 (a true correlation cannot exceed 1)."""
    t = np.asarray(template, np.float64)
    t = (t - t.mean()) / (t.std() + 1e-9)
    signal = np.asarray(signal, np.float64)
    valid = np.asarray(valid, np.float64)
    L = len(t)
    if L == 0 or len(signal) < L:
        return np.zeros(0)
    nfft = 1 << int(np.ceil(np.log2(len(signal) + L)))
    corr = np.fft.irfft(np.fft.rfft(signal, nfft) * np.conj(np.fft.rfft(t, nfft)), nfft)[:len(signal) - L + 1]
    cs = np.concatenate([[0], np.cumsum(signal)])
    cs2 = np.concatenate([[0], np.cumsum(signal ** 2)])
    cv = np.concatenate([[0], np.cumsum(valid)])
    s = cs[L:] - cs[:-L]
    s2 = cs2[L:] - cs2[:-L]
    cover = (cv[L:] - cv[:-L]) / L
    var = s2 / L - (s / L) ** 2
    score = corr / (L * np.sqrt(np.maximum(var, 1e-12)))
    real = cover >= 0.8
    score[~real] = 0            # the template must sit mostly over real reference audio
    if real.any():
        typical = float(np.median(var[real]))
        score[var <= quiet_frac * typical] = 0      # silent or zero-filled reference: no match can sit there
    score[score > 1 + 1e-6] = 0                     # numerical artefact, never a match
    return np.minimum(score, 1.0)


def match(f, timeline, valid, exclude=5 * FPS):
    """Best place of onset array f in timeline: (index, peak, ratio), or None if nothing scored.
    ratio = peak / best peak more than `exclude` frames away; 0 when nothing else scored (no evidence, not a match)."""
    sc = ncc(f, timeline, valid)
    if not len(sc):
        return None
    best = int(np.argmax(sc))
    peak = float(sc[best])
    if peak <= 0:
        return None
    sc2 = sc.copy()
    sc2[max(0, best - exclude): best + exclude] = 0
    second = float(sc2.max())
    return best, peak, (peak / second if second > 0 else 0.0)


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


def _reference_rows(rows, ref_id):
    return [r for r in rows if r["camera"] == ref_id and not r.get("slowmo_in_camera") and r["audio"] != "none"]


def reference_clips(rows, ref_id, t0, n):
    """Which reference clip each timeline frame comes from (-1: none), from the inventory alone; the number is
    the index into reference_clip_names(). Clip starts are whole seconds on most cameras, so two reference clips
    can sit up to ~1 s apart from each other: a recorder's start may change by that much across a clip boundary
    without the recorder changing at all."""
    out = np.full(n, -1, np.int32)
    for k, r in enumerate(_reference_rows(rows, ref_id)):
        i = max(0, int((datetime.fromisoformat(r["start_local"]) - t0).total_seconds() * FPS))
        out[i:i + int(float(r["duration_s"]) * FPS)] = k
    return out


def reference_clip_names(rows, ref_id):
    """Names of the reference clips, in reference_clips() numbering."""
    return [os.path.splitext(r["name"])[0] for r in _reference_rows(rows, ref_id)]


def starts_by_clip(windows, win_s=120, names=None):
    """The recorder's start measured against each reference clip, from the accepted windows: [{"ref_clip",
    "clip" (name, with names), "start" (median), "windows", "file_from_s", "file_to_s", "start_range_s"}].
    A line is placed with the start of the reference clip it sits under: clip starts are whole seconds, so each
    clip gives its own answer (on the source wedding 0.06 s apart, and the vows clip's answer was the right one
    for the vows)."""
    groups = {}
    for w in windows:
        if w["accepted"] and w.get("ref_clip") is not None and w["ref_clip"] >= 0:
            groups.setdefault(w["ref_clip"], []).append(w)
    out = []
    for k, ws in sorted(groups.items(), key=lambda kv: min(w["file_s"] for w in kv[1])):
        st = [w["start"] for w in ws]
        e = {"ref_clip": k, "start": float(np.median(st)), "windows": len(ws),
             "file_from_s": min(w["file_s"] for w in ws), "file_to_s": round(max(w["file_s"] for w in ws) + win_s, 2),
             "start_range_s": round(float(max(st) - min(st)), 3)}
        if names is not None and 0 <= k < len(names):
            e["clip"] = names[k]
        out.append(e)
    return out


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
    m = match(f, timeline, valid)
    if not m:
        return None
    best, peak, ratio = m
    a_time = t0.timestamp() + (best - off) / FPS
    return {"peak": round(peak, 3), "ratio": round(ratio, 2),
            "starts_on_ref_clock": datetime.fromtimestamp(a_time).isoformat(timespec="milliseconds"),
            "_a_time": a_time}


def summarise_offsets(offs, max_spread_s, agree_s=2.0):
    """A camera's offset from its accepted match offsets: the median, with the matches within agree_s of it as
    the agreeing set. If none agree (e.g. two far-apart groups whose median falls between them) the offset is
    None, with the candidates listed for a check by hand."""
    if not offs:
        return {"offset_s": None, "matches": 0}
    med = float(np.median(offs))
    # a clip that only matched a similar-sounding moment elsewhere lands far away: list it, don't let it
    # widen the spread (the median already ignores it)
    inl = [o for o in offs if abs(o - med) <= agree_s]
    out_ = [o for o in offs if abs(o - med) > agree_s]
    if not inl:
        return {"offset_s": None, "matches": len(offs), "agreeing": 0, "median_s": round(med, 2),
                "candidates_s": sorted(offs), "spread_warning": True,
                "warning": "no accepted match lies within %.1f s of their median; pick the offset by hand" % agree_s}
    spread = max(inl) - min(inl)
    iqr = float(np.percentile(inl, 75) - np.percentile(inl, 25))
    # clip start times are whole seconds on most cameras, so the full range is ~1 s; judge the IQR
    return {"offset_s": round(med, 2), "matches": len(offs), "agreeing": len(inl),
            "agreeing_range_s": round(spread, 2), "agreeing_iqr_s": round(iqr, 2), "outliers_s": out_,
            "spread_warning": bool(iqr > max_spread_s or len(inl) < 3)}


def _clock(ts):
    return datetime.fromtimestamp(ts).isoformat(timespec="milliseconds")[11:]


def _clip_at(ref_clip, i):
    if ref_clip is None or not len(ref_clip):
        return None
    return int(ref_clip[min(max(0, i), len(ref_clip) - 1)])


def recorder_windows(f, t0s, timeline, valid, ratio_min, win_s=120, step_s=240, min_s=30, ref_clip=None):
    """Match windows of win_s every step_s across the whole onset array f (plus one ending at the file's end).
    Returns [{"file_s", "start" (reference-clock timestamp of the file's t=0 by this window), "peak", "ratio",
    "accepted", "ref_clip" (reference clip at the match's middle, None without ref_clip)}]."""
    W, step = int(win_s * FPS), int(step_s * FPS)
    pos = list(range(0, max(1, len(f) - W + 1), step))
    if len(f) > W and pos[-1] < len(f) - W - step // 4:
        pos.append(len(f) - W)
    out = []
    for w0 in pos:
        seg = f[w0:w0 + W]
        if len(seg) < min_s * FPS:
            continue
        m = match(seg, timeline, valid)
        if not m:
            continue
        b, peak, ratio = m
        out.append({"file_s": round(w0 / FPS, 2), "start": t0s + (b - w0) / FPS, "peak": round(peak, 3),
                    "ratio": round(ratio, 2), "accepted": bool(ratio >= ratio_min),
                    "ref_clip": _clip_at(ref_clip, b + len(seg) // 2)})
    return out


def classify_starts(file_s, starts, steady_s=0.1, max_clock_ppm=1000.0, outlier_s=3.0, residual_s=0.05,
                    ref_clips=None, clip_round_s=1.0):
    """Judge a recorder from its accepted window starts (file position in s, start as a timestamp).

    steady    all starts within steady_s: one start places the whole file. With ref_clips (the reference clip
              each window matched in), starts within steady_s inside each clip and within clip_round_s overall
              also count: reference clip starts are whole seconds, so clips disagree by up to ~1 s.
    drift     a straight line fits (residual <= residual_s) at a rate a real clock can have (<= max_clock_ppm;
              real clocks are tens of ppm): the start moves slowly along the file.
    dropouts  the start moves faster than any clock: the recorder lost audio (or the file was edited). A coarse
              fit reads this as a clock-rate error; it is not one.
    steps     the starts jump without a straight-line fit: a dropout, a pause or an edit.
    Far-off starts (false matches more than outlier_s from a robust Theil-Sen line) are dropped first."""
    x = np.asarray(file_s, float)
    y = np.asarray(starts, float)
    if not len(x):
        return {"status": "unmatched"}
    o = np.argsort(x)
    x, y = x[o], y[o]
    c = None if ref_clips is None else np.asarray([-1 if v is None else v for v in ref_clips])[o]
    if len(x) == 1:
        return {"status": "single", "start": float(y[0]), "outliers": 0,
                "warning": "one window matched: drift or dropouts cannot be seen"}
    i, j = np.triu_indices(len(x), 1)
    dx = x[j] - x[i]
    slope = float(np.median((y[j] - y[i])[dx > 0] / dx[dx > 0])) if np.any(dx > 0) else 0.0
    icpt = float(np.median(y - slope * x))
    keep = np.abs(y - (icpt + slope * x)) <= outlier_s
    if keep.sum() < 2:
        keep[:] = True
    n_out = int((~keep).sum())
    x, y = x[keep], y[keep]
    res = {"outliers": n_out, "start_range_s": round(float(y.max() - y.min()), 3)}
    if y.max() - y.min() <= steady_s:
        res.update(status="steady", start=float(np.median(y)))
        return res
    if c is not None:
        c = c[keep]
        within = max(float(np.ptp(y[c == k])) for k in set(c.tolist()))
        if within <= steady_s and y.max() - y.min() <= clip_round_s and len(set(c.tolist())) > 1:
            res.update(status="steady", start=float(np.median(y)),
                       note="starts differ only between reference clips (whole-second clip starts)")
            return res
    b, a = np.polyfit(x, y, 1)
    rms = float(np.sqrt(np.mean((y - (a + b * x)) ** 2)))
    ppm = float(b) * 1e6
    res.update(rate_ppm=round(ppm, 1), fit_residual_s=round(rms, 3))
    if abs(ppm) > max_clock_ppm:
        res.update(status="dropouts", start=float(y[0]),
                   warning="start moves %.2f s per minute of file: too fast for a clock, so the recorder dropped "
                           "audio or was edited; one start places only the head of the file" % (b * 60))
    elif rms <= residual_s and len(x) >= 3:
        res.update(status="drift", start=float(a),
                   warning="clock drift %.0f ppm (%.0f ms per hour)" % (ppm, ppm * 3.6))
    else:
        res.update(status="steps", start=float(y[0]),
                   warning="start jumps along the file (dropout, pause or edit); one start places only the head")
    return res


def track_fine(f, t0s, timeline, valid, guide, win_s=8, step_s=2, search_s=3, ratio_min=1.6, ref_clip=None):
    """Short windows searched near the expected place, guide(file_s) -> expected start timestamp.
    Returns [(file_s, start, peak, ratio, good, ref_clip)]. Checked on synthetic data only."""
    W, S, step = int(win_s * FPS), int(search_s * FPS), int(step_s * FPS)
    pts = []
    for w0 in range(0, len(f) - W + 1, step):
        exp = int(round((guide(w0 / FPS) - t0s) * FPS)) + w0
        lo, hi = max(0, exp - S), min(len(timeline), exp + W + S)
        if hi - lo < W + FPS:
            continue
        m = match(f[w0:w0 + W], timeline[lo:hi], valid[lo:hi], exclude=int(0.2 * FPS))
        if not m:
            continue
        b, peak, ratio = m
        pts.append((w0 / FPS, t0s + (lo + b - w0) / FPS, peak, ratio, ratio >= ratio_min,
                    _clip_at(ref_clip, lo + b + W // 2)))
    return pts


def segments(pts, win_s=8, tol=0.03):
    """Runs of constant start among the good fine points, split also where the reference clip changes:
    [{"file_from_s", "file_to_s", "start", "windows", "ref_clip"}]."""
    segs, cur = [], None
    for p in pts:
        w, st, good = p[0], p[1], p[4]
        clip = p[5] if len(p) > 5 else None
        if not good:
            continue
        if cur and clip == cur["clip"] and abs(st - cur["sum"] / cur["n"]) <= tol:
            cur["to"] = w + win_s
            cur["n"] += 1
            cur["sum"] += st
        else:
            if cur:
                segs.append(cur)
            cur = {"from": w, "to": w + win_s, "n": 1, "sum": st, "clip": clip}
    if cur:
        segs.append(cur)
    return [{"file_from_s": round(c["from"], 2), "file_to_s": round(c["to"], 2), "start": c["sum"] / c["n"],
             "windows": c["n"], "ref_clip": c["clip"]} for c in segs if c["n"] >= 2]


def sync_recorder(f, t0s, timeline, valid, ratio_min, win_s=120, step_s=240, fine=True, ref_clip=None,
                  ref_names=None, **classify_kw):
    """Coarse windows across one recorder file (onset array f), a verdict, the start per reference clip, and for
    dropouts or steps a fine segment map. t0s: the timeline's start as a timestamp; ref_clip: reference_clips()
    for the timeline; ref_names: reference_clip_names(), to name the clips."""
    wins = recorder_windows(f, t0s, timeline, valid, ratio_min, win_s, step_s, ref_clip=ref_clip)
    acc = [w for w in wins if w["accepted"]]
    v = classify_starts([w["file_s"] for w in acc], [w["start"] for w in acc],
                        ref_clips=None if ref_clip is None else [w["ref_clip"] for w in acc], **classify_kw)
    out = {"status": v.pop("status"), "length_s": round(len(f) / FPS, 1), "windows_matched": len(wins),
           "windows_accepted": len(acc)}
    if "start" in v:
        out["start_on_reference"] = _clock(v.pop("start"))
    out.update(v)
    by = starts_by_clip(wins, win_s, ref_names)
    if len(by) > 1 and out["status"] in ("steady", "drift"):
        out["note"] = ("starts differ by %.3f s between reference clips (whole-second clip starts): place each line "
                       "with the start of the reference clip it sits under (by_reference_clip)"
                       % (max(b["start"] for b in by) - min(b["start"] for b in by)))
    out["by_reference_clip"] = [dict({k: v for k, v in b.items() if k != "start"}, start_on_reference=_clock(b["start"]))
                                for b in by]
    out["windows"] = [dict(w, start=_clock(w["start"])) for w in wins]
    if fine and out["status"] in ("dropouts", "steps") and len(acc) >= 2:
        xs = np.array([w["file_s"] for w in acc])
        ys = np.array([w["start"] for w in acc])
        o = np.argsort(xs)
        pts = track_fine(f, t0s, timeline, valid, lambda s: float(np.interp(s, xs[o], ys[o])), ratio_min=ratio_min,
                         ref_clip=ref_clip)
        segs = segments(pts)
        out["fine_windows"] = len(pts)
        out["fine_matched"] = sum(1 for p in pts if p[4])
        if segs:
            # a jump across a reference clip boundary may be the clip's whole-second start: count only jumps
            # inside one reference clip
            same = [(a, b) for a, b in zip(segs, segs[1:]) if a["ref_clip"] == b["ref_clip"]]
            jumps = [b["start"] - a["start"] for a, b in same]
            every = [b["file_from_s"] - a["file_from_s"] for a, b in same]
            out["segment_jump_median_s"] = round(float(np.median(jumps)), 3) if len(jumps) else None
            out["segment_every_median_s"] = round(float(np.median(every)), 1) if len(every) else None
            out["start_on_reference"] = _clock(segs[0]["start"])
        out["segments"] = [dict(g, start_on_reference=_clock(g.pop("start"))) for g in segs]
    return out


def audio_sync(cfg, rows=None, min_clip_s=15.0, log=print, rec_win_s=120, rec_step_s=240):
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
        result["cameras"][cam["id"]] = summarise_offsets(offs, cfg["clock_sync"]["max_spread_s"])
    ref_clip = reference_clips(rows, ref["id"], t0, len(timeline))
    ref_names = reference_clip_names(rows, ref["id"])
    for rec in cfg["recorders"]:
        base = os.path.join(root, rec["folder"])
        files = inv.camera_files(cfg, dict(rec, exclude=[]))
        for path in files:
            f = onset(media.decode_audio(path, SR))
            if len(f) < 30 * FPS:
                continue
            name = os.path.relpath(path, base)
            r = sync_recorder(f, t0.timestamp(), timeline, valid, ratio_min, rec_win_s, rec_step_s, ref_clip=ref_clip,
                              ref_names=ref_names)
            matches.extend(dict(w, source=rec["id"], name=name) for w in r["windows"])
            log(json.dumps({k: v for k, v in dict(r, source=rec["id"], name=name).items()
                            if k not in ("windows", "segments", "by_reference_clip")}))
            if r["windows_accepted"]:
                acc = [w["ratio"] for w in r["windows"] if w["accepted"]]
                result["recorders"].setdefault(rec["id"], []).append(
                    dict({"file": name, "ratio": round(float(np.median(acc)), 2)}, **r))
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
    print("Write the offsets into the config after review: cameras[].clock_offset_s, recorders[].start_on_reference,\n"
          "and recorders[].starts_by_reference_clip ({clip: start} from by_reference_clip) when the clips disagree.")
