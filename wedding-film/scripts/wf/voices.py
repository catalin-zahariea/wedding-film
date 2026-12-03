"""Transcription and voice-line search in camera / recorder audio. Offline, read-only on media.
Ported from the source wedding (status: proven).

transcribe  faster-whisper large-v3 (GPU float16 per tools.gpu, else CPU int8; the device is printed), VAD on, word timestamps,
            no conditioning on previous text (fewer hallucinated repeats). Writes segments JSON, .srt and a
            readable .txt with (?) on low-confidence lines. Timestamps are +-0.3 s and words can be wrong:
            listen before using any line.
bursts      cheers / laughter / shouts: 50 ms RMS against a 6 s rolling median; events >= thr dB above it for
            >= 0.3 s (merged within 0.4 s); scored by excess, length and broadband flatness; top events are
            transcribed as a label and written as listenable snippets.
roars       sustained crowd noise: 0.25 s frames >= 4 dB over the clip's 30th percentile and broadband
            (flatness >= 0.35 at 1-8 kHz) for >= 0.75 s. Under DJ music these are usually buried; the clean
            material is voices.

    python scripts/wfrun.py voices transcribe --config c.toml --file <audio or clip> --out <dir>
    python scripts/wfrun.py voices search --config c.toml --from 20:30 [--to 23:59] [--cameras A,B] [--clips regex]
"""
import csv
import glob
import json
import os
import re
import site
import sys

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media

SR = 16000
_MODEL = {}


def model():
    """faster-whisper large-v3 on the NVIDIA card (float16) unless tools.gpu = "off"; makes pip-installed CUDA DLLs
    visible on Windows. With tools.gpu = "auto" it falls back to the CPU (int8, many times slower) and says so."""
    if "m" in _MODEL:
        return _MODEL["m"]
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
    from faster_whisper import WhisperModel
    mode, why = media.gpu_mode(), "tools.gpu = off"
    if mode != "off":
        try:
            _MODEL["m"] = WhisperModel("large-v3", device="cuda", compute_type="float16")
            print("whisper large-v3 on the NVIDIA GPU (float16)", file=sys.stderr)
            return _MODEL["m"]
        except Exception as e:
            if mode == "cuda":
                raise RuntimeError('tools.gpu = "cuda" but Whisper cannot use the GPU: %s' % e) from e
            why = "GPU unavailable: %s" % (str(e).splitlines() or [type(e).__name__])[0]
    print("whisper large-v3 on the CPU (int8, much slower; %s)" % why, file=sys.stderr)
    _MODEL["m"] = WhisperModel("large-v3", device="cpu", compute_type="int8")
    return _MODEL["m"]


def ts(sec, sep="."):
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d%s%03d" % (h, m, int(s), sep, int(round((s % 1) * 1000)) % 1000)


