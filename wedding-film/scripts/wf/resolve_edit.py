"""Edit operations on live timelines: stabilization off by replacement, roll-edit plans, picture fades as
dissolves, beat markers on song clips. Standard library only (ResolvePython).
Methods proven on the source wedding (removal tested on copies there); this code is untested here until the
throwaway-project test. Every action takes apply|undo and saves what it changes next to the backup.

stab-off   replace every stabilized-looking item (or a listed set) without Stabilize(), keeping source range,
           speed, Inspector values, colour, markers. The API can't read the stabilization switch, so the list
           (--items) comes from a snapshot diff or an earlier stabilize log; --all takes every V1/V2 item with
           source media when all stabilization must go. undo cannot tell which --all items were stabilized, so
           it leaves them unstabilized and lists them. Items with an odd 50p in-point and their
           own camera sound are listed: re-check lip sync. Each apply run keeps its own undo log in
           <backup>/changes/ (never written over); a second apply skips items already replaced. undo reverts the
           newest run; an older run with --log <file>.
recut      apply a beat re-cut plan from wf.cutsync (roll edits with SetLeftOffset/SetRightOffset trims). A move
           that fails half-way is put back; each run logs the moves that held, and undo reverses that log.
fade       a Cross Dissolve to/from black at a shot edge against a gap (SetFades on video is NOT saved). A
           transition already at that edge is never replaced; undo removes only our own, unchanged dissolve.
markers    bar and section markers on the song clips from grid.json; only this skill's markers are replaced.

    ResolvePython.exe scripts/wfrun.py resolve_edit stab-off --config c.toml --timeline Highlight --items items.json apply
    ResolvePython.exe scripts/wfrun.py resolve_edit stab-off --config c.toml --timeline Highlight --all apply
    ResolvePython.exe scripts/wfrun.py resolve_edit stab-off --config c.toml --timeline Highlight undo [--log <file>]
    ResolvePython.exe scripts/wfrun.py resolve_edit recut    --config c.toml --timeline Highlight --plan plan.json apply
    ResolvePython.exe scripts/wfrun.py resolve_edit recut    --config c.toml --timeline Highlight undo [--log <file>]
    ResolvePython.exe scripts/wfrun.py resolve_edit fade     --config c.toml --timeline Highlight --at 101 --edge start --frames 62 apply|undo
    ResolvePython.exe scripts/wfrun.py resolve_edit markers  --config c.toml --timeline Highlight --grid grid.json apply|undo
"""
import hashlib
import json
import os

from . import config as wfconfig
from . import resolve_conn as RC
from . import resolve_items as RI


