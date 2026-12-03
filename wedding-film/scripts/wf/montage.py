"""Montage planner and offline preview. Offline; never touches Resolve. Ported from the source wedding's party
montage (status: proven, applied and checked on renders).

A montage SPEC (JSON, written with the user per wedding) lists shots in beats on a song's grid:
{
  "fps": 25, "song": "<song file name as in grid.json>", "song_file": "<path>",
  "song0": <timeline frame of song time 0>, "pic0": <first picture frame>,
  "segments": [                                      # consecutive stretches of the song
    {"beats_from_s": 0.0, "beats_to_s": 79.8,        # the grid beats this segment counts on
     "shots": [{"clip": "<name>", "src_s": 32.9, "beats": 4, "note": "entrance"},
               {"clip": "<name>", "src_s": 7.69, "steps": [[2, 100], [2, 50]], "note": "stepped slow motion"}]},
    {"hold": {"clip": "<name>", "src_s": 8.05, "until_s": 82.15, "note": "song's own stop"}},
    {"beats_from_s": 82.14, "beats_to_s": 999, "carry_frames": 21,
     "shots": [..., {"clip": "<name>", "src_s": 84.0, "steps": [[2, 100], ["carry", 50]]}]}
  ],
  "music_end_s": 89.83,                               # where the song is cut (or omit for the last segment end)
  "voices": [{"clip": "<name>", "src_in": 0.0, "src_out": 3.0, "text": "...",
              "sync_with": null,                      # null = in sync with the piece showing this clip;
                                                      # "<clip>" = start with the first piece showing that clip
              "dip": true, "level_ref_s": null}],     # level_ref_s: [song s, dur] to level-match against (else under the line)
  "dip_db": -6, "dip_ramp_frames": 3, "dip_pad_frames": 2
}
Rules kept from the source: 50 % speed only on 50p sources; in-points kept on even 50p frames (Resolve snaps odd
ones); dips closer than 1 s merge (separate dips pump); a voice sits about 2 dB under the undipped music level.

    python scripts/wfrun.py montage plan    --config c.toml --spec spec.json --out plan.json
    python scripts/wfrun.py montage preview --plan plan.json --out preview.mp4
"""
import csv
import json
import os
import subprocess
import tempfile

import numpy as np

from . import config as wfconfig
from . import inventory as inv
from . import media


def _rms_db(fn, ss, t):
    y = media.decode_audio(fn, 16000, start=ss, dur=t, dtype="f32")
    return 20 * np.log10(np.sqrt((y ** 2).mean()) + 1e-9) if len(y) else -120.0


