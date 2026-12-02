"""Dialogue: map camera lines to the field recorder, measure clipping, clean both versions and pick one.
Offline; the original recordings are never modified. Ported from the source wedding (status: proven).

map      predict each line's recorder in-point from the clock offsets (camera clip start + its offset vs the
         recorder's start on the reference clock: the start measured against the reference clip the line sits
         under when the config has recorders[].starts_by_reference_clip, else start_on_reference), refine by
         cross-correlating 1 kHz onset envelopes (+-1 s), and measure the share of clipped samples (|x| >= 32000) in that range.
clean    per version: extract with 0.48 s handles -> declip if clipped -> high-pass 80 Hz twice -> FFT denoise
         (nr 10) -> -3 dB at 250 Hz -> +2 dB at 3.5 kHz -> de-ess -> compressor -> loudness to -18 LUFS ->
         limiter 0.79 -> 15 ms fades. 48 kHz 24-bit. Then Resolve Voice Isolation 30 on the placed line.
pick     the recorder unless it clips >= recorder_clip_limit_pct and the camera version is clean (< 0.5 %) and
         usable (speech SNR >= 10 dB or within 3 dB of the recorder). Ambient lines (applause, kiss, veil, hug)
         ignore SNR, and sit 4 dB lower in the mix. Hard flat-topping (~1 ms) can't be repaired by declipping.

Lines file (JSON): [{"id": "...", "clip": "<camera clip name>", "src_in": s, "dur": s, "ambient": false, "note": ""}]

    python scripts/wfrun.py dialogue --config c.toml --lines lines.json --recorder R1 [--file <recorder file>] --out <dir>
"""
import json
import os
import re
import subprocess
from datetime import datetime

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media

SR = 8000
HOP = 8          # 1000 envelope frames per second
WIN = 64
EFPS = SR // HOP
HANDLE = 0.48
TARGET_LUFS = -18.0


def env(x):
    """High-resolution onset envelope (1 kHz)."""
    n = 1 + (len(x) - WIN) // HOP
    if n <= 1:
        return np.zeros(0, np.float32)
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    e = np.log1p(1000 * np.sqrt((x[idx] ** 2).mean(1)))
    d = np.maximum(0, np.diff(e, prepend=e[0]))
    return (d - d.mean()) / (d.std() + 1e-9)


def best_lag(ref, tpl):
    L = len(tpl)
    nfft = 1 << int(np.ceil(np.log2(len(ref) + L)))
    c = np.fft.irfft(np.fft.rfft(ref, nfft) * np.conj(np.fft.rfft(tpl, nfft)), nfft)[:len(ref) - L + 1]
    cs2 = np.concatenate([[0], np.cumsum(ref ** 2)])
    norm = np.sqrt(np.maximum(cs2[L:] - cs2[:-L], 1e-9)) * np.sqrt(L)
    sc = c / norm
    i = int(np.argmax(sc))
    s2 = sc.copy()
    s2[max(0, i - 200):i + 200] = 0
    return i, float(sc[i]), float(sc[i] / (s2.max() + 1e-9))


def ref_start_s(cfg, row):
    """Clip start on the reference clock, seconds since midnight of the wedding day."""
    cam = wfconfig.camera(cfg, row["camera"])
    off = 0.0 if cam["reference_clock"] else (cam["clock_offset_s"] or 0.0)
    t = datetime.fromisoformat(row["start_local"])
    day0 = datetime.fromisoformat(cfg["wedding"]["date"])
    return (t - day0).total_seconds() + off


def _hms(v):
    h, m, s = v.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def recorder_start_s(rec):
    return _hms(rec["start_on_reference"])


def reference_spans(cfg, rows):
    """[(name without extension, start s, end s)] of the reference camera's clips on its own clock."""
    ref = wfconfig.reference_camera(cfg)
    out = []
    for r in rows:
        if r["camera"] == ref["id"]:
            t = ref_start_s(cfg, r)
            out.append((os.path.splitext(r["name"])[0], t, t + float(r["duration_s"])))
    return out


