"""Grade: measure, black-clamp test, camera match (CDL per shot) and look (33^3 LUT), offline previews.
Offline; Resolve applies the result with wf.resolve_grade (node 1: CDL, then LUT).

Ported from the source wedding's last grade fit ("soft" version, status: proven method, applied and checked on
Resolve renders). The look the editor asked for last (bright, low contrast, from scratch) was never applied:
treat targets as intended and prove them on Resolve check frames. See references/grade-method.md.

  measure    frames from every video item on V1/V2 of a live snapshot: 3 per item (every 20 s for long items),
             320x180, 16-bit, BT.709 matrix, video -> full range (the code values Resolve grades in).
  reference  statistics of reference frames (stills, a video, or PNGs saved from a browser canvas): per-frame
             luma quantiles (median over frames), per-band R/G, B/G and saturation, skin, greens.
  clamp      the hard gate: share of pixels with x*slope+offset <= 0 in any channel, per shot.
  fit        CDL per shot: cohort = camera x time group; base per time group = that group's own median p2/p50/p98
             (late-day groups no darker than day); each shot keeps KEEP of its own deviation; limits on mids,
             black point, white point; face pass (drones excluded); per-camera saturation factor; saturation cap.
             Then the look: tone curve (PCHIP) fitted to the reference's per-frame quantiles with a contrast
             squeeze toward its per-frame IQR, colour balance and saturation per luma band, greens, skin.
             Night: same curve shape at the night target, neutral to slightly cool; coloured-light shots get a
             tone-only LUT. Every fit is clamp-tested; a shot that would clip blacks is refitted with a higher floor.
  preview    contact sheet: ungraded | graded, same frames for every option.

    python scripts/wfrun.py grade measure   --config c.toml --snapshot snap.json
    python scripts/wfrun.py grade reference --config c.toml --frames <dir of PNG/JPG or a video> [--night]
    python scripts/wfrun.py grade fit       --config c.toml --reference ref_day.json [--reference-night ref_night.json] --name bright_soft_v1
    python scripts/wfrun.py grade clamp     --config c.toml --cdl <cdl.json>
    python scripts/wfrun.py grade preview   --config c.toml --cdl <cdl.json> --out sheet.jpg [--n 24]
"""
import glob
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media

LW = np.array([0.2126, 0.7152, 0.0722])
QP = [0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99]
BAND_C = (np.arange(8) + 0.5) / 8
N_CUBE = 33
W, H = 320, 180
FLOOR, CEIL = 0.015, 0.945
DAMP = 0.85
FACE_SHIFT_MAX = 0.12
FACE_ANCHOR_GAIN = 0.5
FACE_ANCHOR_MIN_SHOTS = 3
FACE_SHIFT_BY_QUANTILE = np.array([0, .1, .3, .7, 1, .7, .3, .1, 0])


# ---------------------------------------------------------------- colour helpers
def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def rgb2hsv(x):
    mx, mn = x.max(-1), x.min(-1)
    d = mx - mn
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    dd = np.where(d > 1e-9, d, 1)
    h = np.where(mx == r, ((g - b) / dd) % 6, np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) * 60
    h = np.where(d > 1e-9, h, 0)
    return np.where(h > 180, h - 360, h), np.where(mx > 1e-9, d / np.maximum(mx, 1e-9), 0), mx


def hsv2rgb(h, s, v):
    h = (h % 360) / 60
    i = np.floor(h).astype(int) % 6
    f = h - np.floor(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    sel = [np.stack(c, -1) for c in ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))]
    out = np.zeros(h.shape + (3,))
    for k in range(6):
        out = np.where((i == k)[..., None], sel[k], out)
    return out


def cdl(x, c):
    """Resolve's CDL on node 1: (x*slope + offset) clamped, ^power, then saturation around Rec.709 luma."""
    y = np.clip(x * np.array(c["slope"]) + c["offset"], 0, 1) ** c["power"]
    l = (y @ LW)[..., None]
    return np.clip(l + c["sat"] * (y - l), 0, 1)


def clamp_share(x, c):
    """Share of pixels that the CDL pushes to zero in any channel (before power): the black-clamp test."""
    z = x * np.array(c["slope"]) + c["offset"]
    return float(np.mean((z <= 0).any(-1)))


def skin_luma(y):
    h, s_, v = rgb2hsv(y)
    l = y @ LW
    m = (h > 5) & (h < 45) & (s_ > .15) & (s_ < .65) & (l > .2) & (l < .85)
    return float(l[m].mean()) if m.mean() > 0.02 else None


def skin_hue_sat(y):
    h, s_, v = rgb2hsv(y)
    l = y @ LW
    m = (h > 5) & (h < 45) & (s_ > .15) & (s_ < .65) & (l > .3) & (l < .75)
    return (float(np.median(h[m])), float(np.median(s_[m]))) if m.mean() > 0.02 else None


def colourfulness(y):
    l = y @ LW
    mx, mn = y.max(-1), y.min(-1)
    s = (mx - mn) / np.maximum(mx, 1e-6)
    m = (l > .15) & (l < .85)
    return float(np.mean(s[m])) if m.sum() > 100 else float(np.mean(s))


