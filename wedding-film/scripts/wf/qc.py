"""QC of a rendered file and song-change audits. Offline, read-only on the render. Ported from the source
wedding (status: proven on all three deliveries).

file     ffprobe format (codec, profile, size, frame rate, colour tags, audio, bitrate, moov at the front),
         duration against the expected timeline length, ebur128 loudness (integrated, LRA, true peak) against
         the deliverable's targets, blackdetect (>= 0.3 s) and freezedetect (>= 2 s), title frames to a sheet.
         Refuses to measure a file older than --newer-than (a job start time): stale files were measured once.
songs    each song change: momentary loudness every 0.1 s over +-12 s, the dip, the jump (post - pre), the
         biggest 1 s step, seconds below -40 LUFS-M, and the nearest picture cut if a list of cuts is given.

    python scripts/wfrun.py qc file  --config c.toml --file Film.mp4 --deliverable highlight --expected 834.88 [--titles 39,820] [--newer-than 2026-12-01T14:03:00]
    python scripts/wfrun.py qc songs --file render.mov --at 302.4,699.0 [--cuts cuts.json]
"""
import json
import os
import re
import subprocess
from datetime import datetime

import numpy as np

from . import config as wfconfig
from . import media


def probe_format(path):
    pr = media.ffprobe(path)
    v = next((s for s in pr.get("streams", []) if s["codec_type"] == "video"), {})
    a = next((s for s in pr.get("streams", []) if s["codec_type"] == "audio"), {})
    with open(path, "rb") as f:
        head = f.read(1 << 16)
    moov, mdat = head.find(b"moov"), head.find(b"mdat")
    return {"video": {"codec": v.get("codec_name"), "profile": v.get("profile"), "width": v.get("width"), "height": v.get("height"),
                      "fps": v.get("r_frame_rate"), "pix_fmt": v.get("pix_fmt"), "primaries": v.get("color_primaries"),
                      "transfer": v.get("color_transfer"), "mbps": round(int(v.get("bit_rate", 0) or 0) / 1e6, 2)},
            "audio": {"codec": a.get("codec_name"), "sample_rate": a.get("sample_rate"), "channels": a.get("channels"),
                      "kbps": round(int(a.get("bit_rate", 0) or 0) / 1e3)} if a else None,
            "duration_s": float(pr.get("format", {}).get("duration", 0) or 0),
            "faststart": moov != -1 and (mdat == -1 or moov < mdat)}


def analyse(path, video=True):
    ff = media._TOOLS["ffmpeg"]
    if video:
        cmd = [ff, "-hide_banner", "-nostats", *media.hwaccel_args(), "-i", path, "-filter_complex",
               "[0:v]blackdetect=d=0.3:pix_th=0.06,freezedetect=n=0.002:d=2[vo];[0:a]ebur128=peak=true[ao]",
               "-map", "[vo]", "-map", "[ao]", "-f", "null", "-"]
    else:
        cmd = [ff, "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]
    log = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    out = {"lufs": float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1]), "lra": float(re.findall(r"LRA:\s+(-?[\d.]+) LU", log)[-1]),
           "true_peak": float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)[-1])}
    if video:
        out["black"] = [(round(float(s), 2), round(float(d), 2)) for s, e, d in
                        re.findall(r"black_start:([\d.]+) black_end:([\d.]+) black_duration:([\d.]+)", log)]
        out["frozen"] = [(round(float(s), 2), round(float(d), 2)) for s, d in
                         zip(re.findall(r"freeze_start: ([\d.]+)", log), re.findall(r"freeze_duration: ([\d.]+)", log))]
    return out


