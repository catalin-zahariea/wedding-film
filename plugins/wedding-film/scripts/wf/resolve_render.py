"""Render jobs, started ONLY by their own job IDs. Standard library only (ResolvePython).
Ported from the source wedding's render scripts (proven there); untested here until the throwaway-project test.

Rules (references/api-quirks.md section 11):
- never StartRendering() without job IDs: it renders the whole queue;
- wait a few seconds after AddRenderJob; a job can stay "Ready": restart only those, then check the file;
- delete your own check jobs afterwards; leave the queue as it was; check outputs' timestamps before measuring;
- delivery jobs carry MarkIn/MarkOut: after a length change they must be reset to the full timeline (with OK).

    ResolvePython.exe scripts/wfrun.py resolve_render audio    --config c.toml --timeline Highlight --out <dir> --name hl_audio
    ResolvePython.exe scripts/wfrun.py resolve_render frames   --config c.toml --timeline Highlight --out <dir> --frames 322,975
    ResolvePython.exe scripts/wfrun.py resolve_render segment  --config c.toml --timeline Highlight --out <dir> --seg name:100:400
    ResolvePython.exe scripts/wfrun.py resolve_render delivery-setup --config c.toml [--test]
    ResolvePython.exe scripts/wfrun.py resolve_render delivery-check --config c.toml
    ResolvePython.exe scripts/wfrun.py resolve_render delivery-reset-range --config c.toml --deliverable highlight
    ResolvePython.exe scripts/wfrun.py resolve_render delivery-render --config c.toml --deliverable highlight
"""
import json
import os
import time

from . import config as wfconfig
from . import resolve_conn as RC


def start_own(p, jobs, log=print):
    """Start exactly these job IDs; restart any that stay 'Ready'. Returns {job: status}."""
    time.sleep(3)
    ok = p.StartRendering(jobs, isInteractiveMode=False)
    if not ok:
        time.sleep(5)
        ok = p.StartRendering(jobs, isInteractiveMode=False)
    while p.IsRenderingInProgress():
        time.sleep(1)
    left = [j for j in jobs if (p.GetRenderJobStatus(j) or {}).get("JobStatus") != "Complete"]
    if left:
        log("   %d job(s) stayed 'Ready': starting them again" % len(left))
        time.sleep(2)
        p.StartRendering(left, isInteractiveMode=False)
        while p.IsRenderingInProgress():
            time.sleep(1)
    return {j: p.GetRenderJobStatus(j) for j in jobs}


def _queue_ids(p):
    return [j["JobId"] for j in p.GetRenderJobList() or []]


def _restore_format(p):
    p.SetCurrentRenderFormatAndCodec("TIFF", "RGB8")


def audio_check(cfg, suffix, out_dir, name, log=print):
    """Audio-only render (mov, LPCM 24-bit 48 kHz, no video); the job is deleted afterwards."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    r.OpenPage("deliver")
    before = set(_queue_ids(p))
    os.makedirs(out_dir, exist_ok=True)
    codecs = p.GetRenderCodecs("mov") or {}
    vc = next((v for k, v in codecs.items() if "422" in k and not any(x in k for x in ("Proxy", "HQ", "LT"))), list(codecs.values())[0])
    p.SetCurrentRenderFormatAndCodec("mov", vc)
    p.SetRenderSettings({"SelectAllFrames": True, "TargetDir": os.path.abspath(out_dir), "CustomName": name, "ExportVideo": False,
                         "ExportAudio": True, "AudioCodec": "lpcm", "AudioBitDepth": 24, "AudioSampleRate": 48000})
    t_start = time.time()
    j = p.AddRenderJob()
    st = start_own(p, [j], log)
    p.DeleteRenderJob(j)
    p.SetRenderSettings({"ExportVideo": True, "ExportAudio": True})   # an audio-only setting once left a later render without picture
    _restore_format(p)
    r.OpenPage("edit")
    after = set(_queue_ids(p))
    assert after == before, "render queue changed: %s" % (after ^ before)
    f = os.path.join(out_dir, name + ".mov")
    fresh = os.path.exists(f) and os.path.getmtime(f) > t_start
    log("audio render %s: %s, fresh file: %s" % (name, st[j].get("JobStatus"), fresh))
    return f if fresh else None


def frames(cfg, suffix, out_dir, frame_list, log=print):
    """1-frame TIFF renders (the still export only grabs V1, so composites are checked this way)."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    r.OpenPage("deliver")
    st = tl.GetStartFrame()
    os.makedirs(out_dir, exist_ok=True)
    p.SetCurrentRenderFormatAndCodec("TIFF", "RGB8")
    jobs = []
    t_start = time.time()
    for f in frame_list:
        p.SetRenderSettings({"SelectAllFrames": False, "MarkIn": st + f, "MarkOut": st + f, "TargetDir": os.path.abspath(out_dir),
                             "CustomName": "f%06d" % f, "ExportVideo": True, "ExportAudio": False})
        jobs.append(p.AddRenderJob())
    start_own(p, jobs, log)
    for j in jobs:
        p.DeleteRenderJob(j)
    r.OpenPage("edit")
    got = [f for f in os.listdir(out_dir) if os.path.getmtime(os.path.join(out_dir, f)) > t_start]
    log("frames: asked %d, fresh files %d" % (len(frame_list), len(got)))
    return sorted(got)