def build_plan(cfg, spec, grid_path=None):
    FPS = spec.get("fps") or cfg["resolve"]["timeline_fps"]
    G = json.load(open(grid_path or wfconfig.work_path(cfg, "music", "grid.json"), encoding="utf-8"))[spec["song"]]
    rows_inv = {r["name"]: r for r in inv.load_rows(cfg)}
    by_stem = {os.path.splitext(n)[0]: r for n, r in rows_inv.items()}
    root = cfg["paths"]["media_root"]

    def row(c):
        return rows_inv.get(c) or by_stem[os.path.splitext(c)[0]]

    def clipfile(c):
        return os.path.join(root, row(c)["file"])

    def cfps(c):
        return float(row(c)["fps"])

    song0 = spec["song0"]

    def F(s):
        return song0 + int(round(s * FPS))

    pieces, table = [], []

    def add_shot(c, src_s, steps, rec0, rec1, note, beat_s):
        fps = cfps(c)
        src = int(round(src_s * fps))
        if fps == 50:
            src -= src % 2
        steps = steps or [[None, 100]]
        lens, t = [], rec0
        for b, sp in steps:
            if b in (None, "carry"):
                lens.append((rec1 - t, sp))
                t = rec1
            else:
                n = int(round(b * beat_s * FPS))
                lens.append((n, sp))
                t += n
        if t != rec1:
            lens[-1] = (lens[-1][0] + rec1 - t, lens[-1][1])
        r = rec0
        for n, sp in lens:
            if sp < 100 and fps < FPS * 100.0 / sp - 1e-6:
                raise ValueError("%s: %d %% needs a source of at least %d fps" % (c, sp, FPS * 100 / sp))
            pieces.append({"clip": c, "file": clipfile(c), "src_fps": fps, "src": src, "rec": r, "len": n, "speed": sp})
            table.append({"rec_s": "%.2f" % (r / FPS), "song_s": "%.2f" % ((r - song0) / FPS), "len_fr": n, "clip": c,
                          "src_s": "%.2f" % (src / fps), "speed": sp, "note": note})
            src += int(round(n * fps / FPS * sp / 100))
            r += n
            note = ""
            if fps == 50 and src % 2:
                src += 1

    rec = spec["pic0"]
    for seg in spec["segments"]:
        if "hold" in seg:
            h = seg["hold"]
            end = F(h["until_s"])
            add_shot(h["clip"], h["src_s"], None, rec, end, h.get("note", ""), 0)
            rec = end
            continue
        beats = [b for b in G["beats"] if seg["beats_from_s"] <= b < seg["beats_to_s"]]
        beat_s = float(np.median(np.diff(beats))) if len(beats) > 1 else 0.5
        k = 0
        for i, s in enumerate(seg["shots"]):
            steps = s.get("steps")
            nb = sum(x[0] for x in steps if x[0] != "carry") if steps else s["beats"]
            k += nb
            if k >= len(beats):
                raise ValueError("segment from %.2f s runs out of beats at shot %d (%s)" % (seg["beats_from_s"], i, s["clip"]))
            end = F(beats[k])
            if i == len(seg["shots"]) - 1:
                end += seg.get("carry_frames", 0)
            add_shot(s["clip"], s["src_s"], steps, rec, end, s.get("note", ""), beat_s)
            rec = end
    pic1 = rec
    music_end = F(spec["music_end_s"]) if spec.get("music_end_s") else pic1
    song_file = spec["song_file"]
    dip_db, ramp, pad = spec.get("dip_db", -6.0), spec.get("dip_ramp_frames", 3), spec.get("dip_pad_frames", 2)
    voices, dips = [], []
    for v in spec.get("voices", []):
        host_clip = v.get("sync_with") or v["clip"]
        host = next(p for p in pieces if os.path.splitext(p["clip"])[0] == os.path.splitext(host_clip)[0])
        if v.get("sync_with"):
            vrec = host["rec"]
        else:
            vrec = host["rec"] + int(round((v["src_in"] - host["src"] / host["src_fps"]) * FPS))
        n = int(round((v["src_out"] - v["src_in"]) * FPS))
        song_s = (vrec - song0) / FPS
        ref = v.get("level_ref_s")
        m_db = _rms_db(song_file, ref[0], ref[1]) if ref else _rms_db(song_file, max(0, song_s), n / FPS)
        gain = float(np.clip(m_db - _rms_db(clipfile(v["clip"]), v["src_in"], v["src_out"] - v["src_in"]) - 2.0, -12, 18))
        voices.append({"clip": v["clip"], "file": clipfile(v["clip"]), "src_s": v["src_in"], "rec": vrec, "len": n,
                       "gain_db": round(gain, 1), "text": v.get("text", "")})
        if v.get("dip", True):
            dips.append({"rec0": vrec - pad, "rec1": vrec + n + pad, "db": dip_db, "ramp": ramp, "text": v.get("text", "")})
    merged = []
    for d in sorted(dips, key=lambda d: d["rec0"]):
        if merged and d["rec0"] - merged[-1]["rec1"] < FPS:
            merged[-1]["rec1"] = max(merged[-1]["rec1"], d["rec1"])
            merged[-1]["text"] += " + " + d["text"]
        else:
            merged.append(dict(d))
    return {"fps": FPS, "start": spec["pic0"], "end": pic1, "song0": song0, "music_end": music_end,
            "music": [{"file": song_file, "rec": song0, "len": music_end - song0, "src_s": 0.0, "gain_db": 0.0}],
            "pieces": pieces, "cheers": voices, "dips": merged, "table": table}