def greens(y):
    h, s, v = rgb2hsv(y)
    h = np.where(h < 0, h + 360, h)
    l = y @ LW
    m = (h >= 60) & (h <= 170) & (s > .15) & (l > .15) & (l < .85)
    return (float(h[m].mean()), float(s[m].mean())) if m.mean() > 0.03 else None


def coloured_light(y):
    """strong coloured party light: mid-tone chroma high and not warm-white"""
    h, s, v = rgb2hsv(y)
    l = y @ LW
    m = (l > 0.15) & (l < 0.85)
    if m.sum() < 100:
        return False
    return float(np.mean((s[m] > 0.35) & ((h > 75) | (h < -20))[m])) > 0.25


def skin_fix(rgb, strength=0.6, target=22.0):
    """Rotate pink/red skin toward target hue; leaves neutrals, saturated reds (hair, lips) and dark tones alone."""
    h, s, v = rgb2hsv(rgb)
    wh = smooth(-35, -15, h) * (1 - smooth(14, 30, h))
    ws = smooth(0.03, 0.07, s) * (1 - smooth(0.45, 0.65, s))
    wv = smooth(0.20, 0.38, v)
    shift = np.maximum(target - h, 0) * strength * wh * ws * wv
    return np.clip(hsv2rgb(h + shift, s, v), 0, 1)


def band_stats(y):
    l = y @ LW
    mx, mn = y.max(-1), y.min(-1)
    s = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-9), 0)
    b = np.minimum(7, (l * 8).astype(int))
    out = []
    for i in range(8):
        m = b == i
        out.append([float(v) for v in np.r_[y[m].mean(0), s[m].mean(), m.mean()]] if m.mean() > 0.01 else None)
    return out


def pooled_bands(list_of_bands):
    rg, bg, sat = np.full(8, np.nan), np.full(8, np.nan), np.full(8, np.nan)
    for i in range(8):
        v = [b[i] for b in list_of_bands if b[i] is not None]
        if len(v) >= 3:
            rg[i] = np.median([x[0] / x[1] for x in v])
            bg[i] = np.median([x[2] / x[1] for x in v])
            sat[i] = np.median([x[3] for x in v])
    return rg, bg, sat


def fill(a, default):
    a = np.array(a, float)
    ok = ~np.isnan(a)
    return np.interp(np.arange(len(a)), np.flatnonzero(ok), a[ok]) if ok.any() else np.full(len(a), default)


def pf_quant(frames_, q=QP):
    """Per-frame luma quantiles, median over frames (never pooled)."""
    return np.median([np.quantile(f.reshape(-1, 3) @ LW, q) for f in frames_], 0)


def pf_iqr(frames_):
    return float(np.median([np.subtract(*np.quantile(f.reshape(-1, 3) @ LW, [.75, .25])) for f in frames_]))


# ---------------------------------------------------------------- look
class Look:
    def __init__(self, curve_x, curve_y, gR, gB, satk, green_dh=0.0, green_k=1.0, skin=True, skin_h=21.0,
                 skin_sat=(.35, .33, .23, .14, .08)):
        from scipy.interpolate import PchipInterpolator
        self.curve = PchipInterpolator(curve_x, curve_y)
        self.gR, self.gB, self.satk = np.array(gR), np.array(gB), np.array(satk)
        self.green_dh, self.green_k, self.skin = float(green_dh), float(green_k), skin
        self.skin_h, self.skin_sat = skin_h, list(skin_sat)

    def tone_colour(self, x):
        x = np.clip(x, 0, 1)
        l = x @ LW
        lt = self.curve(l)
        a = x * (lt / np.maximum(l, 1e-5))[..., None]
        y = 0.7 * a + 0.3 * self.curve(x)                   # 70 % ratio-preserving + 30 % per channel
        y = np.clip(y * (lt / np.maximum(y @ LW, 1e-5))[..., None], 0, 1)
        l = y @ LW
        g = np.stack([np.interp(l, BAND_C, self.gR), np.ones_like(l), np.interp(l, BAND_C, self.gB)], -1)
        y = y * g
        y = y * (l / np.maximum(y @ LW, 1e-5))[..., None]
        y = l[..., None] + np.interp(l, BAND_C, self.satk)[..., None] * (y - l[..., None])
        return np.clip(y, 0, 1), l

    def __call__(self, x):
        y, l = self.tone_colour(x)
        h, s, v = rgb2hsv(y)
        w = smooth(50, 65, h) * (1 - smooth(165, 185, h)) * smooth(0.05, 0.15, s)
        h = h + w * self.green_dh
        s = s * (1 + w * (self.green_k - 1))
        if self.skin:
            w = smooth(0, 8, h) * (1 - smooth(40, 52, h)) * smooth(0.08, 0.16, s) * smooth(0.12, 0.25, l)
            st = np.interp(l, [0, .5, .75, .9, 1], self.skin_sat)
            h = h + 0.5 * w * (self.skin_h - h)
            s = s - 0.7 * w * np.maximum(s - st, 0)
        out = hsv2rgb(h, np.clip(s, 0, 1), v)
        out = out * (l / np.maximum(out @ LW, 1e-5))[..., None]
        return np.clip(out, 0, 1)


