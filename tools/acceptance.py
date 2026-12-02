"""Acceptance test without Resolve: run the offline intake stages on a real wedding's raw media (read-only) into a
scratch folder and compare with known answers.

The expectations file and the local config live outside git (research/acceptance/), because they hold real paths
and names. expected.json:
{
  "inventory_summary": "<path to the original summary.json>",        # per-camera clip counts and fps, exact
  "inventory_camera_map": {"<camera id>": "<original summary key>"},    # our camera id -> original key
  "offsets": {"B": [-1929.07, 0.1]},                                   # audio-synced cameras: [value, tolerance s]
  "recorder_start": {"R1": ["17:34:50.03", 0.04]},                     # [HH:MM:SS.ss, tolerance s]
  "visual_pairs": "<path to confirmed pairs JSON>", "visual_offsets": {"D": [-103.0, 1.0]},
  "grid": "<path to the original grid JSON>", "grid_tolerance_s": 0.010,
  "extra": {"beat_plans": [...], "echo": {...}}                         # optional cross-checks
}

    python tools/acceptance.py --config research/acceptance/wedding.local.toml --expected research/acceptance/expected.json [--skip-slow]
Writes <work_root>/acceptance_report.json and prints PASS/FAIL per check. Never writes under media_root.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "wedding-film")
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))

from wf import clocksync, config as wfconfig, inventory, media, music  # noqa: E402

results = []


def check(name, ok, detail):
    results.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})
    print("%-4s %-44s %s" % ("PASS" if ok else "FAIL", name, detail), flush=True)


def hms(s):
    h, m, x = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--expected", required=True)
    ap.add_argument("--skip-slow", action="store_true", help="reuse existing clock sync and grid outputs")
    a = ap.parse_args()
    cfg = wfconfig.load(a.config, check_paths=True)
    exp = json.load(open(a.expected, encoding="utf-8"))
    media.set_tools(cfg)
    work = cfg["paths"]["work_root"]
    media_root = os.path.normcase(os.path.abspath(cfg["paths"]["media_root"]))
    assert not os.path.normcase(os.path.abspath(work)).startswith(media_root), "work_root inside media_root"

    # 1 inventory: exact counts
    rows, summary = inventory.run(cfg)
    orig = json.load(open(exp["inventory_summary"], encoding="utf-8"))
    for cid, okey in exp["inventory_camera_map"].items():
        o, n = orig[okey], summary[cid]
        same = o["clips"] == n["clips"] and o["fps"] == n["fps"] and abs(o["total_minutes"] - n["total_minutes"]) < 0.05
        check("inventory %s" % cid, same, "clips %s vs %s, fps %s vs %s, minutes %s vs %s" % (
            n["clips"], o["clips"], n["fps"], o["fps"], n["total_minutes"], o["total_minutes"]))

    # 2 audio clock sync
    out = wfconfig.work_path(cfg, "sync", "clock_sync.json")
    if a.skip_slow and os.path.exists(out):
        res = json.load(open(out, encoding="utf-8"))["result"]
    else:
        res, matches = clocksync.audio_sync(cfg, rows, log=lambda *x: None)
        media.ensure_dir(os.path.dirname(out))
        json.dump({"result": res, "matches": matches}, open(out, "w", encoding="utf-8"), indent=1)
    for cid, (val, tol) in exp["offsets"].items():
        got = res["cameras"].get(cid, {}).get("offset_s")
        check("clock offset %s" % cid, got is not None and abs(got - val) <= tol, "%s s (expected %s +-%s)" % (got, val, tol))
    for rid, spec in exp["recorder_start"].items():
        # [start, tol] or [start, tol, reference clip]: a start measured against one reference clip is checked
        # against the recorder's start for that clip (clip starts are whole seconds, so each clip gives its own)
        val, tol = spec[:2]
        clip = spec[2] if len(spec) > 2 else None
        rec0 = (res["recorders"].get(rid) or [{}])[0]
        if clip:
            got = next((b["start_on_reference"] for b in rec0.get("by_reference_clip", []) if b.get("clip") == clip), None)
        else:
            got = rec0.get("start_on_reference")
        check("recorder start %s%s" % (rid, " vs " + clip if clip else ""), got is not None and abs(hms(got) - hms(val)) <= tol,
              "%s (expected %s +-%s s)" % (got, val, tol))

    # 3 visual pairs (cameras without audio)
    pairs = json.load(open(exp["visual_pairs"], encoding="utf-8"))
    vis = clocksync.visual_offset(cfg, rows, pairs)
    for cid, (val, tol) in exp["visual_offsets"].items():
        got = vis.get(cid, {}).get("offset_s")
        check("visual offset %s" % cid, got is not None and abs(got - val) <= tol, "%s s from %d pairs (expected %s +-%s)" % (
            got, vis.get(cid, {}).get("pairs", 0), val, tol))

    # 4 music grid
    gpath = wfconfig.work_path(cfg, "music", "grid.json")
    if not (a.skip_slow and os.path.exists(gpath)):
        G = {}
        for song in cfg["music"]:
            G[os.path.basename(song["file"])], _ = music.grid(cfg, song)
        media.ensure_dir(os.path.dirname(gpath))
        json.dump(G, open(gpath, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    new = json.load(open(gpath, encoding="utf-8"))
    old = json.load(open(exp["grid"], encoding="utf-8"))
    tol = exp.get("grid_tolerance_s", 0.010)
    for k, o in old.items():
        n = new.get(k)
        if not n:
            check("grid %s" % k[:30], False, "missing")
            continue
        worst, parts = 0.0, []
        ok = True
        for f in ("bars", "beats", "phrases", "accents"):
            if len(o[f]) != len(n[f]):
                ok = False
                parts.append("%s count %d vs %d" % (f, len(n[f]), len(o[f])))
                continue
            d = max([abs(x - y) for x, y in zip(o[f], n[f])] or [0])
            worst = max(worst, d)
            ok = ok and d <= tol
        check("grid %s" % os.path.splitext(k)[0][-30:], ok, "max |diff| %.1f ms over bars/beats/phrases/accents %s" % (worst * 1000, "; ".join(parts)))

    # 5 optional cross-checks
    ex = exp.get("extra", {})
    for bp in ex.get("beat_plans", []):
        cmd = [sys.executable, os.path.join(PLUGIN, "scripts", "wfrun.py"), "cutsync", "plan", "--config", a.config,
               "--snapshot", bp["snapshot"], "--timeline", bp["timeline"], "--skip-songs", ",".join(bp.get("skip_songs", [])),
               "--motion-dir", bp["motion_dir"], "--out", wfconfig.work_path(cfg, "cutsync", "plan_%s.json" % bp["timeline"].lower())]
        subprocess.run(cmd, capture_output=True, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        a_ = json.load(open(bp["original"], encoding="utf-8"))["moves"]
        b_ = json.load(open(wfconfig.work_path(cfg, "cutsync", "plan_%s.json" % bp["timeline"].lower()), encoding="utf-8"))["moves"]
        key = lambda m: (m["cut"], m["frame"], m["d"], m.get("target"))
        check("beat re-cut plan %s" % bp["timeline"], set(map(key, a_)) == set(map(key, b_)), "%d moves vs original %d, identical %d" % (
            len(b_), len(a_), len(set(map(key, a_)) & set(map(key, b_)))))
    if ex.get("echo"):
        import numpy as np
        import soundfile as sf
        from wf import transitions
        e = ex["echo"]
        y = transitions.echo_tail(e["song"], e["at"], e["bpm"], e["len"])
        o, _ = sf.read(e["original"])
        n = min(len(o), len(y))
        d = float(np.abs(y[:n] - o[:n]).max())
        check("echo tail", len(o) == len(y) and d < 1e-4, "max |diff| %.2e, lengths %d/%d" % (d, len(y), len(o)))

    rep = {"config": os.path.abspath(a.config), "results": results,
           "passed": sum(r["status"] == "PASS" for r in results), "failed": sum(r["status"] == "FAIL" for r in results)}
    json.dump(rep, open(os.path.join(work, "acceptance_report.json"), "w", encoding="utf-8"), indent=1)
    print("\n%d passed, %d failed -> %s" % (rep["passed"], rep["failed"], os.path.join(work, "acceptance_report.json")))
    return 1 if rep["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
