"""Cuts against the music: measure (table + random baseline) and plan a beat re-cut. Offline; never touches Resolve.

table (status: proven): from a live snapshot and a Resolve audio render of the same timeline.
  1) playback lag per music clip: render vs song file at the clip's source position (+ = plays late); one lag
     per file = median of readings with correlation >= 0.5 (the delay belongs to the file).
  2) every picture cut (V1 joins, V2 cover edges): the song audible there (the newest clip at a song change),
     lag-corrected song time, offset in frames to the nearest beat / downbeat / phrase / accent (- = cut before),
     the nearest strong accent heard in the render itself, and whether it sits under dialogue.
  3) per song: share within 2 frames of each target, against CHANCE (random cut times over the same song spans).

plan (method proven on one version; the global re-cut of the final pass was intended): v4 method.
  slow songs: each cut rolls onto the nearest clearly audible note, grid downbeat or phrase start within
  +-max_roll frames, preferring phrase > downbeat > half bar > note (every 12 frames moved costs 1), landing
  `beat_early_frames` before the note. Fast songs: onto beats (phrase > downbeat > beat), no lead.
  Roll edits: outgoing longer, incoming shorter by the same amount (or the reverse); both keep sync.
  Left alone: cuts under dialogue or camera voices (+-0.2 s), within 1 s of a song change or a music gap, next to
  a faded shot, at a title edge, under a V2 cover, at a transition; songs listed in --skip-songs.
  Checks: source handles, minimum shot length (slow 1.0 s, fast 0.5 s, never shorter than now), and newly shown
  frames no shakier than the shot already is.

    python scripts/wfrun.py cutsync table --config c.toml --snapshot snap.json --timeline Highlight --render a.mov --out cuts.csv
    python scripts/wfrun.py cutsync plan  --config c.toml --snapshot snap.json --timeline Highlight --out plan.json
"""
import csv
import json
import os
from collections import Counter

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media
from . import snapshot as snapmod

SR = 22050


def _grid(cfg, path=None):
    with open(path or wfconfig.work_path(cfg, "music", "grid.json"), encoding="utf-8") as f:
        return json.load(f)


def _feel(cfg):
    return {os.path.basename(s["file"]): s["feel"] for s in cfg["music"]}


def short(name):
    return os.path.splitext(os.path.basename(name))[0]


def nearest(arr, x):
    arr = np.asarray(arr)
    if not len(arr):
        return None
    i = int(np.clip(np.searchsorted(arr, x), 1, len(arr) - 1))
    return arr[i] if abs(arr[i] - x) < abs(arr[i - 1] - x) else arr[i - 1]


def music_items(items, G):
    music = sorted([d for d in items if d["kind"] == "audio" and os.path.basename(d.get("file") or "") in G],
                   key=lambda d: d["start"])
    for m in music:
        m["song"] = os.path.basename(m["file"])
    return music