def write_cube(path, fn, title, n=N_CUBE):
    g = np.linspace(0, 1, n)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")
    out = fn(np.stack([r, gg, b], -1).reshape(-1, 3))
    media.ensure_dir(os.path.dirname(path))
    with open(path, "w", newline="\n") as f:
        f.write('TITLE "%s"\n# Rec.709 / gamma 2.4 in and out. Applied after the per-shot CDL on node 1.\n'
                'LUT_3D_SIZE %d\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n' % (title, n))
        for v in out:
            f.write("%.6f %.6f %.6f\n" % (v[0], v[1], v[2]))


def read_cube(path):
    rows, n = [], None
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for line in lines:
        s = line.strip()
        if s.startswith("LUT_3D_SIZE"):
            n = int(s.split()[1])
        elif s and (s[0].isdigit() or s[0] in "-."):
            rows.append([float(v) for v in s.split()])
    return np.array(rows).reshape(n, n, n, 3)          # [b, g, r]


def apply_cube(x, cube):
    """Trilinear lookup, as Resolve applies a 3D LUT."""
    n = cube.shape[0]
    p = np.clip(x, 0, 1) * (n - 1)
    i0 = np.floor(p).astype(int).clip(0, n - 2)
    f = p - i0
    out = 0
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = (f[..., 0] if dr else 1 - f[..., 0]) * (f[..., 1] if dg else 1 - f[..., 1]) * (f[..., 2] if db else 1 - f[..., 2])
                out = out + w[..., None] * cube[i0[..., 2] + db, i0[..., 1] + dg, i0[..., 0] + dr]
    return out


# ---------------------------------------------------------------- measure
def key_of(clip, src_in, used):
    return ("%s_%.2f_%.2f" % (os.path.splitext(clip)[0], src_in, used)).replace(".", "p")


def grade_dir(cfg):
    return wfconfig.work_path(cfg, "grade")