def segments(cfg, suffix, out_dir, specs, log=print):
    """Short picture+sound H.264 segments for viewing checks; specs: [(name, in_frame, out_frame)]."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    os.makedirs(out_dir, exist_ok=True)
    r.OpenPage("deliver")
    p.SetRenderSettings({"ExportVideo": True, "ExportAudio": True})
    codecs = p.GetRenderCodecs("mp4") or {}
    vc = "H264_NVIDIA" if "H264_NVIDIA" in codecs.values() else "H264"
    p.SetCurrentRenderFormatAndCodec("mp4", vc)
    jobs = []
    for name, a, b in specs:
        p.SetRenderSettings({"SelectAllFrames": False, "MarkIn": st + int(a), "MarkOut": st + int(b) - 1, "TargetDir": os.path.abspath(out_dir),
                             "CustomName": name, "ExportVideo": True, "ExportAudio": True, "AudioCodec": "aac", "AudioSampleRate": 48000})
        jobs.append(p.AddRenderJob())
    start_own(p, jobs, log)
    for j in jobs:
        p.DeleteRenderJob(j)
    _restore_format(p)
    r.OpenPage("edit")
    return [os.path.join(out_dir, n + ".mp4") for n, a, b in specs]


# ---------------------------------------------------------------- delivery
CODEC = {"h265": "H265", "h264": "H264"}
TEST_SUFFIX = " - test"


def _output_name(cfg, d, test=False):
    return (d["output_name"] or "%s - %s" % (d["key"], cfg["wedding"]["date"])) + (TEST_SUFFIX if test else "")


def delivery_jobs(p, cfg, test=False):
    """(job, deliverable) for each queued delivery job. Test jobs (name + TEST_SUFFIX) and real jobs never match
    each other, so a test setup can't delete the real jobs and a leftover test job is never taken for a real one."""
    names = {_output_name(cfg, d, test): d for d in cfg["deliverables"]}
    out = []
    for j in p.GetRenderJobList() or []:
        stem = os.path.splitext(j.get("OutputFilename") or "")[0]
        if not test and stem.endswith(TEST_SUFFIX):
            continue
        for n, d in names.items():
            if stem.startswith(n):
                out.append((j, d))
    return out


def _delivery_format(p, cfg):
    """Set the delivery container and codec (the NVIDIA encoder when present). Returns (ok, codec)."""
    D = cfg["delivery"]
    codecs = p.GetRenderCodecs(D["container"]) or {}
    want = CODEC.get(D["codec"], "H265")
    vc = want + "_NVIDIA" if (want + "_NVIDIA") in codecs.values() else want
    return p.SetCurrentRenderFormatAndCodec(D["container"], vc), vc


def delivery_settings(cfg, d, st, en, test=False):
    """The full render settings of one deliverable's job, shared by setup and range reset so a recreated job
    can't inherit leftovers (format, size, rate, audio) from whatever was rendered last. st/en: the timeline's
    start and (exclusive) end frame. A test job covers 10 s from a third of the way in."""
    D, R = cfg["delivery"], cfg["resolve"]
    fps = R["timeline_fps"]
    s = {"TargetDir": wfconfig.work_path(cfg, D["output_dir"], "_test") if test else wfconfig.work_path(cfg, D["output_dir"]),
         "CustomName": _output_name(cfg, d, test), "ExportVideo": True, "ExportAudio": True,
         "FormatWidth": R["width"], "FormatHeight": R["height"], "FrameRate": float(fps),
         "EncodingProfile": "Main", "NetworkOptimization": True, "AudioCodec": D["audio_codec"], "AudioBitDepth": 16,
         "AudioSampleRate": R["audio_sample_rate"]}
    if test:
        t0 = (en - st) // 3
        s.update({"SelectAllFrames": False, "MarkIn": st + t0, "MarkOut": st + t0 + int(10 * fps) - 1})
    else:
        s["SelectAllFrames"] = True
    return s


def _add_delivery_job(p, cfg, d, test, log):
    tl = RC.timeline(p, d["timeline"])
    ok_fmt, vc = _delivery_format(p, cfg)
    s = delivery_settings(cfg, d, tl.GetStartFrame(), tl.GetEndFrame(), test)
    os.makedirs(s["TargetDir"], exist_ok=True)
    ok_set = p.SetRenderSettings(s)
    j = p.AddRenderJob()
    log("%s%s: format %s (%s), settings %s, job %s" % (d["key"], " (test)" if test else "", ok_fmt, vc, ok_set, j))
    return j