def stab_off(cfg, suffix, items_file, mode, log=print, log_file=None, every_item=False):
    """items_file: [{"track": 1, "start": frame, "name": clip}] (timeline frames relative to the start).
    every_item=True takes every V1/V2 item with source media instead of a file.
    apply skips items an earlier, not-undone run already replaced, and writes its own log (none if it replaced
    nothing). undo takes the newest log, or log_file; undo when that log is already undone does nothing."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    fps = cfg["resolve"]["timeline_fps"]
    logs = RI.change_logs(cfg, tl, "stab_off")
    if mode == "apply":
        if every_item:
            want = [{"track": track, "start": item.GetStart() - st, "name": item.GetName()}
                    for track in (1, 2) for item in RI.clips(tl, "video", track) if item.GetMediaPoolItem()]
        else:
            with open(items_file, encoding="utf-8") as f:
                want = json.load(f)
        earlier = set()
        for lp, undone in logs:
            if not undone:
                with open(lp, encoding="utf-8") as f:
                    earlier |= {(b["track"], b["start"], b["name"]) for b in json.load(f)}
        done, sync_check, skipped = [], [], 0
        try:
            for w in want:
                it = RI.find(tl, w["track"], w["start"], w.get("name"))
                if it is None:
                    log("  not found: %s" % w)
                    continue
                if (w["track"], w["start"], it.GetName()) in earlier:
                    skipped += 1       # the replacement sits where the original was, so find() matches it again
                    continue
                try:
                    new, before = RI.replace_video(p, tl, it, track=w["track"], fps=fps)
                except Exception as e:
                    raise RC.ResolveError("%s at frame %d on V%d: %s. It may have been deleted and not placed back: "
                                          "re-import it from the phase backup's .drt (stab-off undo can't restore it). "
                                          "The items replaced before it are in the undo log."
                                          % (w.get("name") or it.GetName(), w["start"], w["track"], e))
                after = RI.item_info(new, st, "video", w["track"])
                if after["src_start"] != before["src_start"]:
                    sync_check.append({"name": before["name"], "start": before["start"], "src_shift_frames": after["src_start"] - before["src_start"]})
                if every_item:
                    before["stabilization_unknown"] = True
                done.append(before)
        finally:
            lp = RI.new_change_log(cfg, tl, "stab_off", done) if done else None   # also when a replace failed midway
            if done:
                RC.save(pm)
        log("%s: %d items replaced without stabilization, %d already replaced by an earlier run (left alone); "
            "%d moved a native frame in the source (check lip sync if they carry sound): %s; undo log: %s"
            % (tl.GetName(), len(done), skipped, len(sync_check), sync_check, lp and os.path.basename(lp)))
        return
    if log_file:
        lp, undone = log_file, ".undone" in os.path.basename(log_file)
    elif logs:
        lp, undone = logs[-1]
    else:
        log("%s: no stab-off log: nothing to undo" % tl.GetName())
        return
    if undone:
        log("%s: %s is already undone: nothing changed. An earlier run: undo --log <its file>; logs: %s"
            % (tl.GetName(), os.path.basename(lp), [os.path.basename(x) for x, u in logs if not u]))
        return
    with open(lp, encoding="utf-8") as f:
        done = json.load(f)
    missing, state_unknown = [], []
    for b in done:
        if b.get("stabilization_unknown"):
            state_unknown.append(b["name"])
            continue
        it = RI.find(tl, b["track"], b["start"], b["name"])
        if it is None:
            missing.append(b["name"])
            continue
        new, _ = RI.replace_video(p, tl, it, track=b["track"], fps=fps)
        new.Stabilize()          # undo puts stabilization back (default settings, as before)
    RC.save(pm)
    lp2 = RI.mark_undone(lp)
    log("%s: %d items re-stabilized; %d not found where they were (moved since? restore from the backup): %s; log now %s"
        % (tl.GetName(), len(done) - len(missing) - len(state_unknown), len(missing), missing, os.path.basename(lp2)))
    if state_unknown:
        log("%s: %d items were replaced by an --all run, which cannot know whether they were stabilized: left "
            "without stabilization. Stabilize the ones that need it by hand, or restore the timeline from the phase "
            "backup's .drt: %s" % (tl.GetName(), len(state_unknown), state_unknown))


def _move(tl, st, cut, f, d, log):
    """One roll edit (V1) or one-sided trim (V2in/V2out) of d frames at timeline frame f. Checks the cut really
    landed at f + d; on any failure the item(s) are put back as they were. True if the move holds."""
    if cut == "V1":
        items = RI.clips(tl, "video", 1)
        a = next((it for it in items if it.GetEnd() - st == f), None)
        b = next((it for it in items if it.GetStart() - st == f), None)
        if not (a and b):
            log("  cut at %d not found" % f)
            return False
        ar, bl = a.GetRightOffset(), b.GetLeftOffset()
        # shrink first, then grow, so the two never overlap
        steps = ([lambda: b.SetLeftOffset(bl + d), lambda: a.SetRightOffset(ar - d)] if d > 0 else
                 [lambda: a.SetRightOffset(ar - d), lambda: b.SetLeftOffset(bl + d)])
        back = ([lambda: b.SetLeftOffset(bl), lambda: a.SetRightOffset(ar)] if d > 0 else
                [lambda: a.SetRightOffset(ar), lambda: b.SetLeftOffset(bl)])
        done = 0
        for step in steps:
            if not step():
                break
            done += 1
        if done == 2 and a.GetEnd() - st == f + d and b.GetStart() - st == f + d:
            return True
        for undo in reversed(back[:done]):
            undo()                                            # last change first, so the two never overlap
        bad = a.GetEnd() - st != f or b.GetStart() - st != f
        log("  move at %d by %+d failed%s" % (f, d, ": AND COULD NOT BE PUT BACK, check this cut" if bad else " (put back)"))
        return False
    items = RI.clips(tl, "video", 2)
    if cut == "V2in":
        it = next((x for x in items if x.GetStart() - st == f), None)
        if it is None:
            log("  V2 start at %d not found" % f)
            return False
        lo = it.GetLeftOffset()
        if it.SetLeftOffset(lo + d) and it.GetStart() - st == f + d:
            return True
        it.SetLeftOffset(lo)
    else:
        it = next((x for x in items if x.GetEnd() - st == f), None)
        if it is None:
            log("  V2 end at %d not found" % f)
            return False
        ro = it.GetRightOffset()
        if it.SetRightOffset(ro - d) and it.GetEnd() - st == f + d:
            return True
        it.SetRightOffset(ro)
    log("  move %s at %d by %+d failed (put back)" % (cut, f, d))
    return False


def plan_moves_id(moves):
    return hashlib.sha256(json.dumps(moves, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def recut(cfg, suffix, plan_file, mode, log=print, log_file=None):
    """Roll edits from a wf.cutsync plan: for a V1 cut at frame f moved by d, the outgoing shot's end and the
    incoming shot's start both move by d (trims, no ripple). V2 edges move one-sided. A move that fails half-way
    is put back. apply logs the moves that held (one log per run); a second apply of the same plan does nothing
    (the same moves, whatever the file is called or wherever it sits);
    undo reverses the newest run's logged moves (an older run with --log)."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    if mode == "apply":
        plan_path = os.path.abspath(plan_file)
        with open(plan_file, encoding="utf-8") as f:
            moves = json.load(f)["moves"]
        moves_id = plan_moves_id(moves)
        for lp, undone in RI.change_logs(cfg, tl, "recut"):
            if undone:
                continue
            earlier_run = RI.read_log(lp)
            same_moves = (earlier_run["moves_id"] == moves_id if earlier_run.get("moves_id")
                          else earlier_run["plan"] == plan_path)
            if same_moves:
                log("%s: plan already applied (%s): nothing changed. undo first to apply it again."
                    % (tl.GetName(), os.path.basename(lp)))
                return
            if earlier_run["plan"] == plan_path:
                log("%s: NOTE: %s was applied before with other moves (%s) and is not undone: this run goes on top "
                    "of it" % (tl.GetName(), os.path.basename(plan_file), os.path.basename(lp)))
        done = []
        try:
            for m in moves:
                if _move(tl, st, m["cut"], m["frame"], m["d"], log):
                    done.append(m)
        finally:
            lp = (RI.new_change_log(cfg, tl, "recut", {"plan": plan_path, "moves_id": moves_id, "moves": done})
                  if done else None)
            RC.save(pm)
        log("%s: %d/%d moves applied; undo log %s" % (tl.GetName(), len(done), len(moves), lp and os.path.basename(lp)))
        return
    lp, undone = RI.log_to_undo(cfg, tl, "recut", log_file)
    if lp is None or undone:
        log("%s: nothing to undo (%s)" % (tl.GetName(), "no recut log" if lp is None else os.path.basename(lp) + " already undone"))
        return
    moves = RI.read_log(lp)["moves"]
    ok = sum(_move(tl, st, m["cut"], m["frame"] + m["d"], -m["d"], log) for m in reversed(moves))
    RC.save(pm)
    RI.mark_undone(lp)
    log("%s: %d/%d moves undone" % (tl.GetName(), ok, len(moves)))