def measure(cfg, snapshot, log=print):
    """Sample frames from every V1/V2 video item of every timeline in the snapshot. Writes grade/shots.json."""
    media.set_tools(cfg)
    gd = media.ensure_dir(os.path.join(grade_dir(cfg), "frames"))
    rows = {r["name"]: r for r in inv.load_rows(cfg)}
    day0 = datetime.fromisoformat(cfg["wedding"]["date"])
    items = {}
    for tl_name, tl in snapshot.items():
        for d in tl["items"]:
            if d["kind"] != "video" or d["track"] not in (1, 2) or d["name"] not in rows:
                continue
            r = rows[d["name"]]
            cam = wfconfig.camera(cfg, r["camera"])
            fps = d.get("src_fps") or float(r["fps"])
            src_in = d["src_start"] / fps
            used = (d["src_end"] - d["src_start"]) / fps
            k = key_of(d["name"], src_in, used)
            off = 0.0 if cam["reference_clock"] else (cam["clock_offset_s"] or 0.0)
            clock = (datetime.fromisoformat(r["start_local"]) - day0).total_seconds() + off + src_in
            hhmm = "%02d:%02d" % ((clock // 3600) % 24, (clock % 3600) // 60)
            it = items.setdefault(k, {"key": k, "clip": d["name"], "file": os.path.join(cfg["paths"]["media_root"], r["file"]),
                                      "camera": r["camera"], "src_in": round(src_in, 3), "src_len": round(used, 3),
                                      "clock_s": round(clock, 2), "group": wfconfig.time_group(cfg, hhmm), "uses": []})
            it["uses"].append({"timeline": tl_name, "track": d["track"], "rec": d["start"]})
    jobs = []
    for it in items.values():
        n = 3 if it["src_len"] < 60 else max(3, int(it["src_len"] // 20))
        it["sample_t"] = [round(it["src_in"] + it["src_len"] * (i + 1) / (n + 1), 3) for i in range(n)]
        jobs += [(it, i, t) for i, t in enumerate(it["sample_t"])]

    def grab(job):
        it, i, t = job
        out = os.path.join(gd, "%s_%d.npy" % (it["key"], i))
        if os.path.exists(out):
            return True
        x = media.frame_rgb16(it["file"], t, W, H)
        if x is None:
            return False
        np.save(out, (x * 65535).round().astype("<u2"))
        return True

    with ThreadPoolExecutor(8) as ex:
        ok = list(ex.map(grab, jobs))
    shots = sorted(items.values(), key=lambda s: s["clock_s"])
    json.dump(shots, open(os.path.join(grade_dir(cfg), "shots.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    log("%d shots, %d frames, %d ok" % (len(shots), len(jobs), sum(ok)))
    return shots


def load_shots(cfg):
    return json.load(open(os.path.join(grade_dir(cfg), "shots.json"), encoding="utf-8"))


def shot_frames(cfg, s, step=1, flat=False):
    gd = os.path.join(grade_dir(cfg), "frames")
    fr = [np.load(os.path.join(gd, "%s_%d.npy" % (s["key"], i))).astype(np.float64) / 65535
          for i in range(len(s["sample_t"])) if os.path.exists(os.path.join(gd, "%s_%d.npy" % (s["key"], i)))]
    if flat:
        return np.concatenate([f.reshape(-1, 3)[::step] for f in fr]) if fr else np.zeros((0, 3))
    return fr


# ---------------------------------------------------------------- reference
def reference_stats(frames_):
    """frames_: list of HxWx3 float arrays 0..1 (Rec.709 display code values)."""
    flat = [f.reshape(-1, 3) for f in frames_]
    rg, bg, sat = pooled_bands([band_stats(f) for f in flat])
    sk = [v for v in (skin_luma(f) for f in flat) if v is not None]
    hs = [v for v in (skin_hue_sat(f) for f in flat) if v is not None]
    gr = [v for v in (greens(f) for f in flat) if v is not None]
    return {"q": QP, "frames_n": len(frames_), "per_frame": [np.quantile(f @ LW, QP).round(4).tolist() for f in flat],
            "pf_median": pf_quant(frames_).round(4).tolist(), "pf_iqr": round(pf_iqr(frames_), 4),
            "band_rg": fill(rg, 1).round(4).tolist(), "band_bg": fill(bg, 1).round(4).tolist(), "band_sat": fill(sat, .1).round(4).tolist(),
            "skin_luma": round(float(np.median(sk)), 3) if sk else None,
            "skin_hue": round(float(np.median([h for h, s in hs])), 1) if hs else None,
            "skin_sat": round(float(np.median([s for h, s in hs])), 3) if hs else None,
            "greens_hue": round(float(np.median([g[0] for g in gr])), 1) if gr else None,
            "greens_sat": round(float(np.median([g[1] for g in gr])), 3) if gr else None}


def load_frames_from(path, n=60, skip_extremes=True):
    """PNG/JPG files in a folder, or n frames spread over a video. Excludes near-black, near-white and B&W frames."""
    from PIL import Image
    out = []
    if os.path.isdir(path):
        for f in sorted(glob.glob(os.path.join(path, "*"))):
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                out.append(np.asarray(Image.open(f).convert("RGB").resize((W, H)), np.float64) / 255)
    else:
        d = media.duration(path)
        for i in range(n):
            x = media.frame_rgb(path, d * (i + 0.5) / n, W, H)
            if x is not None:
                out.append(x.astype(np.float64) / 255)
    if skip_extremes:
        keep = []
        for f in out:
            l = f.reshape(-1, 3) @ LW
            if np.median(l) < 0.06 or np.median(l) > 0.9 or colourfulness(f.reshape(-1, 3)) < 0.03:
                continue
            keep.append(f)
        out = keep
    return out


# ---------------------------------------------------------------- CDL fit
def refit(raw, c, target, power_min=0.8, offset_min=-0.08):
    """New slope (channel ratios kept = white balance), offset, power so the shot's luma p2/p50/p98 land on
    target. Bounds keep power >= power_min and a mild negative offset at most (the black-clamp lesson)."""
    from scipy.optimize import least_squares
    gains = np.array(c["slope"]) / np.mean(c["slope"])

    def res(v):
        cc = dict(c, slope=list(v[0] * gains), offset=v[1], power=v[2])
        return np.percentile(cdl(raw, cc) @ LW, [2, 50, 98]) - target

    x0 = [float(np.clip(np.mean(c["slope"]), 0.6, 1.6)), float(np.clip(c["offset"], offset_min, 0.15)), float(np.clip(c["power"], power_min, 2.2))]
    r = least_squares(res, x0, diff_step=1e-3, bounds=([0.6, offset_min, power_min], [1.6, 0.15, 2.2]))
    s, o, p = r.x
    return [round(float(v), 4) for v in s * gains], round(float(o), 4), round(float(p), 4)


def enforce_floor(raw, c, max_share):
    """Raise the offset until the clamp share is within max_share and the zero point sits below the darkest 0.1 %."""
    c = dict(c)
    q001 = np.quantile(raw, 0.001, axis=0)
    for _ in range(60):
        zero = -c["offset"] / np.array(c["slope"])
        if clamp_share(raw, c) <= max_share and np.all(zero <= q001 + 1e-9):
            break
        c["offset"] = round(c["offset"] + 0.002, 4)
    return c


def warm_time_groups(cfg):
    return [time_group["name"] for time_group in cfg["time_groups"] if time_group["warm"]]


def initial_wb(raw, group, wb_pull, wb_limit, warm_groups=()):
    """Per-channel gains: part of the way toward a neutral mid-grey average; the groups in warm_groups (the
    config's time groups with warm = true: golden hour, night) keep warmth."""
    l = raw @ LW
    m = (l > 0.25) & (l < 0.75)
    if m.sum() < 100:
        return [1.0, 1.0, 1.0]
    mean = raw[m].mean(0)
    target = mean @ LW
    g = (target / np.maximum(mean, 1e-6)) ** (wb_pull * (0.4 if group in warm_groups else 1.0))
    g = np.clip(g, 1 - wb_limit, 1 + wb_limit)
    return [round(float(v), 4) for v in g / g[1]]


def fit(cfg, ref_day, ref_night=None, name="look_v1", log=print):
    """Camera match (CDL per shot) + look LUTs. Writes grade/<name>/cdl.json, LUTs and fit_report.json."""
    G = cfg["grade"]
    cd, tg = G["cdl"], G["targets"]
    max_share = tg["black_clip_max_pct"] / 100.0
    keep = np.array([cd["keep_deviation_ends"], cd["keep_deviation_mid"], cd["keep_deviation_ends"]])
    drones = {c["id"] for c in cfg["cameras"] if c["kind"] == "drone"} | set(cd["face_pass_exclude"])
    shots = load_shots(cfg)
    out_dir = media.ensure_dir(os.path.join(grade_dir(cfg), name))
    raw = {s["key"]: shot_frames(cfg, s, step=4, flat=True) for s in shots}
    shots = [s for s in shots if len(raw[s["key"]])]
    warm_groups = warm_time_groups(cfg)
    log("white balance keeps warmth in: %s; night group (the last one): %s"
        % (warm_groups or "no time group", cfg["time_groups"][-1]["name"]))
    if not warm_groups:
        log("NOTE: no time group has warm = true, so every group is pulled fully to neutral. Golden hour and night "
            "used to keep warmth by being named 'golden' and 'night': set warm = true on those [[time_groups]].")
    # 1 white balance and identity start
    base = {}
    for s in shots:
        base[s["key"]] = {"slope": initial_wb(raw[s["key"]], s["group"], cd["wb_pull"], cd["wb_limit"], warm_groups), "offset": 0.0, "power": 1.0,
                          "sat": 1.0, "camera": s["camera"], "group": s["group"], "clip": s["clip"]}
    q = {k: np.percentile(cdl(raw[k], base[k]) @ LW, [2, 50, 98]) for k in base}
    groups = [g["name"] for g in cfg["time_groups"]]
    BASE = {}
    for g in groups:
        ks = [k for k in q if base[k]["group"] == g]
        if not ks:
            continue
        b = np.median([q[k] for k in ks], 0)
        if g != groups[0] and g != groups[-1] and groups[0] in BASE:     # late-day groups no darker than the day
            b[1] = max(b[1], BASE[groups[0]][1] - 0.02)
        BASE[g] = b
        log("base %-10s n=%3d p2/p50/p98 %s" % (g, len(ks), np.round(b, 3)))
    cohorts = {}
    for k, c in base.items():
        cohorts.setdefault((c["camera"], c["group"]), []).append(k)

    def targets(ks, T, extra=None):
        med = np.median([q[k] for k in ks], 0)
        out = {}
        for k in ks:
            t = T + keep * (q[k] - med)
            if extra and k in extra:
                t[1] += extra[k]
            t[1] = float(np.clip(t[1], q[k][1] - 0.15, q[k][1] + 0.10))
            t[0] = float(np.clip(t[0], 0.5 * q[k][0], max(q[k][0], 0.02) + 0.04))
            t[2] = float(np.clip(t[2], 0.80, 0.985))
            out[k] = np.sort(t)
        return out

    def do_fit(k, t):
        sl, of, pw = refit(raw[k], base[k], t, cd["power_min"])
        base[k].update(slope=sl, offset=of, power=pw)
        base[k].update(enforce_floor(raw[k], base[k], max_share))

    for co, ks in sorted(cohorts.items()):
        if co[1] not in BASE:
            continue
        for k, t in targets(ks, BASE[co[1]]).items():
            do_fit(k, t)
    # 2 face pass
    sk = {k: (skin_luma(cdl(raw[k], base[k])) if base[k]["camera"] not in drones else None) for k in base}
    nudged = 0
    for g in BASE:
        ks = [k for k in base if base[k]["group"] == g and sk[k] is not None]
        if len(ks) < 5:
            continue
        m = np.median([sk[k] for k in ks])
        for co, cks in cohorts.items():
            if co[1] != g:
                continue
            extra = {k: -cd["face_pull"] * (sk[k] - m - np.sign(sk[k] - m) * cd["face_dead_zone"])
                     for k in cks if sk[k] is not None and abs(sk[k] - m) > cd["face_dead_zone"]}
            for k, t in targets(cks, BASE[g], extra).items():
                if k in extra:
                    do_fit(k, t)
                    nudged += 1
    log("%d shots nudged on faces" % nudged)
    # 3 saturation: per camera toward the other cameras' colourfulness, capped
    col = {k: colourfulness(cdl(raw[k], base[k])) for k in base}
    for g in BASE:
        ks = [k for k in base if base[k]["group"] == g]
        tgt = np.median([col[k] for k in ks])
        for cam in {base[k]["camera"] for k in ks}:
            ck = [k for k in ks if base[k]["camera"] == cam]
            f = float(np.clip(tgt / np.median([col[k] for k in ck]), 0.90, 1.12)) if len(ck) >= 5 and len(ks) >= 15 else 1.0
            for k in ck:
                base[k]["sat"] = round(float(np.clip(base[k]["sat"] * f, 0.85, cd["sat_cap"])), 3)
    # 4 looks
    sub = cfg["resolve"]["lut_subfolder"] or name
    lut_day, lut_night, lut_col = ("%s/%s_%s.cube" % (sub, name, t) for t in ("day", "night", "night_coloured"))
    night_name = groups[-1]
    day_frames, night_frames = [], []
    day_shows_faces, night_shows_faces = [], []
    for s in shots:
        b = base[s["key"]]
        y = cdl(raw[s["key"]], b)
        is_night = b["group"] == night_name
        b["lut"] = lut_night if is_night else lut_day
        if is_night and coloured_light(y):
            b["lut"] = lut_col
            continue
        (night_frames if is_night else day_frames).append(y.reshape(1, -1, 3))
        (night_shows_faces if is_night else day_shows_faces).append(b["camera"] not in drones)
    ref_n = ref_night or ref_day
    t_day = np.array(ref_day["pf_median"])
    Lday, rep_day = fit_look(day_frames, t_day, ref_day, tg, tag="day", log=log, face_target=tg["face_luma_day"],
                             face_frames=day_shows_faces)
    t_night = np.array(ref_n["pf_median"])
    if tg["night_p50"]:
        t_night = t_night ** (np.log(tg["night_p50"]) / np.log(t_night[4]))
    cool = (np.full(8, 0.985), np.r_[1.0, 1.01, 1.015, 1.02, 1.025, 1.025, 1.02, 1.01])
    if night_frames:
        Lnight, rep_night = fit_look(night_frames, t_night, ref_n, tg, neutral=cool, gr_floor=0.72, fit_greens=False,
                                     sat_lim=(0.75, 1.2), tag="night", log=log, face_target=tg["face_luma_night"],
                                     face_frames=night_shows_faces)
        if tg["night_p50"] and rep_night["face_shift"] > 0 and rep_night["ours_pf"][4] > tg["night_p50"] + 0.01:
            log("  night: p50 %.3f is above night_p50 %.3f because of the face target %.3f: the two numbers disagree, "
                "ask which wins" % (rep_night["ours_pf"][4], tg["night_p50"], tg["face_luma_night"]))
        Lcol = Look(rep_night["curve_x"], rep_night["curve_y"], np.ones(8), np.ones(8), np.ones(8), 0.0, 1.0, skin=False)
    else:
        Lnight, rep_night, Lcol = Lday, None, Lday
    lut_root = os.path.join(out_dir, "luts")
    for lut, fn in ((lut_day, Lday), (lut_night, Lnight), (lut_col, Lcol)):
        write_cube(os.path.join(lut_root, os.path.basename(lut)), fn, os.path.basename(lut)[:-5])
    for b in base.values():
        b["clamp_share"] = None
    for s in shots:
        base[s["key"]]["clamp_share"] = round(clamp_share(raw[s["key"]], base[s["key"]]), 5)
    out = {k: dict(v, slope=[round(float(a), 4) for a in v["slope"]]) for k, v in base.items()}
    json.dump(out, open(os.path.join(out_dir, "cdl.json"), "w", encoding="utf-8"), indent=1)
    json.dump({"base": {g: np.round(v, 3).tolist() for g, v in BASE.items()}, "day": rep_day, "night": rep_night,
               "luts": {"day": lut_day, "night": lut_night, "night_coloured": lut_col}},
              open(os.path.join(out_dir, "fit_report.json"), "w", encoding="utf-8"), indent=1)
    over = sum(1 for v in out.values() if v["clamp_share"] > max_share)
    log("wrote %s: %d shots, %d over the black-clamp limit" % (out_dir, len(out), over))
    return out


def fit_look(base_frames, target, ref, tg, neutral=None, iters=12, gr_floor=0.80, fit_greens=True, sat_lim=(0.55, 1.35), tag="day", log=print,
             face_target=None, face_frames=None):
    shows_faces = face_frames if face_frames is not None else [True] * len(base_frames)

    def face_lumas(graded_frames):
        return [luma for luma, counts in zip((skin_luma(f) for f in graded_frames), shows_faces) if counts and luma is not None]

    face_shift = 0.0
    rrg, rbg, rsat = np.array(ref["band_rg"]), np.array(ref["band_bg"]), np.array(ref["band_sat"])
    if neutral is not None:
        rrg, rbg = neutral
    g_h = ref.get("greens_hue") or 80.0
    g_s = ref.get("greens_sat") or 0.30
    skin_h = float(np.mean(tg["skin_hue_deg"]))
    skin_sat = [min(v, tg["skin_sat_cap"]) for v in (.35, .33, .23, .14, .08)]
    gR, gB, satk, gdh, gk = np.ones(8), np.ones(8), np.ones(8), 0.0, 1.0
    t_iqr = tg["iqr"] or ref["pf_iqr"]
    target0, a = np.array(target, float), 0.0
    flat = [f.reshape(-1, 3) for f in base_frames]
    bp = pf_quant(flat)
    cx = np.maximum.accumulate(np.r_[0, bp, 1] + np.arange(len(bp) + 2) * 1e-4)
    ceil = min(CEIL, tg["white_rolloff"] + 0.025)
    cy = np.r_[FLOOR, target, ceil]
    p, iqr = bp, 0.0
    for it in range(iters):
        cy = np.maximum.accumulate(np.clip(cy, 0, ceil) + np.arange(len(cy)) * 1e-4)
        L = Look(cx, cy, gR, gB, satk, gdh, gk, skin_h=skin_h, skin_sat=skin_sat)
        outs = [L(f) for f in flat]
        p = pf_quant(outs)
        rg, bg, sat = pooled_bands([band_stats(o) for o in outs])
        rg, bg, sat = fill(rg, 1), fill(bg, 1), fill(sat, .1)
        gR = np.clip(gR * (rrg / rg) ** DAMP, gr_floor, 1.20)
        gB = np.clip(gB * (rbg / bg) ** DAMP, 0.75, 1.20)
        satk = np.clip(satk * (rsat / np.maximum(sat, 1e-3)) ** DAMP, *sat_lim)
        gr = [g for g in (greens(o) for o in outs) if g]
        gh, gs = (np.median([g[0] for g in gr]), np.median([g[1] for g in gr])) if len(gr) >= 5 else (g_h, g_s)
        if fit_greens:
            gdh = float(np.clip(gdh + 0.8 * (g_h - gh), -20, 20))
            gk = float(np.clip(gk * (g_s / gs) ** 0.8, 0.7, 1.25))
        iqr = pf_iqr(outs)
        a = float(np.clip(a + 0.8 * (iqr - t_iqr) / 2, 0, 0.05))
        if face_target:
            faces_now = face_lumas(outs)
            if len(faces_now) >= FACE_ANCHOR_MIN_SHOTS:
                face_shift = float(np.clip(face_shift + FACE_ANCHOR_GAIN * (face_target - np.median(faces_now)),
                                           -FACE_SHIFT_MAX, FACE_SHIFT_MAX))
        target = target0 + a * np.array([0, 0, .5, 1, 0, -1, -.5, 0, 0]) + face_shift * FACE_SHIFT_BY_QUANTILE
        cy = cy + 0.8 * np.r_[0, target - p, 0]
        cy[0], cy[-1] = FLOOR, ceil
    cy = np.maximum.accumulate(np.clip(cy, 0, ceil) + np.arange(len(cy)) * 1e-4)
    L = Look(cx, cy, gR, gB, satk, gdh, gk, skin_h=skin_h, skin_sat=skin_sat)
    outs = [L(f) for f in flat]
    p = pf_quant(outs)
    sk = face_lumas(outs)
    face_anchored = bool(face_target) and len(sk) >= FACE_ANCHOR_MIN_SHOTS
    face_limited = face_anchored and abs(face_shift) >= FACE_SHIFT_MAX - 1e-9
    log("  %s: per-frame p %s  IQR %.3f (target %.3f)  faces %s" % (tag, np.round(p, 3), pf_iqr(outs), t_iqr,
                                                                    round(float(np.median(sk)), 3) if sk else None))
    if face_target and not face_anchored:
        log("  %s: face target %.3f NOT fitted: fewer than %d shots show faces" % (tag, face_target, FACE_ANCHOR_MIN_SHOTS))
    elif face_limited:
        log("  %s: face target %.3f NOT reached: the mids moved the most allowed (%+.2f) away from the reference; "
            "the reference and the face target disagree, ask which wins" % (tag, face_target, face_shift))
    elif face_target:
        log("  %s: mids moved %+.3f from the reference to put faces on the target %.3f" % (tag, face_shift, face_target))
    return L, {"q": QP, "target_pf": np.round(target, 3).tolist(), "ours_pf": np.round(p, 3).tolist(), "ours_iqr": round(pf_iqr(outs), 3),
               "target_iqr": round(float(t_iqr), 3), "faces": round(float(np.median(sk)), 3) if sk else None,
               "face_target": face_target, "face_shift": round(face_shift, 4), "face_limited": face_limited,
               "curve_x": np.round(cx, 4).tolist(), "curve_y": np.round(cy, 4).tolist(), "gR": gR.round(4).tolist(),
               "gB": gB.round(4).tolist(), "satk": satk.round(4).tolist(), "green_dh": round(gdh, 2), "green_k": round(gk, 3)}


# ---------------------------------------------------------------- reports
def scope_table(cfg, cdl_map=None, lut_dir=None):
    """Per camera x time group: median per-frame p1/p10/p50/p90/p99, IQR, faces, skin hue/sat, clamp count."""
    shots = load_shots(cfg)
    cubes = {}
    rows = {}
    for s in shots:
        fr = shot_frames(cfg, s)
        if not fr:
            continue
        c = cdl_map.get(s["key"]) if cdl_map else None
        if c:
            fr = [cdl(f, c) for f in fr]
            if lut_dir and c.get("lut"):
                lp = os.path.join(lut_dir, os.path.basename(c["lut"]))
                if lp not in cubes:
                    cubes[lp] = read_cube(lp)
                fr = [apply_cube(f, cubes[lp]) for f in fr]
        k = (s["camera"], s["group"])
        e = rows.setdefault(k, {"frames": [], "clamped": 0, "shots": 0})
        e["frames"] += fr
        e["shots"] += 1
        if c and c.get("clamp_share", 0) and c["clamp_share"] > cfg["grade"]["targets"]["black_clip_max_pct"] / 100:
            e["clamped"] += 1
    out = []
    for (cam, g), e in sorted(rows.items()):
        p = pf_quant(e["frames"], [0.01, 0.10, 0.50, 0.90, 0.99])
        flat = [f.reshape(-1, 3) for f in e["frames"]]
        sk = [v for v in (skin_luma(f) for f in flat) if v is not None]
        hs = [v for v in (skin_hue_sat(f) for f in flat) if v is not None]
        out.append({"camera": cam, "group": g, "shots": e["shots"], "p1": round(p[0], 3), "p10": round(p[1], 3), "p50": round(p[2], 3),
                    "p90": round(p[3], 3), "p99": round(p[4], 3), "iqr": round(pf_iqr(e["frames"]), 3),
                    "faces": round(float(np.median(sk)), 3) if sk else None,
                    "skin_hue": round(float(np.median([h for h, s in hs])), 1) if hs else None,
                    "skin_sat": round(float(np.median([s for h, s in hs])), 3) if hs else None, "clamped_shots": e["clamped"]})
    return out


def clamp_report(cfg, cdl_map):
    shots = load_shots(cfg)
    lim = cfg["grade"]["targets"]["black_clip_max_pct"] / 100
    per_cam = {}
    for s in shots:
        c = cdl_map.get(s["key"])
        if not c:
            continue
        x = shot_frames(cfg, s, step=2, flat=True)
        if not len(x):
            continue
        sh = clamp_share(x, c)
        e = per_cam.setdefault(s["camera"], {"shots": 0, "over": 0, "shares": []})
        e["shots"] += 1
        e["over"] += sh > lim
        e["shares"].append(sh)
    return {k: {"shots": v["shots"], "over_limit": int(v["over"]), "median_share_pct": round(float(np.median(v["shares"]) * 100), 2)}
            for k, v in per_cam.items()}


def preview(cfg, cdl_map, lut_dir, out, n=24):
    from PIL import Image, ImageDraw
    shots = load_shots(cfg)
    step = max(1, len(shots) // n)
    pick = shots[::step][:n]
    tiles = []
    cubes = {}
    for s in pick:
        fr = shot_frames(cfg, s)
        if not fr:
            continue
        f = fr[len(fr) // 2]
        c = cdl_map.get(s["key"])
        g = cdl(f, c) if c else f
        if c and c.get("lut"):
            lp = os.path.join(lut_dir, os.path.basename(c["lut"]))
            cubes.setdefault(lp, read_cube(lp))
            g = apply_cube(g, cubes[lp])
        row = np.concatenate([f, g], 1)
        im = Image.fromarray((np.clip(row, 0, 1) * 255).astype(np.uint8))
        ImageDraw.Draw(im).text((4, 4), "%s %s %s" % (s["camera"], s["group"], s["clip"]), fill=(255, 255, 0))
        tiles.append(im)
    if not tiles:
        return None
    sheet = Image.new("RGB", (tiles[0].width * 2, tiles[0].height * ((len(tiles) + 1) // 2)))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % 2) * t.width, (i // 2) * t.height))
    sheet.save(out, quality=90)
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Grade: measure, reference, fit, clamp test, preview (offline)")
    ap.add_argument("action", choices=["measure", "reference", "fit", "clamp", "scopes", "preview"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--snapshot")
    ap.add_argument("--frames")
    ap.add_argument("--reference")
    ap.add_argument("--reference-night")
    ap.add_argument("--name", default="look_v1")
    ap.add_argument("--cdl")
    ap.add_argument("--out")
    ap.add_argument("--n", type=int, default=24)
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    media.set_tools(cfg)
    if a.action == "measure":
        measure(cfg, json.load(open(a.snapshot, encoding="utf-8")))
    elif a.action == "reference":
        st = reference_stats(load_frames_from(a.frames))
        out = a.out or os.path.join(media.ensure_dir(os.path.join(grade_dir(cfg), "reference")), "reference_stats.json")
        json.dump(st, open(out, "w", encoding="utf-8"), indent=1)
        print("wrote %s (%d frames): per-frame p %s, IQR %s, faces %s" % (out, st["frames_n"], st["pf_median"], st["pf_iqr"], st["skin_luma"]))
    elif a.action == "fit":
        ref = json.load(open(a.reference, encoding="utf-8"))
        refn = json.load(open(a.reference_night, encoding="utf-8")) if a.reference_night else None
        fit(cfg, ref, refn, a.name)
    else:
        cm = json.load(open(a.cdl, encoding="utf-8")) if a.cdl else None
        if a.action == "clamp":
            print(json.dumps(clamp_report(cfg, cm), indent=1))
        elif a.action == "scopes":
            lut_dir = os.path.join(os.path.dirname(a.cdl), "luts") if a.cdl else None
            for r in scope_table(cfg, cm, lut_dir):
                print(json.dumps(r))
        else:
            print("wrote", preview(cfg, cm, os.path.join(os.path.dirname(a.cdl), "luts"), a.out, a.n))