def title_sheet(path, times, out):
    from PIL import Image, ImageDraw
    ims = []
    for t in times:
        x = media.frame_rgb(path, t, 640, 360)
        if x is not None:
            ims.append((t, Image.fromarray(x)))
    if not ims:
        return None
    sheet = Image.new("RGB", (640 * len(ims), 384), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    for i, (t, im) in enumerate(ims):
        sheet.paste(im, (i * 640, 24))
        d.text((i * 640 + 6, 4), "%d:%04.1f" % (t // 60, t % 60), fill=(255, 230, 120))
    sheet.save(out, quality=85)
    return out


def bitrate_limit_mbps(bitrate_setting):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*", str(bitrate_setting))
    if not match:
        return None
    amount, unit = float(match.group(1)), match.group(2).lower()
    return amount / 1000 if unit == "k" else amount if unit == "m" else amount / 1e6


def delivery_bitrate_checks(cfg, fmt):
    delivery = cfg["delivery"]
    checks = []
    video_limit_mbps = bitrate_limit_mbps(delivery["bitrate"])
    video_mbps = (fmt.get("video") or {}).get("mbps")
    if video_limit_mbps and video_mbps:
        checks.append(("video bitrate", video_mbps <= video_limit_mbps * 1.05,
                       "%.2f Mb/s (config limit %s)" % (video_mbps, delivery["bitrate"])))
    audio = fmt.get("audio") or {}
    if delivery["audio_codec"] == "aac" and audio.get("codec") == "aac" and audio.get("kbps"):
        checks.append(("audio bitrate", audio["kbps"] >= 0.85 * delivery["audio_bitrate_kbps"],
                       "%d kb/s (config %d)" % (audio["kbps"], delivery["audio_bitrate_kbps"])))
    return checks


def check_file(cfg, path, deliverable=None, expected_s=None, newer_than=None, titles=None, video=True):
    rep = {"file": path, "checks": []}

    def check(name, ok, detail):
        rep["checks"].append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    if newer_than:
        mt = datetime.fromtimestamp(os.path.getmtime(path))
        ok = mt > datetime.fromisoformat(newer_than)
        check("file is fresh", ok, "modified %s, job started %s" % (mt.isoformat(timespec="seconds"), newer_than))
        if not ok:
            rep["stopped"] = "stale file: not measured"
            return rep
    fmt = probe_format(path)
    rep["format"] = fmt
    if expected_s is not None:
        fps = cfg["resolve"]["timeline_fps"]
        check("duration", abs(fmt["duration_s"] - expected_s) <= 1.0 / fps + 1e-6, "%.3f s vs timeline %.3f s" % (fmt["duration_s"], expected_s))
    if video:
        v = fmt["video"]
        check("resolution", (v["width"], v["height"]) == (cfg["resolve"]["width"], cfg["resolve"]["height"]), "%sx%s" % (v["width"], v["height"]))
        check("frame rate", v["fps"] and abs(eval(v["fps"]) - cfg["resolve"]["timeline_fps"]) < 0.01, v["fps"])
        check("colour tags Rec.709", v["primaries"] == "bt709", "%s/%s" % (v["primaries"], v["transfer"]))
        check("moov at front (web)", fmt["faststart"], "")
        if deliverable:
            for name, ok, detail in delivery_bitrate_checks(cfg, fmt):
                check(name, ok, detail)
    an = analyse(path, video)
    rep["loudness"] = an
    if deliverable:
        d = wfconfig.deliverable(cfg, deliverable)
        check("integrated loudness", abs(an["lufs"] - d["loudness_lufs"]) <= d["loudness_tolerance_lu"],
              "%.1f LUFS (target %.1f +-%.1f)" % (an["lufs"], d["loudness_lufs"], d["loudness_tolerance_lu"]))
        check("true peak", an["true_peak"] <= d["true_peak_dbtp"] + 0.05, "%.1f dBTP (ceiling %.1f)" % (an["true_peak"], d["true_peak_dbtp"]))
    if video:
        rep["black"], rep["frozen"] = an["black"], an["frozen"]
        rep["note"] = "Black and frozen stretches are listed for review: only the planned fades and end card should appear."
        if titles:
            out = os.path.splitext(path)[0] + "_titles.jpg"
            rep["title_sheet"] = title_sheet(path, titles, out)
    return rep


def song_changes(path, times, cuts=None, W=12.0):
    ff = media._TOOLS["ffmpeg"]
    rep = []
    for t in times:
        a = max(0, t - W)
        o = subprocess.run([ff, "-v", "info", "-ss", str(a), "-t", str(2 * W), "-i", path, "-vn", "-af",
                            "ebur128=metadata=1,ametadata=print:key=lavfi.r128.M", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        M = np.array([float(m) for m in re.findall(r"lavfi\.r128\.M=(-?[\d.]+)", o.replace("-inf", "-120"))])
        if not len(M):
            continue
        tm = a + 0.1 * np.arange(1, len(M) + 1)
        near = (tm > t - 4) & (tm < t + 4)
        Mn, tn = M[near], tm[near]
        pre = float(np.median(M[(tm > t - 9) & (tm < t - 3)]))
        post = float(np.median(M[(tm > t + 3) & (tm < t + 9)]))
        step = np.abs(M[10:] - M[:-10])
        sn = step[near[10:]]
        r = {"t": t, "pre_LUFS_M": round(pre, 1), "post_LUFS_M": round(post, 1), "jump": round(post - pre, 1),
             "dip_min": round(float(Mn.min()), 1), "dip_at": round(float(tn[Mn.argmin()]), 2),
             "max_1s_step": round(float(sn.max()), 1) if len(sn) else None, "below_minus40_s": round(float(np.sum(Mn < -40)) * 0.1, 1)}
        if cuts:
            nc = min(cuts, key=lambda c: abs(c - t))
            r.update(nearest_cut=nc, cut_offset=round(nc - t, 2))
        rep.append(r)
    return rep


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="QC of renders (read-only)")
    ap.add_argument("action", choices=["file", "songs"])
    ap.add_argument("--config")
    ap.add_argument("--file", required=True)
    ap.add_argument("--deliverable")
    ap.add_argument("--expected", type=float)
    ap.add_argument("--newer-than")
    ap.add_argument("--titles")
    ap.add_argument("--audio-only", action="store_true")
    ap.add_argument("--at", help="song change times, comma-separated seconds")
    ap.add_argument("--cuts", help="JSON list of cut times in seconds")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config) if a.config else None
    if cfg:
        media.set_tools(cfg)
    if a.action == "file":
        rep = check_file(cfg, a.file, a.deliverable, a.expected, a.newer_than,
                         [float(x) for x in a.titles.split(",")] if a.titles else None, not a.audio_only)
        print(json.dumps(rep, indent=1))
        return 1 if any(c["status"] == "FAIL" for c in rep["checks"]) else 0
    cuts = json.load(open(a.cuts, encoding="utf-8")) if a.cuts else None
    for r in song_changes(a.file, [float(x) for x in a.at.split(",")], cuts):
        print(json.dumps(r))
