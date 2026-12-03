"""Render jobs, started ONLY by their own job IDs. Standard library only (ResolvePython).
Ported from the source wedding's render scripts (proven there); untested here until the throwaway-project test.

Rules (references/api-quirks.md section 11):
- never StartRendering() without job IDs: it renders the whole queue;
- wait a few seconds after AddRenderJob; a job can stay "Ready": restart only those, then check the file;
- delete your own check jobs afterwards; leave the queue as it was; check outputs' timestamps before measuring;
- delivery jobs carry MarkIn/MarkOut: after a length change they must be reset to the full timeline (with OK);
- every wait has a limit (--timeout; checks default 30 min) and a job that ends other than Complete raises;
- afterwards the render format is put back and the range set to the whole timeline (no getter exists for the rest);
- a run killed mid-render (shell timeout) leaves changes/render_pending.json; the next render action finishes its
  clean-up by job ID. Run renders in the background (they outlast the shell's time limit).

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


CHECK_TIMEOUT_S = 1800                # check renders; deliveries wait without a limit unless --timeout is given


SETTLE = 5                            # polls allowed for a render to show as started before trusting "not busy"
DONE = ("Complete", "Failed", "Cancelled")


def _wait(p, jobs, timeout, log, waited=0):
    """Wait while Resolve renders, logging progress every 30 s. Busy = IsRenderingInProgress() OR one of our jobs
    reports 'Rendering' (right after StartRendering the first can still read False). A job still 'Ready' gets a
    few polls to start. Sleeps are counted (not the clock), so the wait can be tested. On timeout: stop the render
    only if one of OUR jobs is the one rendering, then raise."""
    last, settle = waited, SETTLE
    while True:
        st = {j: (p.GetRenderJobStatus(j) or {}).get("JobStatus") for j in jobs}
        busy = p.IsRenderingInProgress() or "Rendering" in st.values()
        if not busy:
            if settle <= 0 or all(x in DONE for x in st.values()):
                return waited
            settle -= 1
        if timeout is not None and waited >= timeout:
            ours = [j for j in jobs if st[j] == "Rendering"]
            if ours:
                p.StopRendering()
            raise RC.ResolveError("render not finished after %d s: %s" % (
                waited, "our jobs %s stopped" % ours if ours else "the render in progress is not one of ours, left alone"))
        time.sleep(1)
        waited += 1
        if waited - last >= 30:
            last = waited
            log("   rendering, %d s: %s" % (waited, ", ".join(
                "%s %s%%" % (j, (p.GetRenderJobStatus(j) or {}).get("CompletionPercentage", "?")) for j in jobs)))


def _safely(log, *steps):
    """Run every clean-up step even if one fails (one failure must not skip the rest). True if all succeeded."""
    ok = True
    for step in steps:
        try:
            step()
        except Exception as e:
            ok = False
            log("   WARNING: clean-up step failed: %s: %s" % (type(e).__name__, e))
    return ok


def start_own(p, jobs, log=print, timeout=None):
    """Start exactly these job IDs; restart any that stay 'Ready' once. Returns {job: status}; raises if Resolve
    refuses to start them, on timeout, or if any job ends other than 'Complete' (with Resolve's error text)."""
    time.sleep(3)
    if not p.StartRendering(jobs, isInteractiveMode=False):
        time.sleep(5)
        if not p.StartRendering(jobs, isInteractiveMode=False):
            raise RC.ResolveError("Resolve refused to start render jobs %s (twice)" % jobs)
    waited = _wait(p, jobs, timeout, log)
    left = [j for j in jobs if (p.GetRenderJobStatus(j) or {}).get("JobStatus") != "Complete"]
    if left:
        log("   %d job(s) not complete (%s): starting them again" % (
            len(left), [(p.GetRenderJobStatus(j) or {}).get("JobStatus") for j in left]))
        time.sleep(2)
        p.StartRendering(left, isInteractiveMode=False)
        _wait(p, jobs, timeout, log, waited)
    st = {j: p.GetRenderJobStatus(j) or {} for j in jobs}
    bad = {j: "%s %s" % (s.get("JobStatus"), s.get("Error") or "") for j, s in st.items() if s.get("JobStatus") != "Complete"}
    if bad:
        raise RC.ResolveError("render jobs did not complete: %s" % bad)
    return st


def _queue_ids(p):
    return [j["JobId"] for j in p.GetRenderJobList() or []]


# A render left running when this process is killed (a shell timeout) skips every `finally`. Before starting,
# the jobs to delete, the render format to restore and any renamed deliverables are written here; the next render
# action finishes the clean-up. Clean-up goes by job ID only, never by name.
def _pending_path(cfg):
    return os.path.join(wfconfig.backup_dir(cfg, "changes"), "render_pending.json")


def _write_pending(cfg, delete_jobs, fmt, deliveries=()):
    pp = _pending_path(cfg)
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    with open(pp, "w", encoding="utf-8") as f:
        json.dump({"delete_jobs": list(delete_jobs), "format": fmt, "deliveries": list(deliveries),
                   "time": time.strftime("%Y-%m-%dT%H:%M:%S")}, f, ensure_ascii=False, indent=1)


def _clear_pending(cfg):
    pp = _pending_path(cfg)
    if os.path.exists(pp):
        os.remove(pp)


def _capture(p):
    """The current render format and codec, to put back afterwards (the API has no render-settings getter)."""
    fc = p.GetCurrentRenderFormatAndCodec() or {}
    return {"format": fc.get("format"), "codec": fc.get("codec")}


def _restore(p, fmt):
    """Whole-timeline range, picture and sound on, and the format/codec that was selected before."""
    p.SetRenderSettings({"SelectAllFrames": True, "ExportVideo": True, "ExportAudio": True})
    if fmt and fmt.get("format") and fmt.get("codec"):
        p.SetCurrentRenderFormatAndCodec(fmt["format"], fmt["codec"])


def _put_back(deliveries, log):
    """A delivery render that failed: remove its partial file and put the previous version back. A file still
    locked (Resolve writing, a player open) is reported and left for `recover`. True if every file was done."""
    ok = True
    for m in deliveries:
        try:
            if os.path.exists(m["file"]):
                os.remove(m["file"])
            if m.get("prev") and os.path.exists(m["prev"]):
                os.rename(m["prev"], m["file"])
                log("   previous %s put back" % os.path.basename(m["file"]))
        except OSError as e:
            ok = False
            log("   WARNING: could not put back %s (%s): the next render action retries" % (os.path.basename(m["file"]), e))
    return ok


def _cleanup(cfg, p, jobs, fmt, log):
    _safely(log, *[lambda j=j: p.DeleteRenderJob(j) for j in jobs])
    _safely(log, lambda: _restore(p, fmt))
    left = [j for j in jobs if j in _queue_ids(p)]
    if left:
        log("   WARNING: jobs %s could not be deleted; the next render action retries" % left)
    else:
        _clear_pending(cfg)


def recover(cfg, p, log=print):
    """Finish the clean-up of a render run that was killed. Refuses while that render is still going."""
    pp = _pending_path(cfg)
    if not os.path.exists(pp):
        return
    with open(pp, encoding="utf-8") as f:
        P = json.load(f)
    ids = list(P["delete_jobs"]) + [m["job"] for m in P["deliveries"]]
    queued = set(_queue_ids(p))
    status = {j: (p.GetRenderJobStatus(j) or {}).get("JobStatus") for j in ids if j in queued}
    if "Rendering" in status.values():
        raise RC.ResolveError("a render started by an earlier run (%s) is still going: wait for it to finish, then "
                              "re-run. Nothing was changed." % P["time"])
    log("finishing the clean-up of an interrupted render run (%s)" % P["time"])
    for j in P["delete_jobs"]:
        if j in queued:
            p.DeleteRenderJob(j)
            log("   deleted leftover check job %s" % j)
    done = True
    for m in P["deliveries"]:
        prev = "kept as %s" % os.path.basename(m["prev"]) if m.get("prev") else "none"
        if status.get(m["job"]) == "Complete" and os.path.exists(m["file"]):
            log("   %s finished rendering; previous version %s" % (os.path.basename(m["file"]), prev))
        elif m["job"] not in queued and os.path.exists(m["file"]):
            log("   %s exists but its job is gone from the queue, so whether it finished is unknown: both kept "
                "(previous version %s). Check it with qc before using it." % (os.path.basename(m["file"]), prev))
        else:
            done = _put_back([m], log) and done
    _restore(p, P["format"])
    if done:
        _clear_pending(cfg)


def audio_check(cfg, suffix, out_dir, name, log=print, timeout=CHECK_TIMEOUT_S):
    """Audio-only render (mov, LPCM 24-bit 48 kHz, no video); the job is deleted afterwards."""
    r, pm, p = RC.connect(cfg)
    recover(cfg, p, log)
    tl = RC.timeline(p, suffix)
    r.OpenPage("deliver")
    before = set(_queue_ids(p))
    fmt = _capture(p)
    os.makedirs(out_dir, exist_ok=True)
    codecs = p.GetRenderCodecs("mov") or {}
    vc = next((v for k, v in codecs.items() if "422" in k and not any(x in k for x in ("Proxy", "HQ", "LT"))), list(codecs.values())[0])
    p.SetCurrentRenderFormatAndCodec("mov", vc)
    p.SetRenderSettings({"SelectAllFrames": True, "TargetDir": os.path.abspath(out_dir), "CustomName": name, "ExportVideo": False,
                         "ExportAudio": True, "AudioCodec": "lpcm", "AudioBitDepth": 24, "AudioSampleRate": 48000})
    t_start = time.time()
    j = p.AddRenderJob()
    _write_pending(cfg, [j], fmt)
    try:
        st = start_own(p, [j], log, timeout)
    finally:
        _cleanup(cfg, p, [j], fmt, log)   # an audio-only setting once left a later render without picture
        _safely(log, lambda: r.OpenPage("edit"))
    after = set(_queue_ids(p))
    if after != before:
        raise RC.ResolveError("render queue changed: %s" % (after ^ before))
    f = os.path.join(out_dir, name + ".mov")
    fresh = os.path.exists(f) and os.path.getmtime(f) >= t_start - 1
    log("audio render %s: %s, fresh file: %s" % (name, st[j].get("JobStatus"), fresh))
    return f if fresh else None


def frames(cfg, suffix, out_dir, frame_list, log=print, timeout=CHECK_TIMEOUT_S):
    """1-frame TIFF renders (the still export only grabs V1, so composites are checked this way)."""
    r, pm, p = RC.connect(cfg)
    recover(cfg, p, log)
    tl = RC.timeline(p, suffix)
    r.OpenPage("deliver")
    st = tl.GetStartFrame()
    fmt = _capture(p)
    os.makedirs(out_dir, exist_ok=True)
    p.SetCurrentRenderFormatAndCodec("TIFF", "RGB8")
    jobs = []
    t_start = time.time()
    try:
        for f in frame_list:
            p.SetRenderSettings({"SelectAllFrames": False, "MarkIn": st + f, "MarkOut": st + f, "TargetDir": os.path.abspath(out_dir),
                                 "CustomName": "f%06d" % f, "ExportVideo": True, "ExportAudio": False})
            jobs.append(p.AddRenderJob())
        _write_pending(cfg, jobs, fmt)
        start_own(p, jobs, log, timeout)
    finally:
        _cleanup(cfg, p, jobs, fmt, log)  # the 1-frame range and the TIFF format don't stay behind
        _safely(log, lambda: r.OpenPage("edit"))
    want = {"f%06d" % f for f in frame_list}
    got = [f for f in os.listdir(out_dir) if os.path.splitext(f)[0] in want
           and os.path.getmtime(os.path.join(out_dir, f)) >= t_start - 1]   # file clocks can lag time.time() a little
    log("frames: asked %d, fresh files %d" % (len(frame_list), len(got)))
    return sorted(got)


def segments(cfg, suffix, out_dir, specs, log=print, timeout=CHECK_TIMEOUT_S):
    """Short picture+sound H.264 segments for viewing checks; specs: [(name, in_frame, out_frame)]."""
    r, pm, p = RC.connect(cfg)
    recover(cfg, p, log)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    os.makedirs(out_dir, exist_ok=True)
    r.OpenPage("deliver")
    fmt = _capture(p)
    p.SetRenderSettings({"ExportVideo": True, "ExportAudio": True})
    codecs = p.GetRenderCodecs("mp4") or {}
    vc = "H264_NVIDIA" if "H264_NVIDIA" in codecs.values() else "H264"
    p.SetCurrentRenderFormatAndCodec("mp4", vc)
    jobs = []
    try:
        for name, a, b in specs:
            p.SetRenderSettings({"SelectAllFrames": False, "MarkIn": st + int(a), "MarkOut": st + int(b) - 1, "TargetDir": os.path.abspath(out_dir),
                                 "CustomName": name, "ExportVideo": True, "ExportAudio": True, "AudioCodec": "aac", "AudioSampleRate": 48000})
            jobs.append(p.AddRenderJob())
        _write_pending(cfg, jobs, fmt)
        start_own(p, jobs, log, timeout)
    finally:
        _cleanup(cfg, p, jobs, fmt, log)
        _safely(log, lambda: r.OpenPage("edit"))
    return [os.path.join(out_dir, n + ".mp4") for n, a, b in specs]


# ---------------------------------------------------------------- delivery
CODEC = {"h265": "H265", "h264": "H264"}
TEST_SUFFIX = " - test"


def _output_name(cfg, d, test=False):
    return (d["output_name"] or "%s - %s" % (d["key"], cfg["wedding"]["date"])) + (TEST_SUFFIX if test else "")


def delivery_jobs(p, cfg, test=False):
    """(job, deliverable) for each queued delivery job. Test jobs (name + TEST_SUFFIX) and real jobs never match
    each other, so a test setup can't delete the real jobs and a leftover test job is never taken for a real one.
    Names match exactly: a job of the user's whose name merely starts with a deliverable's name is not ours."""
    names = {_output_name(cfg, d, test): d for d in cfg["deliverables"]}
    out = []
    for j in p.GetRenderJobList() or []:
        stem = os.path.splitext(j.get("OutputFilename") or "")[0]
        if stem in names:
            out.append((j, names[stem]))
    return out


def require_supported_delivery_codec(cfg):
    codec = cfg["delivery"]["codec"]
    if codec not in CODEC:
        raise RC.ResolveError("delivery.codec %r is not set up by this script (it knows %s): it would have rendered "
                              "H.265 instead. Create that delivery job by hand, or change the config. Nothing was "
                              "changed." % (codec, sorted(CODEC)))


def unapplied_delivery_settings(cfg):
    delivery = cfg["delivery"]
    notes = []
    if delivery["bitrate"] != "auto":
        notes.append("delivery.bitrate %s is not set by this script (the API rejected a bitrate for H.265; untried for "
                     "H.264): restrict it by hand on the Deliver page (manual-steps.md). `qc file` checks the rendered "
                     "file against it." % delivery["bitrate"])
    if delivery["audio_codec"] == "aac":
        notes.append("delivery.audio_bitrate_kbps %d is not set by this script: the job keeps Resolve's own AAC rate "
                     "unless it is set by hand (manual-steps.md). `qc file` checks the rendered file against it."
                     % delivery["audio_bitrate_kbps"])
    if delivery["letterbox"]:
        notes.append("delivery.letterbox is on, but this script adds no bars: add them by hand before rendering.")
    return notes


def _delivery_format(p, cfg):
    """Set the delivery container and codec (the NVIDIA encoder when present). Returns (ok, codec)."""
    D = cfg["delivery"]
    codecs = p.GetRenderCodecs(D["container"]) or {}
    want = CODEC[D["codec"]]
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


def delivery_setup(cfg, test=False, log=print, timeout=CHECK_TIMEOUT_S):
    """Add one job per deliverable (replacing earlier ones of the same name). Does NOT start them.
    test=True: separate 10 s test jobs (own names, own folder) are rendered and deleted; real jobs are untouched."""
    require_supported_delivery_codec(cfg)
    r, pm, p = RC.connect(cfg)
    r.OpenPage("deliver")
    for j, d in delivery_jobs(p, cfg, test):
        p.DeleteRenderJob(j["JobId"])
    if test:
        recover(cfg, p, log)
    fmt = _capture(p)
    jobs = []
    try:
        jobs = [_add_delivery_job(p, cfg, d, test, log) for d in cfg["deliverables"]]
        if test:
            _write_pending(cfg, jobs, fmt)
            start_own(p, jobs, log, timeout)
    finally:
        if test:
            _cleanup(cfg, p, jobs, fmt, log)
        else:
            _restore(p, fmt)
        r.OpenPage("edit")
    RC.save(pm)
    for note in unapplied_delivery_settings(cfg):
        log("NOTE: " + note)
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
    require_supported_delivery_codec(cfg)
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
    for note in unapplied_delivery_settings(cfg):
        log("NOTE: " + note)
    return j


def delivery_render(cfg, keys, log=print, timeout=None):
    """Render the named deliverables' own jobs (only when the user asks). An existing output file is first renamed
    <name>.prev<ext> (Resolve would otherwise write a renamed copy). If the render fails, times out or leaves no
    file, the partial file is removed and the previous version put back; on success the previous version is kept
    for the user to delete after checking the new one. Returns the start time to pass to QC (--newer-than)."""
    r, pm, p = RC.connect(cfg)
    recover(cfg, p, log)
    if not all(x["full_range"] for x in delivery_check(cfg, log) if x["deliverable"] in keys):
        raise RC.ResolveError("a delivery job is pinned to an old range: reset it first (with the user's OK)")
    jobs = [(j, d) for j, d in delivery_jobs(p, cfg) if d["key"] in keys]
    if sorted(d["key"] for j, d in jobs) != sorted(set(keys)):
        raise RC.ResolveError("expected one job per deliverable, found %s" % [d["key"] for j, d in jobs])
    fmt = _capture(p)
    moved = []
    try:
        for j, d in jobs:
            f = os.path.join(j["TargetDir"], j["OutputFilename"])
            prev = None
            if os.path.exists(f):
                stem, ext = os.path.splitext(f)
                prev = wfconfig.free_path(stem + ".prev" + ext)
                os.rename(f, prev)
                log("old %s kept as %s until the new one renders" % (j["OutputFilename"], os.path.basename(prev)))
            moved.append({"job": j["JobId"], "file": f, "prev": prev})
    except OSError as e:
        for m in moved:                                   # nothing renders: every old file goes back
            if m["prev"]:
                os.rename(m["prev"], m["file"])
        raise RC.ResolveError("could not set the old deliverable aside (open in a player?): %s. Nothing was "
                              "changed." % e)
    _write_pending(cfg, [], fmt, moved)
    r.OpenPage("deliver")
    t0 = time.strftime("%Y-%m-%dT%H:%M:%S")
    ok = False
    try:
        st = start_own(p, [m["job"] for m in moved], log, timeout)
        missing = [os.path.basename(m["file"]) for m in moved if not os.path.exists(m["file"])]
        if missing:
            raise RC.ResolveError("render reported Complete but wrote no file: %s" % missing)
        ok = True
    finally:
        back = ok or _put_back(moved, log)
        _safely(log, lambda: _restore(p, fmt), lambda: r.OpenPage("edit"))
        if back:
            _clear_pending(cfg)
    log(json.dumps({k: v.get("JobStatus") for k, v in st.items()}))
    for m in moved:
        if m["prev"]:
            log("previous version kept as %s: delete it after the user has checked the new file" % m["prev"])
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
    ap.add_argument("--timeout", type=float, help="seconds before our render is stopped (checks: %d; delivery: none)" % CHECK_TIMEOUT_S)
    a = ap.parse_args(argv)
    t = {} if a.timeout is None else {"timeout": a.timeout}
    cfg = wfconfig.load(a.config)
    if a.action == "audio":
        print(audio_check(cfg, a.timeline, a.out, a.name, **t))
    elif a.action == "frames":
        print(frames(cfg, a.timeline, a.out, [int(x) for x in a.frames.split(",")], **t))
    elif a.action == "segment":
        print(segments(cfg, a.timeline, a.out, [(s.split(":")[0], int(s.split(":")[1]), int(s.split(":")[2])) for s in a.seg], **t))
    elif a.action == "delivery-setup":
        delivery_setup(cfg, a.test, **t)
    elif a.action == "delivery-check":
        delivery_check(cfg)
    elif a.action == "delivery-reset-range":
        for k in a.deliverable:
            delivery_reset_range(cfg, k)
    else:
        print("started", delivery_render(cfg, a.deliverable, **t))