def transcribe(path, language, out_dir=None, stem=None):
    audio = media.decode_audio(path, SR, dtype="f32")
    segs, info = model().transcribe(audio, language=language, beam_size=5, word_timestamps=True, vad_filter=True,
                                    vad_parameters={"min_silence_duration_ms": 700}, condition_on_previous_text=False)
    out = [{"id": s.id, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip(),
            "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3),
            "words": [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word, "p": round(w.probability, 3)}
                      for w in (s.words or [])]} for s in segs]
    if out_dir:
        media.ensure_dir(out_dir)
        stem = stem or os.path.splitext(os.path.basename(path))[0]
        with open(os.path.join(out_dir, stem + "_segments.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        with open(os.path.join(out_dir, stem + ".srt"), "w", encoding="utf-8") as f:
            for i, s in enumerate(out, 1):
                f.write("%d\n%s --> %s\n%s\n\n" % (i, ts(s["start"], ","), ts(s["end"], ","), s["text"]))
        with open(os.path.join(out_dir, stem + "_transcript.txt"), "w", encoding="utf-8") as f:
            for s in out:
                f.write("[%s - %s] %s%s\n" % (ts(s["start"]), ts(s["end"]), s["text"], "  (?)" if s["avg_logprob"] < -0.8 else ""))
    return out


def bursts(y, thr_db=9.0):
    from scipy.ndimage import median_filter
    HOP = 800                                                 # 50 ms at 16 kHz
    n = len(y) // HOP
    if n < 20:
        return []
    fr = y[:n * HOP].reshape(n, HOP)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
    base = median_filter(db, size=min(121, n | 1), mode="nearest")
    hot = db - base >= thr_db
    segs, i = [], 0
    while i < n:
        if hot[i]:
            j = i
            while j < n and hot[j]:
                j += 1
            segs.append([i, j])
            i = j
        else:
            i += 1
    merged = []
    for s in segs:
        if merged and s[0] - merged[-1][1] <= 8:
            merged[-1][1] = s[1]
        else:
            merged.append(s)
    out = []
    f = np.fft.rfftfreq(512, 1 / SR)
    band = (f > 300) & (f < 6000)
    for a, b in merged:
        if b - a < 6 or b - a > 80:
            continue
        seg = y[a * HOP:b * HOP]
        S = np.abs(np.fft.rfft(seg[:len(seg) // 512 * 512].reshape(-1, 512) * np.hanning(512), axis=1)) + 1e-9
        flat = float(np.median(np.exp(np.log(S[:, band]).mean(1)) / S[:, band].mean(1)))
        exc = float((db[a:b] - base[a:b]).mean())
        L = (b - a) * HOP / SR
        out.append({"t0": round(a * HOP / SR, 2), "t1": round(b * HOP / SR, 2), "len": round(L, 2), "excess_db": round(exc, 1),
                    "peak_dbfs": round(float(db[a:b].max()), 1), "flatness": round(flat, 3),
                    "score": round(exc * np.sqrt(L) * (0.5 + flat), 2)})
    return out


def roars(y):
    HOP = 4000                                                # 0.25 s
    n = len(y) // HOP
    if n < 4:
        return []
    fr = y[:n * HOP].reshape(n, HOP)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
    S = np.abs(np.fft.rfft(fr * np.hanning(HOP), axis=1)) + 1e-9
    f = np.fft.rfftfreq(HOP, 1 / SR)
    b = (f > 1000) & (f < 8000)
    flat = np.exp(np.log(S[:, b]).mean(1)) / S[:, b].mean(1)
    p30 = np.percentile(db, 30)
    hot = (db - p30 >= 4) & (flat >= 0.35)
    out, i = [], 0
    while i < n:
        if hot[i]:
            j = i
            while j < n and (hot[j] or (j + 1 < n and hot[j + 1])):
                j += 1
            if j - i >= 3:
                out.append({"t0": i * 0.25, "t1": j * 0.25, "len": (j - i) * 0.25, "level_dbfs": round(float(db[i:j].mean()), 1),
                            "above_p30": round(float(db[i:j].mean() - p30), 1), "flatness": round(float(flat[i:j].mean()), 2),
                            "score": round(float((db[i:j].mean() - p30) * flat[i:j].mean() * np.sqrt((j - i) * 0.25)), 2)})
            i = j
        else:
            i += 1
    return out


def search(cfg, t_from, t_to="23:59:59", cameras=None, clip_rx=".", thr_db=9.0, n_transcribe=80, per_clip=3, out_dir=None, log=print):
    """Shortlist of voice-line candidates in camera audio between two reference-clock times."""
    from scipy.io import wavfile
    media.set_tools(cfg)
    rx = re.compile(clip_rx)
    date = cfg["wedding"]["date"]
    rows = []
    for r in inv.load_rows(cfg):
        cam = wfconfig.camera(cfg, r["camera"])
        if not cam["has_audio"] or r["audio"] == "none" or r.get("slowmo_in_camera") or (cameras and r["camera"] not in cameras):
            continue
        if not rx.search(r["name"]):
            continue
        clock = r["start_local"][11:]
        after_midnight = not r["start_local"].startswith(date)
        if (clock >= t_from or after_midnight) and (after_midnight or clock <= t_to):
            rows.append(r)
    out_dir = media.ensure_dir(out_dir or wfconfig.work_path(cfg, "voices"))
    snip_dir = media.ensure_dir(os.path.join(out_dir, "snippets"))
    ev, ro = [], []
    for r in rows:
        fn = os.path.join(cfg["paths"]["media_root"], r["file"])
        y = media.decode_audio(fn, SR, dtype="f32")
        for e in bursts(y, thr_db):
            ev.append(dict(e, camera=r["camera"], clip=r["name"], clock=r["start_local"][11:], file=fn))
        for e in roars(y):
            ro.append(dict(e, camera=r["camera"], clip=r["name"], clock=r["start_local"][11:]))
        log("%s: done" % r["name"])
    ev.sort(key=lambda e: -e["score"])
    seen = {}
    ev = [e for e in ev if seen.setdefault(e["clip"], []).append(1) or len(seen[e["clip"]]) <= per_clip]
    lang = cfg["wedding"]["ceremony_language"]
    for k, e in enumerate(ev[:n_transcribe]):
        a = max(0.0, e["t0"] - 0.6)
        L = e["t1"] + 0.8 - a
        y = media.decode_audio(e["file"], 48000, start=a, dur=L, dtype="f32")
        fade = np.minimum(1, np.minimum(np.arange(len(y)), np.arange(len(y))[::-1]) / 2400)
        snip = "%02d_%s_%06.2f.wav" % (k + 1, os.path.splitext(e["clip"])[0], e["t0"])
        wavfile.write(os.path.join(snip_dir, snip), 48000, (y * fade * 32767).clip(-32768, 32767).astype(np.int16))
        segs, _ = model().transcribe(media.decode_audio(e["file"], SR, start=a, dur=L, dtype="f32"), language=lang, beam_size=5,
                                     vad_filter=False, condition_on_previous_text=False)
        segs = list(segs)
        e.update(text=" ".join(s.text.strip() for s in segs), no_speech=round(min([s.no_speech_prob for s in segs] or [1.0]), 2),
                 snippet=snip, rank=k + 1)
    keys = ["rank", "camera", "clip", "clock", "t0", "t1", "len", "excess_db", "peak_dbfs", "flatness", "score", "no_speech", "text", "snippet"]
    with open(os.path.join(out_dir, "bursts.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(ev[:n_transcribe])
    ro.sort(key=lambda x: -x["score"])
    if ro:
        with open(os.path.join(out_dir, "roars.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, list(ro[0].keys()))
            w.writeheader()
            w.writerows(ro)
    return ev[:n_transcribe], ro


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Transcription and voice-line search (read-only on media)")
    ap.add_argument("action", choices=["transcribe", "search"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--file", help="transcribe: audio or clip path")
    ap.add_argument("--out")
    ap.add_argument("--from", dest="t_from", default="00:00")
    ap.add_argument("--to", dest="t_to", default="23:59:59")
    ap.add_argument("--cameras")
    ap.add_argument("--clips", default=".")
    ap.add_argument("--thr", type=float, default=9.0)
    ap.add_argument("--n", type=int, default=80)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    media.set_tools(cfg)
    if a.action == "transcribe":
        out = transcribe(a.file, cfg["wedding"]["ceremony_language"], a.out or wfconfig.work_path(cfg, "transcript"))
        print("%d segments" % len(out))
    else:
        ev, ro = search(cfg, a.t_from, a.t_to, a.cameras.split(",") if a.cameras else None, a.clips, a.thr, a.n, out_dir=a.out)
        for e in ev[:20]:
            print("%2d %-14s %7.2f-%7.2f exc %4.1f flat %.2f | %s" % (e["rank"], e["clip"], e["t0"], e["t1"], e["excess_db"], e["flatness"], e.get("text", "")[:60]))
        print("%d bursts, %d roar windows" % (len(ev), len(ro)))