# ---------------------------------------------------------------- table
def table(cfg, snap_tl, render_path, grid_path=None, log=print):
    import librosa
    from scipy.ndimage import maximum_filter1d
    media.set_tools(cfg)
    TF = cfg["resolve"]["timeline_fps"]
    G = _grid(cfg, grid_path)
    feel = _feel(cfg)
    mix = media.decode_audio(render_path, SR, dtype="f32")
    items = snap_tl["items"]
    music = music_items(items, G)
    dlg = [d for d in items if d["kind"] == "audio" and d["track"] == 1]
    for m in music:
        m["t0"], m["t1"], m["s0"] = m["start"] / TF, m["end"] / TF, m["src_start"] / TF
    lags = {}
    for m in music:
        others = [o for o in music if o is not m and o["t0"] < m["t1"] and o["t1"] > m["t0"]]
        a, b = m["t0"] + 0.6, m["t1"] - 0.6
        for o in others:
            if o["t0"] <= a < o["t1"]:
                a = o["t1"] + 0.1
            if o["t0"] < b <= o["t1"]:
                b = o["t0"] - 0.1
        if b - a > 12:
            c = (a + b) / 2
            a, b = c - 6, c + 6
        if b - a < 2:
            continue
        seg = mix[int(a * SR):int(b * SR)]
        ref = media.decode_audio(m["file"], SR, start=m["s0"] + a - m["t0"] - 0.25, dur=b - a + 0.5, dtype="f32")
        N = 2 ** int(np.ceil(np.log2(len(seg) + len(ref))))
        cc = np.fft.irfft(np.conj(np.fft.rfft(seg, N)) * np.fft.rfft(ref, N))
        lag = int(np.argmax(cc))
        lag = lag if lag < N // 2 else lag - N
        peak = cc.max() / (np.linalg.norm(seg) * np.linalg.norm(ref) + 1e-9)
        if peak >= 0.5:
            lags.setdefault(m["song"], []).append(0.25 - lag / SR)
    LAG = {k: float(np.median(v)) for k, v in lags.items()}
    for m in music:
        m["lag"] = LAG.get(m["song"], 0.0)
    log("per-file playback lag (ms): %s" % {short(k): round(v * 1000, 1) for k, v in LAG.items()})
    env = librosa.onset.onset_strength(y=mix, sr=SR, hop_length=128)
    loc = env / (maximum_filter1d(env, size=int(4 * SR / 128)) + 1e-6)
    on = librosa.util.peak_pick(loc, pre_max=4, post_max=4, pre_avg=12, post_avg=12, delta=0.06, wait=10)
    r_acc = librosa.frames_to_time(on[loc[on] >= 0.35], sr=SR, hop_length=128)
    vid = [d for d in items if d["kind"] == "video"]
    v1 = sorted([d for d in vid if d["track"] == 1], key=lambda d: d["start"])
    cuts = [(d["start"], "V1", d["name"]) for d in v1[1:]]
    cuts += [(d["start"], "V2 in", d["name"]) for d in vid if d["track"] == 2]
    cuts += [(d["end"], "V2 out", d["name"]) for d in vid if d["track"] == 2]
    rows = []
    for f, kind, name in sorted(cuts):
        t = f / TF
        cov = [m for m in music if m["t0"] <= t < m["t1"] - 0.04]
        under = any(d["start"] / TF - 0.2 <= t <= d["end"] / TF + 0.2 for d in dlg)
        row = {"tc": "%d:%05.2f" % (t // 60, t % 60), "t": round(t, 2), "cut": kind, "shot": name, "dialogue": "yes" if under else ""}
        if cov:
            m = max(cov, key=lambda m: m["t0"])
            g = G[m["song"]]
            s = m["s0"] + (t - m["t0"]) - m["lag"]
            row.update({"song": short(m["song"]), "song_t": round(s, 3)})
            for lab, arr in (("beat", g["beats"]), ("downbeat", g["bars"]), ("phrase", g["phrases"]), ("accent", g["accents"])):
                n = nearest(arr, s)
                row[lab + "_fr"] = round((s - n) * TF, 1) if n is not None else ""
            fast = feel.get(m["song"]) == "fast"
            row["target"] = "beat" if fast else "accent"
            row["off_fr"] = row["beat_fr"] if fast else row["accent_fr"]
        ra = nearest(r_acc, t)
        row["render_accent_fr"] = round((t - ra) * TF, 1) if ra is not None else ""
        rows.append(row)
    rng = np.random.default_rng(1)
    lab_key = {"beat": "beats", "accent": "accents", "downbeat": "bars", "phrase": "phrases"}

    def chance(song, lab, n=4000):
        spans = [(m["t0"], m["t1"]) for m in music if short(m["song"]) == song]
        tot = sum(b - a for a, b in spans)
        m0 = next(m for m in music if short(m["song"]) == song)
        arr = np.asarray(G[m0["song"]][lab_key[lab]])
        hits = 0
        for _ in range(n):
            x = rng.uniform(0, tot)
            for a, b in spans:
                if x < b - a:
                    t = a + x
                    mm = max([m for m in music if m["t0"] <= t < m["t1"]], key=lambda m: m["t0"])
                    break
                x -= b - a
            s = mm["s0"] + (t - mm["t0"]) - mm["lag"]
            hits += abs(s - nearest(arr, s)) * TF <= 2
        return hits / n

    summary = {}
    for song in sorted(set(r.get("song", "") for r in rows) - {""}):
        rr = [r for r in rows if r.get("song") == song and r["off_fr"] != "" and not r["dialogue"]]
        if not rr:
            continue
        tgt = rr[0]["target"]
        s = {"cuts": len(rr), "median_abs_off_fr": float(np.median(np.abs([r["off_fr"] for r in rr])))}
        for lab in ([tgt, "downbeat"] if tgt == "beat" else [tgt, "phrase", "downbeat"]):
            o = np.array([r[lab + "_fr"] for r in rr], float)
            s[lab] = {"within_2fr_pct": round(float(np.mean(np.abs(o) <= 2) * 100), 1), "chance_pct": round(chance(song, lab) * 100, 1)}
        summary[song] = s
    summary["_under_dialogue"] = sum(1 for r in rows if r["dialogue"])
    summary["_no_music"] = sum(1 for r in rows if not r.get("song"))
    return rows, summary, LAG


TABLE_KEYS = ["tc", "t", "cut", "shot", "song", "song_t", "dialogue", "target", "off_fr", "beat_fr", "downbeat_fr",
              "phrase_fr", "accent_fr", "render_accent_fr"]


# ---------------------------------------------------------------- plan
PEN_SLOW = {"phrase": 0.0, "downbeat": 0.15, "half-bar": 0.35, "note": 0.6}
PEN_FAST = {"phrase": 0.0, "downbeat": 0.15, "beat": 0.45}


def plan(cfg, snap_tl, grid_path=None, skip_songs=(), motion=None, rows_inv=None):
    TF = cfg["resolve"]["timeline_fps"]
    MAXS = cfg["edit"]["beat_max_roll_frames"]
    LEAD = cfg["edit"]["beat_early_frames"]
    GUARD = int(TF)
    G = _grid(cfg, grid_path)
    feel = _feel(cfg)
    INV = {r["name"]: r for r in (rows_inv or inv.load_rows(cfg))}
    items = json.loads(json.dumps(snap_tl["items"]))          # work on a copy
    mp3_lag = cfg["audio"]["mp3_delay_ms"] / 1000.0
    music = music_items(items, G)
    for m in music:
        m["lag"] = mp3_lag if m["song"].lower().endswith(".mp3") else 0.0
    voice = [(d["start"] - 5, d["end"] + 5) for d in items if d["kind"] == "audio"
             and (d["track"] == 1 or (d.get("file") or "").upper().endswith((".MP4", ".MOV")))]
    v1 = sorted([d for d in items if d["kind"] == "video" and d["track"] == 1], key=lambda d: d["start"])
    v2 = sorted([d for d in items if d["kind"] == "video" and d["track"] == 2], key=lambda d: d["start"])
    v3_edges = [e for d in items if d["kind"] == "video" and d["track"] >= 3 for e in (d["start"], d["end"])]
    trans = [(d["start"], d["end"]) for d in items if d["kind"] == "transition"]

    def audible(f):
        hits = [m for m in music if m["start"] <= f < m["end"] - 1]
        return max(hits, key=lambda m: m["start"]) if hits else None

    changes = [f for f in range(0, snap_tl["end"], 2)
               if ((audible(f - 2) or {}).get("song")) != ((audible(f) or {}).get("song"))]
    TG = {}
    for song, g in G.items():
        bars, ph = np.array(g["bars"]), np.array(g["phrases"])
        half = (bars[:-1] + bars[1:]) / 2

        def near(arr, t, w=0.10):
            return len(arr) and np.min(np.abs(arr - t)) <= w
        acc, rk = np.array(g["accents"]), np.array(g["accent_rank"])
        if feel.get(song) == "fast":
            def rank(t):
                i = int(np.argmin(np.abs(acc - t)))
                return float(rk[i]) if abs(acc[i] - t) <= 0.06 else 0.0
            TG[song] = [(t, "phrase" if near(ph, t, 0.06) else "downbeat" if near(bars, t, 0.06) else "beat", rank(t)) for t in g["beats"]]
        else:
            TG[song] = [(t, "phrase" if near(ph, t) else "downbeat" if near(bars, t) else "half-bar" if near(half, t) else "note", float(r))
                        for t, r in zip(g["accents"], g["accent_rank"])]
            TG[song] += [(float(t), "phrase" if near(ph, t, 0.06) else "downbeat", 0.0) for t in bars if not near(acc, t, 0.06)]
            TG[song].sort()

    def is_fast(song):
        return feel.get(song) == "fast"

    def lead(song):
        return 0 if is_fast(song) else LEAD

    def song_t(m, f):
        return m["src_start"] / TF + (f / TF - m["start"] / TF) - m["lag"]

    def tl_f(m, s):
        return int(round((m["start"] / TF + s - m["src_start"] / TF + m["lag"]) * TF))

    def off_to_target(m, f):
        s = song_t(m, f)
        t, k, _ = min(TG[m["song"]], key=lambda x: abs(x[0] - s))
        return f - (tl_f(m, t) - lead(m["song"])), k

    def steady_ok(it, s0, s1):
        if motion is None:
            return True
        r = INV.get(it["name"])
        if not r:
            return True
        w_new = motion.window(r["camera"], it["name"], min(s0, s1), max(s0, s1) + 0.04)
        w_old = motion.window(r["camera"], it["name"], it["src_start"] / it["src_fps"], it["src_end"] / it["src_fps"])
        if not w_new or not w_old:
            return True
        return w_new["score"] <= max(w_old["score"], 1.0) + 0.5

    def blocked(f):
        if any(a <= f <= b for a, b in voice):
            return "dialogue"
        if any(abs(f - c) < GUARD for c in changes):
            return "song change / no music"
        if any(abs(f - e) <= 2 for e in v3_edges):
            return "title edge"
        if any(a - 2 <= f <= b + 2 for a, b in trans):
            return "transition"
        return None

    def faded(d):
        return any((d.get("fades") or {}).values())

    moves, rows = [], []
    cuts = [("V1", i) for i in range(1, len(v1)) if v1[i - 1]["end"] == v1[i]["start"]] + [("V2in", d) for d in v2] + [("V2out", d) for d in v2]
    cuts.sort(key=lambda c: v1[c[1]]["start"] if c[0] == "V1" else (c[1]["start"] if c[0] == "V2in" else c[1]["end"]))
    for kind, ref in cuts:
        f = v1[ref]["start"] if kind == "V1" else ref["start"] if kind == "V2in" else ref["end"]
        m = audible(f)
        if not m or m["song"] in skip_songs or short(m["song"]) in skip_songs:
            continue
        row = {"tc": "%d:%05.2f" % (f // TF // 60, f / TF % 60), "frame": f, "cut": kind, "song": short(m["song"])}
        o0, k0 = off_to_target(m, f)
        row.update({"before_fr": o0, "before_kind": k0})
        why = blocked(f)
        if kind == "V1":
            a, b = v1[ref - 1], v1[ref]
            if not why and (faded(a) or faded(b)):
                why = "faded shot"
            if not why and any(d["start"] < f < d["end"] for d in v2):
                why = "under a V2 cover"
            if not why and any(abs(f - e) <= 2 for d in v2 for e in (d["start"], d["end"])):
                why = "V2 edge"
        opts = []
        if not why:
            PEN = PEN_FAST if is_fast(m["song"]) else PEN_SLOW
            s = song_t(m, f)
            for t, k, r in TG[m["song"]]:
                if abs(t - s) > (MAXS + 3) / TF:
                    continue
                nf = tl_f(m, t) - lead(m["song"])
                d = nf - f
                au = audible(nf)
                if abs(d) > MAXS or blocked(nf) or (au is not m and (au or {}).get("song") != m["song"]):
                    continue
                opts.append((abs(d) / 12 + PEN[k] - 0.4 * r, d, k, t))
            opts.sort()
        fails, done = [], None
        mins = int(TF * (0.5 if is_fast(m["song"]) else 1.0))
        for cost, d, k, t in opts:
            if d == 0:
                done = (0, k, t)
                break
            if kind == "V1":
                a, b = v1[ref - 1], v1[ref]
                if d > 0 and a["right_offset"] < d + 1:
                    fails.append("handles"); continue
                if d < 0 and b["left_offset"] < -d + 1:
                    fails.append("handles"); continue
                if b["dur"] - d < min(mins, b["dur"]) or a["dur"] + d < min(mins, a["dur"]):
                    fails.append("short"); continue
                if d > 0 and not steady_ok(a, a["src_end"] / a["src_fps"], a["src_end"] / a["src_fps"] + d / TF * a["speed"] / 100):
                    fails.append("shaky"); continue
                if d < 0 and not steady_ok(b, b["src_start"] / b["src_fps"] + d / TF * b["speed"] / 100, b["src_start"] / b["src_fps"]):
                    fails.append("shaky"); continue
                a["end"] += d; a["dur"] += d; a["right_offset"] -= d; a["src_end"] += d / TF * a["speed"] / 100 * a["src_fps"]
                b["start"] += d; b["dur"] -= d; b["left_offset"] += d; b["src_start"] += d / TF * b["speed"] / 100 * b["src_fps"]
                moves.append({"cut": "V1", "frame": f, "d": d, "out": a["name"], "in": b["name"], "song": short(m["song"]), "target": k, "song_t": round(t, 3)})
            else:
                it = ref
                if kind == "V2in":
                    if d < 0 and it["left_offset"] < -d + 1:
                        fails.append("handles"); continue
                    if it["dur"] - d < min(mins, it["dur"]):
                        fails.append("short"); continue
                    if d < 0 and not steady_ok(it, it["src_start"] / it["src_fps"] + d / TF * it["speed"] / 100, it["src_start"] / it["src_fps"]):
                        fails.append("shaky"); continue
                    it["start"] += d; it["dur"] -= d; it["left_offset"] += d; it["src_start"] += d / TF * it["speed"] / 100 * it["src_fps"]
                else:
                    if d > 0 and it["right_offset"] < d + 1:
                        fails.append("handles"); continue
                    if it["dur"] + d < min(mins, it["dur"]):
                        fails.append("short"); continue
                    if d > 0 and not steady_ok(it, it["src_end"] / it["src_fps"], it["src_end"] / it["src_fps"] + d / TF * it["speed"] / 100):
                        fails.append("shaky"); continue
                    it["end"] += d; it["dur"] += d; it["right_offset"] -= d; it["src_end"] += d / TF * it["speed"] / 100 * it["src_fps"]
                moves.append({"cut": kind, "frame": f, "d": d, "item": it["name"], "song": short(m["song"]), "target": k, "song_t": round(t, 3)})
            done = (d, k, t)
            break
        if done:
            d, k, t = done
            row.update({"move_fr": d, "after_fr": off_to_target(m, f + d)[0], "after_kind": k, "note": "already on target" if d == 0 else ""})
        else:
            row.update({"move_fr": 0, "after_fr": o0, "after_kind": k0,
                        "note": why or ("no usable note: " + ",".join(sorted(set(fails))) if fails else "no note within %d fr" % MAXS)})
        rows.append(row)
    summary = {}
    for song in sorted(set(r["song"] for r in rows)):
        rr = [r for r in rows if r["song"] == song]
        b = np.array([r["before_fr"] for r in rr])
        a = np.array([r["after_fr"] for r in rr])
        mv = [abs(r["move_fr"]) for r in rr if r["move_fr"]]
        summary[song] = {"cuts": len(rr), "within_1fr_before_pct": round(float(np.mean(np.abs(b) <= 1) * 100), 1),
                         "within_1fr_after_pct": round(float(np.mean(np.abs(a) <= 1) * 100), 1), "moves": len(mv),
                         "median_move_fr": float(np.median(mv)) if mv else 0.0, "max_move_fr": max(mv) if mv else 0}
    summary["_left_alone"] = dict(Counter(r["note"] for r in rows if r["move_fr"] == 0 and r["note"] != "already on target"))
    return moves, rows, summary


PLAN_KEYS = ["tc", "frame", "cut", "song", "before_fr", "before_kind", "move_fr", "after_fr", "after_kind", "note"]


def _write_csv(path, rows, keys):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Cuts against the music (offline)")
    ap.add_argument("action", choices=["table", "plan"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--timeline", required=True, help="timeline name suffix")
    ap.add_argument("--render", help="audio render of the timeline (table)")
    ap.add_argument("--grid")
    ap.add_argument("--skip-songs", default="", help="comma-separated song files to leave alone (plan)")
    ap.add_argument("--no-motion", action="store_true", help="plan without the steadiness check")
    ap.add_argument("--motion-dir", help="folder of motion scans (default <work>/motion)")
    ap.add_argument("--out", required=True, help="CSV (table) or JSON (plan; a CSV is written next to it)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    tl = snapmod.timeline(snapmod.load(a.snapshot), a.timeline)
    media.ensure_dir(os.path.dirname(os.path.abspath(a.out)))
    if a.action == "table":
        rows, summary, lag = table(cfg, tl, a.render, a.grid)
        _write_csv(a.out, rows, TABLE_KEYS)
        print(json.dumps(summary, indent=1))
    else:
        from .motion import Motion
        mot = None if a.no_motion else Motion(cfg, a.motion_dir)
        moves, rows, summary = plan(cfg, tl, a.grid, tuple(s for s in a.skip_songs.split(",") if s), mot)
        json.dump({"timeline": tl["name"], "moves": moves}, open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        _write_csv(os.path.splitext(a.out)[0] + ".csv", rows, PLAN_KEYS)
        print(json.dumps(summary, indent=1))