def preview(plan, out, wd=None, ffmpeg="ffmpeg", size=(960, 540), hw=()):
    """Ungraded, low-resolution render of a plan: picture pieces retimed with ffmpeg, music with dips and voices.
    hw: ffmpeg input options for decoding the source clips (media.hwaccel_args())."""
    wd = wd or tempfile.mkdtemp()
    os.makedirs(wd, exist_ok=True)
    FPS, T0, T1, SR = plan["fps"], plan["start"], plan["end"], 48000
    W, H = size

    def run(cmd):
        subprocess.run(cmd, check=True, capture_output=True)

    def black(fn, n):
        run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=%dx%d:r=%d" % (W, H, FPS), "-frames:v", str(n),
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", fn])

    parts, cur = [], T0
    for k, p in enumerate(sorted(plan["pieces"], key=lambda p: p["rec"])):
        if p["rec"] > cur:
            fn = os.path.join(wd, "gap%03d.mp4" % k)
            black(fn, p["rec"] - cur)
            parts.append(fn)
        ss, sp = p["src"] / p["src_fps"], p["speed"] / 100.0
        fn = os.path.join(wd, "p%03d.mp4" % k)
        run([ffmpeg, "-y", "-v", "error", *hw, "-ss", "%.4f" % ss, "-t", "%.4f" % (p["len"] / FPS * sp + 0.2), "-i", p["file"], "-an",
             "-vf", "setpts=(PTS-STARTPTS)/%s,fps=%d,scale=%d:%d,setsar=1" % (sp, FPS, W, H),
             "-frames:v", str(p["len"]), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", fn])
        parts.append(fn)
        cur = p["rec"] + p["len"]
    if cur < T1:
        fn = os.path.join(wd, "gap_end.mp4")
        black(fn, T1 - cur)
        parts.append(fn)
    lst = os.path.join(wd, "list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        f.write("".join("file '%s'\n" % p.replace("\\", "/") for p in parts))
    vid = os.path.join(wd, "video.mp4")
    run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid])
    N = int((T1 - T0) / FPS * SR)
    mix = np.zeros(N, np.float32)

    def dec(fn, ss, t):
        return media.decode_audio(fn, SR, start=ss, dur=t, dtype="f32")

    music = np.zeros(N, np.float32)
    for m in plan["music"]:
        y = dec(m["file"], m["src_s"], m["len"] / FPS) * 10 ** (m.get("gain_db", 0) / 20)
        i = int((m["rec"] - T0) / FPS * SR)
        a, b = max(0, i), min(N, i + len(y))
        if b > a:
            music[a:b] += y[a - i:b - i]
    g = np.ones(N, np.float32)
    for d in plan["dips"]:
        a, b = int((d["rec0"] - T0) / FPS * SR), int((d["rec1"] - T0) / FPS * SR)
        r, lo = int(d.get("ramp", 4) / FPS * SR), 10 ** (d["db"] / 20)
        env = np.ones(N, np.float32)
        env[max(0, a):max(0, b)] = lo
        env[max(0, a - r):max(0, a)] = np.linspace(1, lo, max(0, a) - max(0, a - r))
        env[b:b + r] = np.linspace(lo, 1, len(env[b:b + r]))
        g = np.minimum(g, env)
    mix += music * g
    for c in plan["cheers"]:
        y = dec(c["file"], c["src_s"], c["len"] / FPS) * 10 ** (c.get("gain_db", 0) / 20)
        n = int(0.04 * SR)
        if len(y) > 2 * n:
            r = np.linspace(0, 1, n)
            y = y.copy()
            y[:n] *= r
            y[-n:] *= r[::-1]
        i = int((c["rec"] - T0) / FPS * SR)
        a, b = max(0, i), min(N, i + len(y))
        if b > a:
            mix[a:b] += y[a - i:b - i]
    pk = np.abs(mix).max() if N else 0
    if pk > 0.95:
        mix *= 0.95 / pk
    from scipy.io import wavfile
    wav = os.path.join(wd, "audio.wav")
    wavfile.write(wav, SR, np.stack([mix, mix], 1))
    run([ffmpeg, "-y", "-v", "error", "-i", vid, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out])
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Montage plan and offline preview")
    ap.add_argument("action", choices=["plan", "preview"])
    ap.add_argument("--config")
    ap.add_argument("--spec")
    ap.add_argument("--plan")
    ap.add_argument("--grid")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.action == "plan":
        cfg = wfconfig.load(a.config)
        media.set_tools(cfg)
        plan = build_plan(cfg, json.load(open(a.spec, encoding="utf-8")), a.grid)
        json.dump(plan, open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        with open(os.path.splitext(a.out)[0] + ".csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, list(plan["table"][0].keys()))
            w.writeheader()
            w.writerows(plan["table"])
        FPS = plan["fps"]
        print("%d pieces, picture %.2f-%.2f s (%.2f s), music to %.2f s; %d voices, %d dips" % (
            len(plan["pieces"]), plan["start"] / FPS, plan["end"] / FPS, (plan["end"] - plan["start"]) / FPS,
            plan["music_end"] / FPS, len(plan["cheers"]), len(plan["dips"])))
    else:
        plan = json.load(open(a.plan, encoding="utf-8"))
        ff = "ffmpeg"
        if a.config:
            cfg = wfconfig.load(a.config)
            media.set_tools(cfg)
            ff = cfg["tools"]["ffmpeg"]
        print(media.decode_note())
        print("wrote", preview(plan, a.out, ffmpeg=ff, hw=media.hwaccel_args()))