def fade(cfg, suffix, at_frame, edge, frames, mode, track=1, log=print):
    """A dissolve to/from black at one shot edge. Only a dissolve this skill logged is ever removed: a transition
    already at that edge is left alone (apply refuses), and undo removes ours only while it is unchanged."""
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    st = tl.GetStartFrame()
    what = "fade_V%d_%d_%s" % (track, at_frame, edge)
    there = [(t, a, b) for t, a, b in RI.transitions_on(tl, track) if (a == at_frame if edge == "start" else b == at_frame)]
    lp, undone = RI.log_to_undo(cfg, tl, what)
    ours = RI.read_log(lp) if lp and not undone else None
    if mode == "apply":
        if there:
            t, a, b = there[0]
            if ours and b - a == ours["frames"] == frames:
                log("%s: our %d-frame dissolve is already at %d: nothing changed" % (tl.GetName(), frames, at_frame))
                return
            raise RC.ResolveError("a %d-frame transition is already at the %s of the shot at %d%s: nothing changed. %s"
                                  % (b - a, edge, at_frame, " (ours, %d frames)" % ours["frames"] if ours else "",
                                     "Run fade undo first." if ours else "Remove it by hand if it should go."))
        if ours:
            RI.mark_undone(lp)                                # our dissolve was deleted by hand since
        items = RI.clips(tl, "video", track)
        it = next((x for x in items if (x.GetStart() - st if edge == "start" else x.GetEnd() - st) == at_frame), None)
        if it is None:
            raise RC.ResolveError("no V%d item %s at frame %d" % (track, edge, at_frame))
        RI.dissolve(it, edge, frames)
        RI.new_change_log(cfg, tl, what, {"track": track, "at": at_frame, "edge": edge, "frames": frames})
        log("%s: %d-frame dissolve %s black at %d" % (tl.GetName(), frames, "from" if edge == "start" else "to", at_frame))
    else:
        if not ours:
            log("%s: no dissolve of ours at %d (%s): nothing changed" % (tl.GetName(), at_frame, edge))
            return
        mine = [t for t, a, b in there if b - a == ours["frames"]]
        if mine:
            tl.DeleteClips(mine[:1], False)
            log("%s: dissolve at %d removed" % (tl.GetName(), at_frame))
        else:
            log("%s: our dissolve at %d is gone or was changed by hand: left alone" % (tl.GetName(), at_frame))
        RI.mark_undone(lp)
    RC.save(pm)