def delivery_setup(cfg, test=False, log=print):
    """Add one job per deliverable (replacing earlier ones of the same name). Does NOT start them.
    test=True: separate 10 s test jobs (own names, own folder) are rendered and deleted; real jobs are untouched."""
    r, pm, p = RC.connect(cfg)
    r.OpenPage("deliver")
    for j, d in delivery_jobs(p, cfg, test):
        p.DeleteRenderJob(j["JobId"])
    jobs = [_add_delivery_job(p, cfg, d, test, log) for d in cfg["deliverables"]]
    if test:
        start_own(p, jobs, log)
        for j in jobs:
            p.DeleteRenderJob(j)
    r.OpenPage("edit")
    RC.save(pm)
    return jobs


def delivery_check(cfg, log=print):
    """Each delivery job's range against its timeline's current length (a pinned old range cuts the end off)."""
    r, pm, p = RC.connect(cfg)
    rep = []
    for j, d in delivery_jobs(p, cfg):
        tl = RC.timeline(p, d["timeline"], make_current=False)
        st, en = tl.GetStartFrame(), tl.GetEndFrame()
        mi, mo = int(j.get("MarkIn", st)), int(j.get("MarkOut", en - 1))
        ok = mi == st and mo >= en - 1
        rep.append({"deliverable": d["key"], "job": j["JobId"], "mark_in": mi, "mark_out": mo, "timeline": [st, en - 1], "full_range": ok})
        log("%s: job range %d-%d, timeline %d-%d -> %s" % (d["key"], mi, mo, st, en - 1, "OK" if ok else "PINNED TO AN OLD RANGE"))
    return rep


def delivery_reset_range(cfg, key, log=print):
    """Recreate one delivery job over the full timeline (run only with the user's OK)."""
    r, pm, p = RC.connect(cfg)
    d = wfconfig.deliverable(cfg, key)
    for j, dd in delivery_jobs(p, cfg):
        if dd["key"] == key:
            p.DeleteRenderJob(j["JobId"])
    r.OpenPage("deliver")
    j = _add_delivery_job(p, cfg, d, False, log)     # the same full settings as delivery-setup
    r.OpenPage("edit")
    RC.save(pm)
    log("%s: job %s recreated over the full timeline" % (key, j))
    return j


def delivery_render(cfg, keys, log=print):
    """Render the named deliverables' own jobs (only when the user asks). Old output files are removed first so
    Resolve doesn't write a renamed copy; returns the start time to pass to QC (--newer-than)."""
    r, pm, p = RC.connect(cfg)
    if not all(x["full_range"] for x in delivery_check(cfg, log) if x["deliverable"] in keys):
        raise RC.ResolveError("a delivery job is pinned to an old range: reset it first (with the user's OK)")
    jobs = [(j, d) for j, d in delivery_jobs(p, cfg) if d["key"] in keys]
    if len(jobs) != len(keys):
        raise RC.ResolveError("expected one job per deliverable, found %s" % [d["key"] for j, d in jobs])
    for j, d in jobs:
        f = os.path.join(j["TargetDir"], j["OutputFilename"])
        if os.path.exists(f):
            os.remove(f)
            log("removed old %s" % j["OutputFilename"])
    r.OpenPage("deliver")
    t0 = time.strftime("%Y-%m-%dT%H:%M:%S")
    st = start_own(p, [j["JobId"] for j, d in jobs], log)
    r.OpenPage("edit")
    log(json.dumps({k: v.get("JobStatus") for k, v in st.items()}))
    return t0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Render jobs started by their own IDs only")
    ap.add_argument("action", choices=["audio", "frames", "segment", "delivery-setup", "delivery-check", "delivery-reset-range", "delivery-render"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--timeline")
    ap.add_argument("--out")
    ap.add_argument("--name", default="audio_check")
    ap.add_argument("--frames")
    ap.add_argument("--seg", action="append", default=[])
    ap.add_argument("--deliverable", action="append", default=[])
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "audio":
        print(audio_check(cfg, a.timeline, a.out, a.name))
    elif a.action == "frames":
        print(frames(cfg, a.timeline, a.out, [int(x) for x in a.frames.split(",")]))
    elif a.action == "segment":
        print(segments(cfg, a.timeline, a.out, [(s.split(":")[0], int(s.split(":")[1]), int(s.split(":")[2])) for s in a.seg]))
    elif a.action == "delivery-setup":
        delivery_setup(cfg, a.test)
    elif a.action == "delivery-check":
        delivery_check(cfg)
    elif a.action == "delivery-reset-range":
        for k in a.deliverable:
            delivery_reset_range(cfg, k)
    else:
        print("started", delivery_render(cfg, a.deliverable))
