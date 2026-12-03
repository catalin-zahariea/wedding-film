"""Camera motion and steadiness (read-only on media). Ported from the source wedding (status: proven).

scan:   per clip, 25 fps at 320x180: Lucas-Kanade optical flow on corner features, partial affine fit (RANSAC)
        -> per-frame dx, dy (fraction of frame width), rotation (rad), log scale, inlier ratio.
        Saved as <work>/motion/<camera>__<clip stem>.npz; clips already scanned are skipped.
metrics: jitter (translation minus its 0.6 s average, % width/frame), pan (% width/s), zoom (%/s), roll (deg/frame).
        badness = jitter/0.25 + max(0, pan-12)/10 + zoom/6 + roll/0.12  (< 1 is steady). Drones: jitter and roll only.
        Frames where tracking fails (inliers < 0.4: flashes, smoke, whip blur) count as unsteady (>= 2).
Motion.window -> 90th-percentile badness of a source window; best_window -> steadiest window of a length.

    python scripts/wfrun.py motion --config wedding.toml [--workers 4] [--clips <clip>.MP4,...]
"""
import glob
import os
import subprocess
from multiprocessing import Pool

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media

W, H = 320, 180
FPS = 25
J_OK, PAN_OK, PAN_K, ZOOM_OK, ROLL_OK = 0.25, 12.0, 10.0, 6.0, 0.12


def _scan(args):
    ffmpeg, hw, path, out = args
    import cv2
    if os.path.exists(out):
        return out, "skip"
    cmd = [ffmpeg, "-v", "error", *hw, "-i", path, "-an", "-vf", "fps=%d,scale=%d:%d" % (FPS, W, H), "-pix_fmt", "gray",
           "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    prev, prev_pts, rows, n = None, None, [], W * H
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        g = np.frombuffer(buf, np.uint8).reshape(H, W)
        if prev is not None:
            r = (0.0, 0.0, 0.0, 0.0, 0.0)
            if prev_pts is not None and len(prev_pts) >= 8:
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, prev_pts, None, winSize=(21, 21), maxLevel=3)
                ok = st.ravel() == 1
                if ok.sum() >= 8:
                    m, inl = cv2.estimateAffinePartial2D(prev_pts[ok], nxt[ok], method=cv2.RANSAC, ransacReprojThreshold=1.5)
                    if m is not None:
                        s = float(np.hypot(m[0, 0], m[1, 0]))
                        r = (m[0, 2] / W, m[1, 2] / W, float(np.arctan2(m[1, 0], m[0, 0])), float(np.log(s)), float(inl.mean()))
            rows.append(r)
        prev = g
        prev_pts = cv2.goodFeaturesToTrack(g, maxCorners=200, qualityLevel=0.01, minDistance=8)
    p.wait()
    a = np.array(rows, dtype=np.float32).reshape(-1, 5)
    np.savez_compressed(out, dx=a[:, 0], dy=a[:, 1], da=a[:, 2], ds=a[:, 3], inl=a[:, 4])
    return out, len(a)


def motion_dir(cfg):
    return wfconfig.work_path(cfg, "motion")


def scan(cfg, rows=None, clips=None, workers=4, log=print):
    rows = rows or inv.load_rows(cfg)
    od = media.ensure_dir(motion_dir(cfg))
    media.set_tools(cfg)
    hw = media.hwaccel_args()           # decode on the card; the optical flow itself stays on the CPU
    log(media.decode_note())
    jobs = []
    for r in rows:
        if clips and r["name"] not in clips:
            continue
        out = os.path.join(od, "%s__%s.npz" % (r["camera"], os.path.splitext(r["name"])[0]))
        jobs.append((cfg["tools"]["ffmpeg"], hw, os.path.join(cfg["paths"]["media_root"], r["file"]), out))
    jobs.sort(key=lambda j: -os.path.getsize(j[1]))       # longest first, for load balance
    with Pool(workers) as pool:
        for i, (name, n) in enumerate(pool.imap_unordered(_scan, jobs), 1):
            if i % 20 == 0 or i == len(jobs):
                log("%d/%d %s %s" % (i, len(jobs), os.path.basename(name), n))


