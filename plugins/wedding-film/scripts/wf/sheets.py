"""Contact sheets and storyboards for review (read-only on media). Ported from the source wedding (proven).

day       one mid-clip frame per clip for all cameras, sorted on the reference clock (offsets from the config),
          labelled 'HH:MM:SS CAM clip'. This is how sections and who-follows-whom were checked.
range     frames from one clip every step seconds (pick moments, confirm visual sync pairs).
pairs     candidate shared moments for a camera without audio: its clip frames next to the reference camera's
          frame at the same corrected time, for the user to confirm (semi-automatic drone sync).
snapshot  one mid-shot frame per V1 item of a live snapshot timeline (storyboard), labelled with timeline time.

    python scripts/wfrun.py sheets day      --config c.toml
    python scripts/wfrun.py sheets range    --config c.toml --clip <name> --start 100 --end 130 --step 2 [--tag vows]
    python scripts/wfrun.py sheets pairs    --config c.toml --camera D [--guess-offset -100]
    python scripts/wfrun.py sheets snapshot --config c.toml --snapshot snap.json --timeline Highlight
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import config as wfconfig
from . import inventory as inv
from . import media
from . import snapshot as snapmod

W, H = 320, 180
COLS = 8


def _font():
    from PIL import ImageFont
    for f in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, 15)
        except Exception:
            pass
    return ImageFont.load_default()


def sheet(cells, out_prefix, rows_per=6):
    """cells: list of (rgb uint8 array or None, label). Writes <prefix>_NN.jpg sheets, returns paths."""
    from PIL import Image, ImageDraw
    font, outs, per = _font(), [], COLS * rows_per
    for k in range(0, len(cells), per):
        chunk = cells[k:k + per]
        rows = (len(chunk) + COLS - 1) // COLS
        img = Image.new("RGB", (COLS * W, rows * (H + 20)), "black")
        d = ImageDraw.Draw(img)
        for i, (x, label) in enumerate(chunk):
            cx, cy = (i % COLS) * W, (i // COLS) * (H + 20)
            if x is not None:
                img.paste(Image.fromarray(x), (cx, cy + 20))
            d.text((cx + 4, cy + 2), label, fill=(255, 230, 120), font=font)
        out = "%s_%02d.jpg" % (out_prefix, k // per + 1)
        img.save(out, quality=85)
        outs.append(out)
    return outs


def ref_time(cfg, row):
    cam = wfconfig.camera(cfg, row["camera"])
    off = 0.0 if cam["reference_clock"] else (cam["clock_offset_s"] or 0.0)
    return datetime.fromisoformat(row["start_local"]) + timedelta(seconds=off)


def day(cfg, out_dir=None):
    media.set_tools(cfg)
    rows = sorted(inv.load_rows(cfg), key=lambda r: ref_time(cfg, r))
    root = cfg["paths"]["media_root"]

    def cell(r):
        x = media.frame_rgb(os.path.join(root, r["file"]), float(r["duration_s"]) / 2, W, H)
        return x, "%s %s %s" % (ref_time(cfg, r).strftime("%H:%M:%S"), r["camera"], os.path.splitext(r["name"])[0])

    with ThreadPoolExecutor(8) as ex:
        cells = list(ex.map(cell, rows))
    out_dir = media.ensure_dir(out_dir or wfconfig.work_path(cfg, "frames"))
    return sheet(cells, os.path.join(out_dir, "day"))


def clip_range(cfg, clip, start, end, step, tag=None):
    media.set_tools(cfg)
    r = next(r for r in inv.load_rows(cfg) if r["name"] == clip or os.path.splitext(r["name"])[0] == os.path.splitext(clip)[0])
    path = os.path.join(cfg["paths"]["media_root"], r["file"])
    cells, t = [], start
    while t <= end:
        cells.append((media.frame_rgb(path, t, W, H), "%s @%d:%05.2f" % (os.path.splitext(r["name"])[0], t // 60, t % 60)))
        t += step
    out_dir = media.ensure_dir(wfconfig.work_path(cfg, "frames"))
    return sheet(cells, os.path.join(out_dir, tag or "range_%s_%d" % (os.path.splitext(r["name"])[0], start)))


def pairs(cfg, camera_id, guess_offset=None, step=10.0):
    """For each clip of camera_id: frames every `step` s beside the reference camera's frame at the same corrected
    time (guess_offset, else the config offset, else 0). The user picks moments that match and confirms them;
    the confirmed pairs go into <work>/sync/visual_pairs.json."""
    media.set_tools(cfg)
    rows = inv.load_rows(cfg)
    ref = wfconfig.reference_camera(cfg)
    cam = wfconfig.camera(cfg, camera_id)
    off = guess_offset if guess_offset is not None else (cam["clock_offset_s"] or 0.0)
    refs = [(datetime.fromisoformat(r["start_local"]), r) for r in rows if r["camera"] == ref["id"] and not r.get("slowmo_in_camera")]
    root = cfg["paths"]["media_root"]
    cells = []
    for r in [r for r in rows if r["camera"] == camera_id]:
        t0 = datetime.fromisoformat(r["start_local"]) + timedelta(seconds=off)
        t = 0.0
        while t < float(r["duration_s"]):
            when = t0 + timedelta(seconds=t)
            hit = next(((s, q) for s, q in refs if s <= when <= s + timedelta(seconds=float(q["duration_s"]))), None)
            if hit:
                s, q = hit
                rt = (when - s).total_seconds()
                cells.append((media.frame_rgb(os.path.join(root, r["file"]), t, W, H), "%s @%.1f" % (os.path.splitext(r["name"])[0][-12:], t)))
                cells.append((media.frame_rgb(os.path.join(root, q["file"]), rt, W, H), "%s @%.1f" % (os.path.splitext(q["name"])[0], rt)))
            t += step
    out_dir = media.ensure_dir(wfconfig.work_path(cfg, "sync"))
    return sheet(cells, os.path.join(out_dir, "pairs_%s" % camera_id))


def storyboard(cfg, snap_tl, tag):
    media.set_tools(cfg)
    rows = {r["name"]: r for r in inv.load_rows(cfg)}
    fps = cfg["resolve"]["timeline_fps"]
    cells = []
    for d in sorted([d for d in snap_tl["items"] if d["kind"] == "video" and d["track"] == 1], key=lambda d: d["start"]):
        r = rows.get(d["name"])
        if not r:
            continue
        sf = d.get("src_fps") or float(r["fps"])
        mid = (d["src_start"] + d["src_end"]) / 2 / sf
        t = d["start"] / fps
        cells.append((media.frame_rgb(os.path.join(cfg["paths"]["media_root"], r["file"]), mid, W, H),
                      "%d:%05.2f %s" % (t // 60, t % 60, os.path.splitext(d["name"])[0])))
    out_dir = media.ensure_dir(wfconfig.work_path(cfg, "frames"))
    return sheet(cells, os.path.join(out_dir, "storyboard_%s" % tag))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Contact sheets (read-only on media)")
    ap.add_argument("action", choices=["day", "range", "pairs", "snapshot"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--clip")
    ap.add_argument("--start", type=float, default=0)
    ap.add_argument("--end", type=float, default=30)
    ap.add_argument("--step", type=float, default=2)
    ap.add_argument("--camera")
    ap.add_argument("--guess-offset", type=float)
    ap.add_argument("--snapshot")
    ap.add_argument("--timeline")
    ap.add_argument("--tag", help="range: output name prefix (default range_<clip>_<start>)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "day":
        outs = day(cfg)
    elif a.action == "range":
        outs = clip_range(cfg, a.clip, a.start, a.end, a.step, a.tag)
    elif a.action == "pairs":
        outs = pairs(cfg, a.camera, a.guess_offset, a.step if a.step != 2 else 10.0)
    else:
        outs = storyboard(cfg, snapmod.timeline(snapmod.load(a.snapshot), a.timeline), a.timeline)
    print("\n".join(outs))