def markers(cfg, suffix, grid_file, mode, log=print):
    """Bar markers (one colour) and section markers (another) on each song clip, at the song's own times:
    TimelineItem.AddMarker counts frames from the start of the source media. Replaces only markers whose
    customData starts with the skill's tag."""
    with open(grid_file, encoding="utf-8") as f:
        G = json.load(f)
    tag = cfg["resolve"]["marker_tag"] + ":beat"
    fps = cfg["resolve"]["timeline_fps"]
    r, pm, p = RC.connect(cfg)
    tl = RC.timeline(p, suffix)
    n_items = n_added = 0
    for k in range(1, tl.GetTrackCount("audio") + 1):
        for it in RI.clips(tl, "audio", k):
            mpi = it.GetMediaPoolItem()
            song = os.path.basename(mpi.GetClipProperty("File Path") or "") if mpi else ""
            if song not in G:
                continue
            n_items += 1
            for f, m in (it.GetMarkers() or {}).items():
                if (m.get("customData") or "").startswith(tag):
                    it.DeleteMarkerAtFrame(f)
            if mode != "apply":
                continue
            g = G[song]
            secs = {round(s["start"], 1) for s in g["sections"]}
            used = set()
            for i, t in enumerate(g["bars"]):
                fr = int(round(t * fps))
                if fr in used:
                    continue          # one marker per frame: a second one is silently skipped
                sec = any(abs(t - s) < 0.3 for s in secs)
                if it.AddMarker(fr, "Mint" if sec else "Sky", "section" if sec else "bar %d" % (i + 1), "", 1, tag):
                    used.add(fr)
                    n_added += 1
    RC.save(pm)
    log("%s: %d song clips, %d markers %s" % (tl.GetName(), n_items, n_added, "added" if mode == "apply" else "removed"))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Edit operations on live timelines (apply|undo)")
    ap.add_argument("action", choices=["stab-off", "recut", "fade", "markers"])
    ap.add_argument("mode", choices=["apply", "undo"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--items")
    ap.add_argument("--all", dest="every_item", action="store_true",
                    help="stab-off apply: every V1/V2 item with source media, instead of --items")
    ap.add_argument("--plan")
    ap.add_argument("--at", type=int)
    ap.add_argument("--edge", choices=["start", "end"])
    ap.add_argument("--frames", type=int)
    ap.add_argument("--grid")
    ap.add_argument("--log", help="stab-off/recut undo: the run log to revert (default: the newest)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    if a.action == "stab-off":
        if a.mode == "apply" and bool(a.items) == a.every_item:
            ap.error("stab-off apply needs either --items or --all")
        stab_off(cfg, a.timeline, a.items, a.mode, log_file=a.log, every_item=a.every_item)
    elif a.action == "recut":
        if a.mode == "apply" and not a.plan:
            ap.error("recut apply needs --plan")
        recut(cfg, a.timeline, a.plan, a.mode, log_file=a.log)
    elif a.action == "fade":
        fade(cfg, a.timeline, a.at, a.edge, a.frames, a.mode)
    else:
        markers(cfg, a.timeline, a.grid or wfconfig.work_path(cfg, "music", "grid.json"), a.mode)