def _ma(x, n):
    if len(x) < n:
        return np.full_like(x, x.mean() if len(x) else 0.0)
    k = np.ones(n) / n
    return np.convolve(np.pad(x, (n // 2, n - 1 - n // 2), mode="edge"), k, mode="valid")


def metrics(d, drone=False):
    dx, dy, da, ds, inl = (d[k].astype(np.float64) for k in ("dx", "dy", "da", "ds", "inl"))
    n = 15
    jitter = np.hypot(dx - _ma(dx, n), dy - _ma(dy, n)) * 100
    pan = np.hypot(_ma(dx, 25), _ma(dy, 25)) * 100 * FPS
    zoom = np.abs(_ma(ds, 25)) * 100 * FPS
    roll = np.abs(da - _ma(da, n)) * 180 / np.pi
    jitter = _ma(jitter, 13)
    roll = _ma(roll, 13)
    if drone:
        bad = jitter / J_OK + roll / ROLL_OK
    else:
        bad = jitter / J_OK + np.maximum(0, pan - PAN_OK) / PAN_K + zoom / ZOOM_OK + roll / ROLL_OK
        bad = np.where(_ma(inl, 5) < 0.4, np.maximum(bad, 2.0), bad)
    return {"jitter": jitter, "pan": pan, "zoom": zoom, "roll": roll, "bad": bad}


class Motion:
    def __init__(self, cfg, folder=None):
        self.dir = folder or motion_dir(cfg)
        self.drones = {c["id"] for c in cfg["cameras"] if c["kind"] == "drone"}
        self.cache = {}

    def get(self, cam, clip):
        key = (cam, clip)
        if key not in self.cache:
            stem = os.path.splitext(clip)[0]
            f = os.path.join(self.dir, "%s__%s.npz" % (cam, stem))
            if not os.path.exists(f):
                hits = glob.glob(os.path.join(self.dir, "*__%s.npz" % stem))
                f = hits[0] if hits else None
            self.cache[key] = metrics(np.load(f), drone=cam in self.drones) if f else None
        return self.cache[key]

    def length(self, cam, clip):
        m = self.get(cam, clip)
        return len(m["bad"]) / FPS if m else 0.0

    def bad_runs(self, cam, clip, t0, t1, thr=3.0, min_len=0.3):
        m = self.get(cam, clip)
        a, b = int(t0 * FPS), min(int(t1 * FPS), len(m["bad"]))
        x = m["bad"][a:b] > thr
        runs, i = [], 0
        while i < len(x):
            if x[i]:
                j = i
                while j < len(x) and x[j]:
                    j += 1
                if (j - i) / FPS >= min_len:
                    runs.append(((a + i) / FPS, (a + j) / FPS))
                i = j
            else:
                i += 1
        return runs

    def window(self, cam, clip, t0, t1):
        m = self.get(cam, clip)
        if m is None:
            return None
        a, b = max(0, int(t0 * FPS)), max(int(t0 * FPS) + 1, int(t1 * FPS))
        b = min(b, len(m["bad"]))
        if a >= b:
            return None
        bad = m["bad"][a:b]
        return {"score": float(np.percentile(bad, 90)), "mean": float(bad.mean()),
                "jitter": float(m["jitter"][a:b].mean()), "pan_max": float(m["pan"][a:b].max()),
                "zoom_max": float(m["zoom"][a:b].max())}

    def best_window(self, cam, clip, lo, hi, dur, prefer=None, step=0.2):
        """Steadiest window of length dur starting in [lo, hi - dur]; a small penalty for moving away from prefer."""
        best, t = None, lo
        while t <= hi - dur + 1e-6:
            w = self.window(cam, clip, t, t + dur)
            if w:
                s = w["score"] + (0.02 * abs(t - prefer) if prefer is not None else 0)
                if best is None or s < best[1]:
                    best = (round(t, 2), s, w)
            t += step
        return best


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Motion scan (read-only on media)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--clips", help="comma-separated clip names (default: all)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    scan(cfg, clips=set(a.clips.split(",")) if a.clips else None, workers=a.workers)
