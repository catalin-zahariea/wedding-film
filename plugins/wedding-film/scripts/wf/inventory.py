"""Media inventory (read-only on the cards): every clip probed with ffprobe, plus Sony XML sidecars
and DJI SRT logs for start times. Writes <work>/inventory/inventory.csv and summary.json.

Ported from the inventory used on the source wedding (status: proven). Config-driven:
cameras, folders and include/exclude globs come from the wedding config.

    python scripts/wfrun.py inventory --config wedding.toml
"""
import csv
import glob
import json
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from fractions import Fraction

from . import config as wfconfig
from . import media

COLS = ["camera", "name", "start_local", "end_local", "duration_s", "gap_from_prev_s", "fps", "capture_fps",
        "slowmo_in_camera", "width", "height", "rotation", "codec", "profile", "pix_fmt", "color_transfer",
        "color_primaries", "bitrate_mbps", "audio", "timecode", "model", "start_source", "size_mb", "flags", "file"]


def sony_xml(mp4):
    """Sony sidecar is <name>M01.XML next to the clip."""
    xml = os.path.splitext(mp4)[0] + "M01.XML"
    if not os.path.exists(xml):
        return {}
    root = ET.parse(xml).getroot()
    ns = {"n": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {"n": ""}
    out = {}
    cd = root.find("n:CreationDate", ns)
    if cd is not None:
        out["created"] = cd.get("value")
    vf = root.find("n:VideoFormat/n:VideoFrame", ns)
    if vf is not None:
        out["capture_fps"] = vf.get("captureFps")
        out["format_fps"] = vf.get("formatFps")
    dev = root.find("n:Device", ns)
    if dev is not None:
        out["model"] = dev.get("modelName")
    return out


def dji_srt_start(mp4):
    srt = os.path.splitext(mp4)[0] + ".SRT"
    if not os.path.exists(srt):
        return None
    with open(srt, encoding="utf-8", errors="ignore") as f:
        head = f.read(2000)
    m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", head)
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") if m else None  # DJI SRT is local time


def parse_iso(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _fps_value(s):
    m = re.match(r"([\d.]+)", s or "")
    return float(m.group(1)) if m else None


def probe(cam, path, media_root):
    p = media.ffprobe(path)
    fmt = p.get("format", {})
    v = next((s for s in p.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in p.get("streams", []) if s.get("codec_type") == "audio"), {})
    tags = dict(fmt.get("tags", {}), **v.get("tags", {}))
    tmcd = next((s.get("tags", {}).get("timecode") for s in p.get("streams", []) if s.get("tags", {}).get("timecode")), None)
    afr = v.get("avg_frame_rate", "0/0")
    fps = float(Fraction(afr)) if afr not in ("0/0", "") else 0.0
    rot = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(sd["rotation"])
    row = {
        "camera": cam["id"], "file": os.path.relpath(path, media_root), "name": os.path.basename(path),
        "size_mb": round(int(fmt.get("size", 0)) / 1e6, 1), "duration_s": round(float(fmt.get("duration", 0)), 3),
        "fps": round(fps, 3), "width": v.get("width"), "height": v.get("height"), "rotation": rot,
        "codec": v.get("codec_name"), "profile": v.get("profile"), "pix_fmt": v.get("pix_fmt"),
        "color_transfer": v.get("color_transfer"), "color_primaries": v.get("color_primaries"),
        "bitrate_mbps": round(int(fmt.get("bit_rate", 0) or 0) / 1e6, 1),
        "audio": "%s %sHz %sch" % (a.get("codec_name"), a.get("sample_rate"), a.get("channels")) if a else "none",
        "timecode": tmcd or "", "model": tags.get("com.apple.quicktime.model") or tags.get("encoder") or "",
        "capture_fps": "", "slowmo_in_camera": "", "start_local": "", "start_source": "",
    }
    start = None
    if cam["sidecar"] == "sony_xml":
        sx = sony_xml(path)
        if sx:
            row["model"] = sx.get("model", row["model"])
            row["capture_fps"] = sx.get("capture_fps", "") or ""
            dt = parse_iso(sx.get("created", ""))
            if dt:
                start, row["start_source"] = dt.replace(tzinfo=None), "sony_xml(local)"
    elif cam["sidecar"] == "dji_srt":
        dt = dji_srt_start(path)
        if dt:
            start, row["start_source"] = dt, "dji_srt(local)"
    if start is None and tags.get("creation_time"):
        dt = parse_iso(tags["creation_time"])
        if dt:
            # nominally UTC; many cameras write local time here. Kept raw and flagged.
            start, row["start_source"] = dt.replace(tzinfo=None), "mp4_creation_time(raw)"
    if start is None:
        st = os.stat(path)
        start = datetime.fromtimestamp(st.st_mtime) - timedelta(seconds=row["duration_s"])
        row["start_source"] = "file_mtime(unreliable)"
    cap = _fps_value(row["capture_fps"])
    if cap and fps and cap > fps * 1.5:
        row["slowmo_in_camera"] = round(cap / fps, 2)   # e.g. Sony S&Q: 50p captured, 25p file = 2x slow
    row["start_local"] = start.isoformat(timespec="seconds")
    row["end_local"] = (start + timedelta(seconds=row["duration_s"])).isoformat(timespec="seconds")
    return row


def camera_files(cfg, cam):
    base = os.path.join(cfg["paths"]["media_root"], cam["folder"])
    files = set()
    for pat in cam["include"]:
        files |= set(glob.glob(os.path.join(base, pat), recursive=True))
    for pat in cam.get("exclude", []):
        files -= set(glob.glob(os.path.join(base, pat), recursive=True))
    return sorted(f for f in files if os.path.isfile(f))


def _count(rows, key):
    c = {}
    for r in rows:
        k = str(r[key])
        c[k] = c.get(k, 0) + 1
    return c


def run(cfg, workers=8, out_dir=None):
    media.set_tools(cfg)
    root = cfg["paths"]["media_root"]
    jobs = [(cam, f) for cam in cfg["cameras"] for f in camera_files(cfg, cam)]
    with ThreadPoolExecutor(workers) as ex:
        rows = list(ex.map(lambda j: probe(j[0], j[1], root), jobs))
    rows.sort(key=lambda r: (r["camera"], r["start_local"], r["name"]))
    date = cfg["wedding"]["date"]
    next_day = (datetime.fromisoformat(date) + timedelta(days=1)).date().isoformat()
    min_clip = cfg["edit"]["min_clip_s"]
    summary = {}
    for cam in cfg["cameras"]:
        rs = [r for r in rows if r["camera"] == cam["id"]]
        prev_end = None
        for r in rs:
            flags = []
            if not (r["start_local"].startswith(date) or r["start_local"].startswith(next_day)):
                flags.append("date_not_wedding_day")
            if r["duration_s"] < min_clip:
                flags.append("very_short")
            if r["rotation"] or (r["width"] and r["height"] and r["height"] > r["width"]):
                flags.append("vertical/rotated")
            if r["start_source"].startswith("file_mtime"):
                flags.append("no_reliable_start_time")
            if r["slowmo_in_camera"]:
                flags.append("in_camera_slowmo(no real-time audio)")
            gap = ""
            if prev_end:
                g = (datetime.fromisoformat(r["start_local"]) - prev_end).total_seconds()
                gap = round(g)
                if g < -1 and not r["slowmo_in_camera"]:
                    flags.append("overlaps_previous(clock?)")
            r["gap_from_prev_s"] = gap
            prev_end = datetime.fromisoformat(r["end_local"])
            r["flags"] = ";".join(flags)
        big_gaps = sorted([(r["gap_from_prev_s"], r["name"], r["start_local"]) for r in rs
                           if isinstance(r["gap_from_prev_s"], int) and r["gap_from_prev_s"] > 1200], reverse=True)
        summary[cam["id"]] = {
            "follows": cam["follows"], "clips": len(rs),
            "total_minutes": round(sum(r["duration_s"] for r in rs) / 60, 1),
            "first": rs[0]["start_local"] if rs else None, "last_end": rs[-1]["end_local"] if rs else None,
            "fps": _count(rs, "fps"), "capture_fps": _count(rs, "capture_fps"),
            "resolution": _count([dict(r, res="%sx%s" % (r["width"], r["height"])) for r in rs], "res"),
            "codec": _count(rs, "codec"), "profile": _count(rs, "profile"), "pix_fmt": _count(rs, "pix_fmt"),
            "color_transfer": _count(rs, "color_transfer"), "audio": _count(rs, "audio"), "model": _count(rs, "model"),
            "start_source": _count(rs, "start_source"),
            "flags": {f: sum(1 for r in rs if f in r["flags"].split(";")) for f in
                      {f for r in rs for f in r["flags"].split(";") if f}},
            "gaps_over_20min": big_gaps,
        }
    out_dir = out_dir or wfconfig.work_path(cfg, "inventory")
    media.ensure_dir(out_dir)
    with open(os.path.join(out_dir, "inventory.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, ensure_ascii=False)
    return rows, summary


def load_rows(cfg, path=None):
    path = path or wfconfig.work_path(cfg, "inventory", "inventory.csv")
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Media inventory (read-only on media)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    rows, summary = run(cfg, a.workers)
    for cid, s in summary.items():
        print("%s (%s): %d clips, %.1f min, fps %s, flags %s" % (cid, s["follows"], s["clips"], s["total_minutes"], s["fps"], s["flags"]))