def recorder_start_for(rec, t, spans):
    """(start s, source) for a line at reference-clock time t: the start measured against the reference clip
    covering t when the config has one for it, else the single start_on_reference."""
    by = rec.get("starts_by_reference_clip") or {}
    for name, a, b in spans:
        if a <= t < b and name in by:
            return _hms(by[name]), name
    return recorder_start_s(rec), "start_on_reference"


def clip_pct(src, t0, dur):
    raw = subprocess.run([media._TOOLS["ffmpeg"], "-v", "error", "-ss", "%.3f" % t0, "-t", "%.3f" % dur, "-i", src, "-f", "s16le", "-"],
                         capture_output=True).stdout
    x = np.abs(np.frombuffer(raw, np.int16).astype(np.int32))
    return float((x >= 32000).mean() * 100) if len(x) else 0.0


def snr_proxy(src, t0, dur):
    raw = subprocess.run([media._TOOLS["ffmpeg"], "-v", "error", "-ss", "%.3f" % t0, "-t", "%.3f" % dur, "-i", src,
                          "-af", "highpass=f=80,highpass=f=80", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout
    m = np.frombuffer(raw, np.int16).astype(np.float64)
    fr = m[: len(m) // 800 * 800].reshape(-1, 800)
    if not len(fr):
        return 0.0
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-3)
    return round(float(np.percentile(db, 90) - np.percentile(db, 10)), 1)


def map_lines(cfg, lines, rec_id, rec_file):
    rows = {r["name"]: r for r in inv.load_rows(cfg)}
    rec = next(r for r in cfg["recorders"] if r["id"] == rec_id)
    spans = reference_spans(cfg, rows.values())
    rec_dur = media.duration(rec_file)
    out = {}
    for ln in lines:
        row = rows[ln["clip"]]
        t = ref_start_s(cfg, row) + ln["src_in"]
        r0, start_from = recorder_start_for(rec, t, spans)
        pred = t - r0
        d = ln["dur"]
        if pred < 0 or pred + d > rec_dur:
            out[ln["id"]] = {"rec_in": None, "note": "outside the recorder file (recorder not running)"}
            continue
        cam_path = os.path.join(cfg["paths"]["media_root"], row["file"])
        tpl = env(media.decode_audio(cam_path, SR, start=ln["src_in"], dur=max(d, 3.0)))
        ref = env(media.decode_audio(rec_file, SR, start=pred - 1.0, dur=max(d, 3.0) + 2.0))
        if len(tpl) < 10 or len(ref) <= len(tpl):
            out[ln["id"]] = {"rec_in": round(pred, 3), "start_from": start_from, "note": "too short to refine"}
            continue
        lag, sc, ratio = best_lag(ref, tpl)
        shift = lag / EFPS - 1.0
        w_in = pred + shift if ratio >= 1.3 else pred
        out[ln["id"]] = {"rec_in": round(w_in, 3), "start_from": start_from, "shift": round(shift, 3), "score": round(sc, 3),
                         "ratio": round(ratio, 2),
                         "clip_pct": round(clip_pct(rec_file, w_in, d), 2)}
    return out


def chain(declip):
    f = ["aresample=48000", "pan=mono|c0=0.5*c0+0.5*c1", "aformat=sample_fmts=flt"]
    if declip:
        f.append("adeclip=window=55:overlap=75:arorder=12:threshold=8:hsize=1500")
    f += ["highpass=f=80:poles=2", "highpass=f=80:poles=2", "afftdn=nr=10:nf=-42:tn=1", "equalizer=f=250:t=q:w=1.0:g=-3",
          "equalizer=f=3500:t=q:w=0.8:g=2", "deesser=i=0.35", "acompressor=threshold=0.1:ratio=2.5:attack=8:release=150:makeup=1"]
    return f


def loudness(path):
    r = subprocess.run([media._TOOLS["ffmpeg"], "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]), float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1])


def clean(src, s_in, dur, out_path, target_lufs=TARGET_LUFS):
    ff = media._TOOLS["ffmpeg"]
    t0 = max(0.0, s_in - HANDLE)
    h = s_in - t0
    d = dur + h + HANDLE
    cp = clip_pct(src, s_in, dur)
    tmp = out_path + ".tmp.wav"
    subprocess.run([ff, "-v", "error", "-y", "-ss", "%.3f" % t0, "-t", "%.3f" % d, "-i", src, "-af", ",".join(chain(cp > 0.02)),
                    "-ac", "2", "-ar", "48000", "-c:a", "pcm_s24le", tmp], check=True)
    g = target_lufs - loudness(tmp)[0]
    subprocess.run([ff, "-v", "error", "-y", "-i", tmp, "-af",
                    "volume=%.2fdB,alimiter=limit=0.79:attack=2:release=50:level=0,afade=t=in:d=0.015,areverse,afade=t=in:d=0.015,areverse" % g,
                    "-c:a", "pcm_s24le", out_path], check=True)
    os.remove(tmp)
    i2, tp2 = loudness(out_path)
    return {"file": out_path, "src_in": round(t0, 3), "handle_in": round(h, 3), "file_dur": round(d, 3), "clip_pct": round(cp, 2),
            "snr_db": snr_proxy(src, s_in, dur), "lufs": i2, "true_peak": tp2, "gain_db": round(g, 1)}


def pick(versions, ambient, clip_limit=0.5):
    if "rec" in versions and "cam" in versions:
        w, c = versions["rec"], versions["cam"]
        cam_ok = c["clip_pct"] < 0.5 and (ambient or c["snr_db"] >= 10 or c["snr_db"] >= w["snr_db"] - 3)
        if w["clip_pct"] >= clip_limit and cam_ok:
            return "cam", "recorder clipped %s%% (hard, unrepairable); camera clean, SNR %s vs %s dB" % (w["clip_pct"], c["snr_db"], w["snr_db"])
        if w["clip_pct"] >= clip_limit:
            return "rec", "recorder clipped %s%% but camera unusable (SNR %s dB)" % (w["clip_pct"], c["snr_db"])
        return "rec", "recorder clean (%s%% clipped), SNR %s vs camera %s dB" % (w["clip_pct"], w["snr_db"], c["snr_db"])
    return next(iter(versions)), "only source"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Dialogue mapping, cleanup and pick (read-only on media)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--lines", required=True)
    ap.add_argument("--recorder", help="recorder id")
    ap.add_argument("--file", help="recorder file (default: the only file of that recorder)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    media.set_tools(cfg)
    lines = json.load(open(a.lines, encoding="utf-8"))
    media.ensure_dir(a.out)
    rows = {r["name"]: r for r in inv.load_rows(cfg)}
    wmap = {}
    rec_file = None
    if a.recorder:
        rec = next(r for r in cfg["recorders"] if r["id"] == a.recorder)
        rec_file = a.file or inv.camera_files(cfg, dict(rec, exclude=[]))[0]
        wmap = map_lines(cfg, lines, a.recorder, rec_file)
    report = []
    for ln in lines:
        versions = {"cam": clean(os.path.join(cfg["paths"]["media_root"], rows[ln["clip"]]["file"]), ln["src_in"], ln["dur"],
                                 os.path.join(a.out, "%s_cam_clean.wav" % ln["id"]))}
        w = wmap.get(ln["id"])
        if w and w.get("rec_in") is not None:
            versions["rec"] = clean(rec_file, w["rec_in"], ln["dur"], os.path.join(a.out, "%s_rec_clean.wav" % ln["id"]))
        p, why = pick(versions, ln.get("ambient", False), cfg["audio"]["recorder_clip_limit_pct"])
        report.append({"id": ln["id"], "map": w, "versions": versions, "pick": p, "why": why, "mix_db": -4.0 if ln.get("ambient") else 0.0})
        print("%s -> %s (%s)" % (ln["id"], p, why))
    json.dump(report, open(os.path.join(a.out, "dialogue.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
