"""apply -> apply -> undo gives back the original, checked against a small fake timeline (no Resolve needed).

workflow.md §4: a second `apply` does nothing, `undo` after `undo` does nothing, and nothing a later run writes
may overwrite what an earlier run saved for its undo. Covered here: resolve_audio duck, resolve_edit stab-off,
resolve_backup tag folders.

The fake rejects two items overlapping on one track (Resolve does), so a script that places a piece twice fails
here the way it would in Resolve. It models only what these modules call: it proves the scripts' own logic, not
Resolve's behaviour.
Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from wf import config  # noqa: E402
from wf import resolve_audio as RA  # noqa: E402
from wf import resolve_backup as RB  # noqa: E402
from wf import resolve_conn as RC  # noqa: E402
from wf import resolve_edit as RE  # noqa: E402
from wf import resolve_items as RI  # noqa: E402

from wf import snapshot as offline_snapshot  # noqa: E402

EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")
ST = 90000                                    # timeline start frame (01:00:00:00 at 25 fps)
TIMELINE_LOOKUP = RC.timeline


class Media:
    def __init__(self, uid, name, fps=25):
        self.uid, self.name, self.fps = uid, name, fps

    def GetUniqueId(self):
        return self.uid

    def GetName(self):
        return self.name

    def GetClipProperty(self, k):
        return {"FPS": str(self.fps), "File Path": "X:/media/" + self.name}.get(k, "")


class Folder:
    def __init__(self, clips):
        self.clips = clips

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return []


class Item:
    n = 0

    def __init__(self, kind, track, rec, dur, src, media, props=None):
        Item.n += 1
        self.id = "item%d" % Item.n
        self.kind, self.track, self.rec, self.dur, self.src, self.media = kind, track, rec, dur, src, media
        self.props = dict(props or {})
        self.fades, self.color, self.markers = {}, "", {}
        self.speed, self.enabled, self.stabilized = 100.0, True, False
        self.tl = None

    # getters used by item_info / find / clips
    def GetUniqueId(self): return self.id
    def GetName(self): return self.media.name
    def GetStart(self): return self.rec
    def GetEnd(self): return self.rec + self.dur
    def GetDuration(self): return self.dur
    def GetLeftOffset(self): return self.src
    def GetRightOffset(self): return self.right()
    def GetSourceStartFrame(self): return self.src
    def GetSourceEndFrame(self): return self.src + self.dur
    def GetClipEnabled(self): return self.enabled
    def GetClipColor(self): return self.color
    def GetMarkers(self): return dict(self.markers)
    def GetMediaPoolItem(self): return self.media
    def GetSpeed(self): return {"Percentage": self.speed}
    def GetFusionCompCount(self): return 0
    def GetNodeGraph(self): return None
    def GetFades(self): return dict(self.fades)

    def GetProperty(self, k=None):
        return dict(self.props) if k is None else self.props.get(k)

    # setters used by place_video / place_audio / stab_off
    def SetProperty(self, k, v):
        self.props[k] = v
        return True

    def SetFades(self, f):
        self.fades = dict(f)
        return True

    def SetClipColor(self, c):
        self.color = c
        return True

    def SetSpeed(self, s):
        self.speed = s["Percentage"]
        return True

    def SetClipEnabled(self, e):
        self.enabled = e
        return True

    def AddMarker(self, f, color, name, note, duration, custom=""):
        self.markers[f] = {"color": color, "name": name, "note": note, "duration": duration, "customData": custom}
        return True

    def Stabilize(self):
        self.stabilized = True
        return True

    def SetCDL(self, cdl):
        return True

    # Fusion titles
    def ImportFusionComp(self, path):
        if "bad" in path:
            return None
        self.comps = getattr(self, "comps", []) + ["Composition %d" % (len(getattr(self, "comps", [])) + 1)]
        return True

    def GetFusionCompNameList(self):
        return list(getattr(self, "comps", []))

    def LoadFusionCompByName(self, n):
        return True

    def DeleteFusionCompByName(self, n):
        self.comps.remove(n)
        return True

    # trims (re-cut): offsets are source frames available outside the used range; 100 % speed only
    def SetLeftOffset(self, v):
        return self.tl.trim(self, int(v) - self.src, 0) if self.tl else False

    def SetRightOffset(self, v):
        return self.tl.trim(self, 0, self.right() - int(v)) if self.tl else False

    def right(self):
        return MEDIA_LEN - self.src - self.dur

    def AddTransition(self, o):
        n = int(o["duration"])
        a = self.rec if o["position"] == "start" else self.rec + self.dur - n
        t = Item(self.kind, self.track, a, n, 0, Media("tr", "Cross Dissolve"), {"TransitionType": o["type"]})
        self.tl.items.append(t)
        return t


MEDIA_LEN = 100000


class Timeline:
    def __init__(self, name="Highlight"):
        self.name, self.items, self.deletes, self.appends = name, [], 0, 0
        self.tracks = {"video": 6, "audio": 6}
        self.mark, self.fail_move, self.fail_trims = None, False, set()
        self.trims = 0

    def GetName(self): return self.name
    def GetStartFrame(self): return ST
    def GetTrackCount(self, kind): return self.tracks[kind]
    def GetEndFrame(self): return max([ST] + [i.rec + i.dur for i in self.items])
    def GetTrackName(self, kind, k): return "%s%d" % (kind[0].upper(), k)
    def GetIsTrackEnabled(self, kind, k): return True
    def GetIsTrackLocked(self, kind, k): return False
    def GetMarkers(self): return {}

    def AddTrack(self, kind, *a):
        self.tracks[kind] += 1
        return True

    def SetMarkInOut(self, a, b):
        self.mark = (a, b)
        return True

    def ClearMarkInOut(self):
        self.mark = None
        return True

    def InsertFusionCompositionIntoTimeline(self):
        a, b = self.mark
        return self.add(Item("video", 1, ST + a, b - a + 1, 0, Media("fusion", "Fusion Composition")))

    def MoveItems(self, items, pos):
        it = items[0]
        trk, rec = pos.get("trackIndex", it.track), int(pos["startFrame"])
        if self.fail_move or self.clash(it.kind, trk, rec, it.dur, it):
            return False
        it.track, it.rec = trk, rec
        return True

    def clash(self, kind, track, rec, dur, skip=None):
        return [i for i in self.items if i is not skip and i.kind == kind and i.track == track and not i.props.get("TransitionType")
                and i.rec < rec + dur and rec < i.rec + i.dur]

    def trim(self, it, left, grow_right):
        """left > 0 moves the start later (shrink); grow_right > 0 moves the end later (grow)."""
        self.trims += 1
        if self.trims in self.fail_trims:
            return False
        rec, dur, src = it.rec + left, it.dur - left + grow_right, it.src + left
        if dur <= 0 or src < 0 or src + dur > MEDIA_LEN or self.clash(it.kind, it.track, rec, dur, it):
            return False
        it.rec, it.dur, it.src = rec, dur, src
        return True

    def GetItemListInTrack(self, kind, track):
        return sorted((i for i in self.items if i.kind == kind and i.track == track), key=lambda i: i.rec)

    def DeleteClips(self, items, ripple=False):
        self.deletes += 1
        ids = {i.id for i in items}
        self.items = [i for i in self.items if i.id not in ids]
        return True

    def add(self, item):
        if self.clash(item.kind, item.track, item.rec, item.dur):
            return None                      # Resolve: items on one track can't overlap, the append fails
        item.tl = self
        self.items.append(item)
        return item

    def put(self, item):
        """Place a starting item (test set-up)."""
        assert self.add(item) is item
        return item

    def state(self):
        """Everything an undo must give back, item ids aside."""
        return sorted((i.kind, i.track, i.rec, i.dur, i.src, i.media.uid, i.props.get("AudioVolume"),
                       tuple(sorted(i.fades.items())), i.color, tuple(sorted((str(k), v["name"]) for k, v in i.markers.items())),
                       i.speed, i.enabled, i.stabilized, tuple(sorted((k, v) for k, v in i.props.items() if k.startswith("Zoom"))))
                      for i in self.items)


class MediaPool:
    def __init__(self, tl, media):
        self.tl, self.media, self.fail_after = tl, media, None
        self.walks, self.created = 0, []
        self.refuse_timeline_delete = False

    def DeleteTimelines(self, timelines):
        if self.refuse_timeline_delete:
            return False
        self.created = [timeline for timeline in self.created if timeline not in timelines]
        return True

    def GetRootFolder(self):
        self.walks += 1
        return Folder(self.media)

    def CreateEmptyTimeline(self, name):
        self.tl = Timeline(name)
        self.created.append(self.tl)
        return self.tl

    def AppendToTimeline(self, specs):
        out = []
        for s in specs:
            if self.fail_after is not None and self.tl.appends >= self.fail_after:
                out.append(None)
                continue
            self.tl.appends += 1
            kind = "video" if s["mediaType"] == 1 else "audio"
            out.append(self.tl.add(Item(kind, s["trackIndex"], s["recordFrame"], s["endFrame"] - s["startFrame"],
                                        s["startFrame"], s["mediaPoolItem"])))
        return out


class Project:
    def __init__(self, mp):
        self.mp = mp

    def GetMediaPool(self):
        return self.mp

    def SetCurrentTimeline(self, tl):
        return True


class FakeTimelineCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = self.tmpdir.name
        self.cfg = config.load(EXAMPLE)
        self.cfg["paths"]["work_root"] = self.tmp
        self.cfg["resolve"]["timeline_fps"] = 25
        self.song, self.clip_a, self.clip_b = Media("m-song", "song.wav"), Media("m-a", "A001.mp4"), Media("m-b", "B001.mp4")
        self.tl = Timeline()
        self.mp = MediaPool(self.tl, [self.song, self.clip_a, self.clip_b])
        self.p = Project(self.mp)
        for p in (mock.patch.object(RC, "connect", lambda cfg=None, **k: (None, None, self.p)),
                  mock.patch.object(RC, "timeline", lambda p, suffix, make_current=True: self.tl),
                  mock.patch.object(RC, "save", lambda pm: True)):
            p.start()
            self.addCleanup(p.stop)

    def log(self, *a):
        pass


class DuckTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        song = Item("audio", 2, ST + 0, 1000, 0, self.song, {"AudioVolume": -3.0})
        song.fades, song.color = {"FadeIn": 5, "FadeOut": 25}, "Green"
        song.markers = {100: {"color": "Sky", "name": "bar 1", "note": "", "duration": 1, "customData": "wf:beat"},
                        650: {"color": "Mint", "name": "section", "note": "", "duration": 1, "customData": "wf:beat"}}
        self.tl.items.append(song)
        self.original = self.tl.state()
        self.dips = os.path.join(self.tmp, "dips.json")
        self.write_dips([{"rec0": 200, "rec1": 300, "db": -12}, {"rec0": 600, "rec1": 700, "db": -15}])
        self.backup = os.path.join(self.tmp, "dips_original.json")

    def write_dips(self, dips):
        with open(self.dips, "w", encoding="utf-8") as f:
            json.dump({"timeline": "Highlight", "music_track": 2, "music_start": 0, "duck_track": 6,
                       "fade_frames": 10, "dips": dips}, f)

    def duck(self, mode):
        RA.duck(self.cfg, self.dips, mode, log=self.log)

    def read_backup(self):
        with open(self.backup, "rb") as f:
            return f.read()

    def test_apply_apply_undo_restores_the_original(self):
        self.duck("apply")
        applied = self.tl.state()
        self.assertEqual(len(self.tl.items), 5)
        self.assertEqual(sorted((i.track, i.rec - ST, i.GetEnd() - ST) for i in self.tl.items),
                         [(2, 0, 210), (2, 300, 610), (2, 700, 1000), (6, 200, 310), (6, 600, 710)])
        saved = self.read_backup()
        self.duck("apply")                                           # second apply: nothing changes
        self.assertEqual(self.tl.state(), applied)
        self.assertEqual(self.read_backup(), saved)                  # the undo data survives
        self.duck("undo")
        self.assertEqual(self.tl.state(), self.original)
        self.duck("undo")                                            # undo after undo: nothing changes
        self.assertEqual(self.tl.state(), self.original)

    def test_undo_then_apply_again(self):
        self.duck("apply")
        self.duck("undo")
        self.duck("apply")
        self.assertEqual(len(self.tl.items), 5)
        self.duck("undo")
        self.assertEqual(self.tl.state(), self.original)

    def test_undo_without_apply_does_nothing(self):
        self.duck("undo")
        self.assertEqual(self.tl.state(), self.original)

    def test_dips_too_close_refused_before_anything_changes(self):
        self.write_dips([{"rec0": 200, "rec1": 300, "db": -12}, {"rec0": 305, "rec1": 400, "db": -12}])
        with self.assertRaises(RC.ResolveError) as e:
            self.duck("apply")
        self.assertIn("merge", str(e.exception).lower())
        self.assertEqual(self.tl.state(), self.original)
        self.assertFalse(os.path.exists(self.backup))

    def test_dip_shorter_than_fade_refused(self):
        self.write_dips([{"rec0": 200, "rec1": 205, "db": -12}])
        with self.assertRaises(RC.ResolveError):
            self.duck("apply")
        self.assertEqual(self.tl.state(), self.original)

    def test_already_ducked_without_backup_refused(self):
        self.duck("apply")
        os.remove(self.backup)                                       # undo data lost by hand
        applied = self.tl.state()
        with self.assertRaises(RC.ResolveError):
            self.duck("apply")
        self.assertEqual(self.tl.state(), applied)

    def test_failed_apply_can_still_be_undone(self):
        self.mp.fail_after = 2                                       # Resolve refuses the third piece
        with self.assertRaises(RC.ResolveError):
            self.duck("apply")
        self.mp.fail_after = None
        self.duck("undo")
        self.assertEqual(self.tl.state(), self.original)

    def ducked_volumes(self):
        return sorted((piece.rec - ST, piece.props["AudioVolume"]) for piece in self.tl.items if piece.track == 6)

    def test_kind_takes_its_depth_from_the_config(self):
        self.cfg["audio"]["duck_db"]["vows"] = -17
        self.write_dips([{"rec0": 200, "rec1": 300, "kind": "vows"}, {"rec0": 600, "rec1": 700, "db": -9}])
        self.duck("apply")
        self.assertEqual(self.ducked_volumes(), [(200, -20.0), (600, -12.0)])
        self.duck("undo")
        self.assertEqual(self.tl.state(), self.original)

    def test_depth_in_the_file_wins_over_its_kind(self):
        self.write_dips([{"rec0": 200, "rec1": 300, "db": -12, "kind": "vows"}])
        self.duck("apply")
        self.assertEqual(self.ducked_volumes(), [(200, -15.0)])

    def test_dip_without_depth_or_known_kind_is_refused_before_anything_changes(self):
        for dip in ({"rec0": 200, "rec1": 300}, {"rec0": 200, "rec1": 300, "kind": "applause"}):
            self.write_dips([dip])
            with self.assertRaises(RC.ResolveError):
                self.duck("apply")
            self.assertEqual(self.tl.state(), self.original)
            self.assertFalse(os.path.exists(self.backup))


class StabOffTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        for rec, m in ((0, self.clip_a), (100, self.clip_b)):
            it = Item("video", 1, ST + rec, 100, 500 + rec, m, {"ZoomX": 1.1})
            it.stabilized, it.color = True, "Orange"
            self.tl.items.append(it)
        self.original = self.tl.state()

    def items_file(self, name, rows):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f)
        return path

    def stab(self, mode, rows=None, log_file=None):
        path = self.items_file("items.json", rows) if rows is not None else None
        RE.stab_off(self.cfg, "Highlight", path, mode, log=self.log, log_file=log_file)

    def stabilized(self):
        return {i.media.name: i.stabilized for i in self.tl.items}

    def logs(self):
        d = config.backup_dir(self.cfg, "changes")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    ALL = [{"track": 1, "start": 0, "name": "A001.mp4"}, {"track": 1, "start": 100, "name": "B001.mp4"}]

    def test_apply_apply_undo_restores_the_original(self):
        self.stab("apply", self.ALL)
        self.assertEqual(self.stabilized(), {"A001.mp4": False, "B001.mp4": False})
        deletes, logs = self.tl.deletes, self.logs()
        self.stab("apply", self.ALL)                                 # second apply: nothing replaced, no new log
        self.assertEqual(self.tl.deletes, deletes)
        self.assertEqual(self.logs(), logs)
        self.stab("undo")
        self.assertEqual(self.tl.state(), self.original)
        deletes = self.tl.deletes
        self.stab("undo")                                            # undo after undo: nothing changes
        self.assertEqual(self.tl.deletes, deletes)
        self.assertEqual(self.tl.state(), self.original)

    def test_failure_midway_keeps_the_undo_for_items_already_replaced(self):
        self.mp.fail_after = 1                                       # A replaced, B deleted and its append refused
        with self.assertRaises(RC.ResolveError) as e:
            self.stab("apply", self.ALL)
        self.assertIn("B001.mp4", str(e.exception))
        self.assertEqual(len(self.logs()), 1)
        self.mp.fail_after = None
        self.stab("undo")
        self.assertEqual(self.stabilized(), {"A001.mp4": True})      # A back; B must come from the .drt

    def test_second_run_keeps_the_first_runs_undo(self):
        self.stab("apply", self.ALL[:1])
        self.stab("apply", self.ALL[1:])
        self.assertEqual(len(self.logs()), 2)
        self.stab("undo")                                            # newest run only
        self.assertEqual(self.stabilized(), {"A001.mp4": False, "B001.mp4": True})
        older = [os.path.join(config.backup_dir(self.cfg, "changes"), f) for f in self.logs() if "undone" not in f]
        self.assertEqual(len(older), 1)
        self.stab("undo", log_file=older[0])                         # the earlier run, named explicitly
        self.assertEqual(self.tl.state(), self.original)

    def test_all_replaces_every_item_and_undo_does_not_guess_which_were_stabilized(self):
        never_stabilized = self.tl.put(Item("video", 2, ST + 20, 50, 900, self.clip_b))
        self.assertFalse(never_stabilized.stabilized)
        RE.stab_off(self.cfg, "Highlight", None, "apply", log=self.log, every_item=True)
        self.assertEqual(sorted((item.track, item.rec - ST, item.stabilized) for item in self.tl.items),
                         [(1, 0, False), (1, 100, False), (2, 20, False)])
        deletes, said = self.tl.deletes, []
        RE.stab_off(self.cfg, "Highlight", None, "undo", log=said.append)
        self.assertEqual(self.tl.deletes, deletes)
        self.assertFalse(any(item.stabilized for item in self.tl.items))
        self.assertTrue(any("--all" in line and "3 items" in line for line in said), said)
        self.assertTrue(all("undone" in log_name for log_name in self.logs()))

    def test_all_skips_what_an_earlier_run_replaced(self):
        self.stab("apply", self.ALL[:1])
        deletes = self.tl.deletes
        RE.stab_off(self.cfg, "Highlight", None, "apply", log=self.log, every_item=True)
        self.assertEqual(self.tl.deletes, deletes + 1)
        self.stab("undo")
        self.assertEqual(self.stabilized(), {"A001.mp4": False, "B001.mp4": False})
        earlier_logs = [os.path.join(config.backup_dir(self.cfg, "changes"), log_name)
                        for log_name in self.logs() if "undone" not in log_name]
        self.stab("undo", log_file=earlier_logs[0])
        self.assertEqual(self.stabilized(), {"A001.mp4": True, "B001.mp4": False})


class RecutTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        for rec, src in ((0, 500), (100, 1000), (200, 1500)):
            self.tl.put(Item("video", 1, ST + rec, 100, src, self.clip_a))
        self.tl.put(Item("video", 2, ST + 50, 40, 300, self.clip_b))
        self.original = self.tl.state()
        self.plan = os.path.join(self.tmp, "plan.json")
        with open(self.plan, "w", encoding="utf-8") as f:
            json.dump({"moves": [{"cut": "V1", "frame": 100, "d": 3}, {"cut": "V1", "frame": 200, "d": -2},
                                 {"cut": "V2in", "frame": 50, "d": 2}]}, f)

    def recut(self, mode, plan=None, log=None):
        RE.recut(self.cfg, "Highlight", plan or self.plan, mode, log=log or self.log)

    def test_same_moves_from_another_file_are_not_applied_twice(self):
        self.recut("apply")
        applied = self.tl.state()
        renamed_plan = os.path.join(self.tmp, "plan copy.json")
        with open(self.plan, encoding="utf-8") as original_plan, open(renamed_plan, "w", encoding="utf-8") as copied_plan:
            json.dump({"moves": [dict(reversed(list(move.items()))) for move in json.load(original_plan)["moves"]]}, copied_plan)
        said = []
        self.recut("apply", renamed_plan, log=said.append)
        self.assertEqual(self.tl.state(), applied)
        self.assertTrue(any("already applied" in line for line in said), said)
        self.assertEqual(len(RI.change_logs(self.cfg, self.tl, "recut")), 1)

    def test_new_moves_in_the_same_file_are_applied_and_announced(self):
        self.recut("apply")
        with open(self.plan, "w", encoding="utf-8") as rewritten_plan:
            json.dump({"moves": [{"cut": "V1", "frame": 103, "d": 2}]}, rewritten_plan)
        said = []
        self.recut("apply", log=said.append)
        self.assertEqual(self.edges(), [(0, 105), (105, 198), (198, 300)])
        self.assertTrue(any("NOTE" in line and "on top" in line for line in said), said)
        self.recut("undo")
        self.assertEqual(self.edges(), [(0, 103), (103, 198), (198, 300)])

    def test_a_log_written_before_moves_were_hashed_still_blocks_its_plan_file(self):
        self.recut("apply")
        applied = self.tl.state()
        log_path = RI.change_logs(self.cfg, self.tl, "recut")[0][0]
        earlier_run = RI.read_log(log_path)
        del earlier_run["moves_id"]
        with open(log_path, "w", encoding="utf-8") as log_without_moves_id:
            json.dump(earlier_run, log_without_moves_id)
        self.recut("apply")
        self.assertEqual(self.tl.state(), applied)

    def edges(self, track=1):
        return sorted((i.rec - ST, i.rec + i.dur - ST) for i in self.tl.items if i.kind == "video" and i.track == track)

    def test_apply_apply_undo_restores_the_original(self):
        self.recut("apply")
        self.assertEqual(self.edges(), [(0, 103), (103, 198), (198, 300)])
        self.assertEqual(self.edges(2), [(52, 90)])
        applied = self.tl.state()
        self.recut("apply")                                          # same plan again: nothing changes
        self.assertEqual(self.tl.state(), applied)
        self.recut("undo")
        self.assertEqual(self.tl.state(), self.original)
        self.recut("undo")
        self.assertEqual(self.tl.state(), self.original)

    def test_half_done_move_is_put_back_and_left_out_of_the_undo(self):
        self.tl.fail_trims = {2}                                     # the grow half of the first roll fails
        self.recut("apply")
        self.assertEqual(self.edges(), [(0, 100), (100, 198), (198, 300)])   # no gap at 100
        self.tl.fail_trims = set()
        self.recut("undo")
        self.assertEqual(self.tl.state(), self.original)


class FadeTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        self.tl.put(Item("video", 1, ST, 100, 0, self.clip_a))
        self.b = self.tl.put(Item("video", 1, ST + 150, 100, 0, self.clip_b))

    def fade(self, mode, frames=10):
        RE.fade(self.cfg, "Highlight", 150, "start", frames, mode, log=self.log)

    def transitions(self):
        return [(i.rec - ST, i.dur) for i in self.tl.items if i.props.get("TransitionType")]

    def test_apply_apply_undo(self):
        self.fade("apply")
        self.fade("apply")
        self.assertEqual(self.transitions(), [(150, 10)])
        self.fade("undo")
        self.assertEqual(self.transitions(), [])
        self.fade("undo")
        self.assertEqual(self.transitions(), [])

    def test_users_own_transition_is_never_removed(self):
        self.b.AddTransition({"type": "Cross Dissolve", "position": "start", "duration": 12})
        with self.assertRaises(RC.ResolveError):
            self.fade("apply")
        self.fade("undo")
        self.assertEqual(self.transitions(), [(150, 12)])


class GainTests(FakeTimelineCase):
    """Gain is never cumulative, delta 0 restores, and clips moved or split by a duck since the last run follow."""

    def setUp(self):
        super().setUp()
        self.voice = self.tl.put(Item("audio", 1, ST, 100, 0, self.clip_a, {"AudioVolume": -2.0}))
        self.tl.put(Item("audio", 2, ST, 1000, 0, self.song, {"AudioVolume": -3.0}))

    def gain(self, d):
        RA.gain(self.cfg, "Highlight", d, log=self.log)

    def vols(self, track):
        return sorted((i.rec - ST, i.props["AudioVolume"]) for i in self.tl.items if i.kind == "audio" and i.track == track)

    def test_rerun_and_zero(self):
        self.gain(4)
        self.gain(4)
        self.assertEqual(self.vols(1), [(0, 2.0)])
        self.gain(0)
        self.assertEqual(self.vols(1), [(0, -2.0)])
        self.assertEqual(self.vols(2), [(0, -3.0)])

    def test_moved_clip_follows(self):
        self.gain(4)
        self.voice.rec += 10                                         # rippled since
        self.gain(0)
        self.assertEqual(self.vols(1), [(10, -2.0)])

    def test_duck_pieces_follow(self):
        self.gain(4)
        dips = os.path.join(self.tmp, "dips.json")
        with open(dips, "w", encoding="utf-8") as f:
            json.dump({"timeline": "Highlight", "music_track": 2, "music_start": 0, "duck_track": 6, "fade_frames": 10,
                       "dips": [{"rec0": 200, "rec1": 300, "db": -12}]}, f)
        RA.duck(self.cfg, dips, "apply", log=self.log)
        self.gain(6)
        self.assertEqual(self.vols(2), [(0, 3.0), (300, 3.0)])
        self.assertEqual(self.vols(6), [(200, -9.0)])               # the duck keeps its depth
        self.gain(0)
        self.assertEqual(self.vols(2), [(0, -3.0), (300, -3.0)])
        self.assertEqual(self.vols(6), [(200, -15.0)])

    def write_one_dip(self):
        dips = os.path.join(self.tmp, "dips.json")
        with open(dips, "w", encoding="utf-8") as f:
            json.dump({"timeline": "Highlight", "music_track": 2, "music_start": 0, "duck_track": 6, "fade_frames": 10,
                       "dips": [{"rec0": 200, "rec1": 300, "db": -12}]}, f)
        return dips

    def test_duck_undo_after_a_gain_run_keeps_the_gain(self):
        dips = self.write_one_dip()
        RA.duck(self.cfg, dips, "apply", log=self.log)
        self.gain(4)
        RA.duck(self.cfg, dips, "undo", log=self.log)
        self.assertEqual(self.vols(2), [(0, 1.0)])
        RA.duck(self.cfg, dips, "apply", log=self.log)
        self.gain(4)
        self.assertEqual(self.vols(2), [(0, 1.0), (300, 1.0)])
        self.assertEqual(self.vols(6), [(200, -11.0)])
        self.gain(0)
        self.assertEqual(self.vols(1), [(0, -2.0)])
        self.assertEqual(self.vols(2), [(0, -3.0), (300, -3.0)])
        self.assertEqual(self.vols(6), [(200, -15.0)])

    def test_duck_undo_follows_a_gain_changed_since_the_apply(self):
        dips = self.write_one_dip()
        self.gain(4)
        RA.duck(self.cfg, dips, "apply", log=self.log)
        self.gain(6)
        RA.duck(self.cfg, dips, "undo", log=self.log)
        self.assertEqual(self.vols(2), [(0, 3.0)])
        self.gain(0)
        self.assertEqual(self.vols(2), [(0, -3.0)])

    def test_duck_undo_when_the_dip_starts_the_song(self):
        dips = os.path.join(self.tmp, "dips.json")
        with open(dips, "w", encoding="utf-8") as f:
            json.dump({"timeline": "Highlight", "music_track": 2, "music_start": 0, "duck_track": 6, "fade_frames": 10,
                       "dips": [{"rec0": 0, "rec1": 300, "db": -12}]}, f)
        RA.duck(self.cfg, dips, "apply", log=self.log)
        self.gain(4)
        RA.duck(self.cfg, dips, "undo", log=self.log)
        self.assertEqual(self.vols(2), [(0, 1.0)])
        self.gain(0)
        self.assertEqual(self.vols(2), [(0, -3.0)])


class GradeResetTests(FakeTimelineCase):
    def test_item_without_node_graph_does_not_crash(self):
        from wf import resolve_grade as RG
        self.tl.put(Item("video", 1, ST, 100, 0, self.clip_a))
        with mock.patch.object(RC, "timelines", lambda p: {"Highlight": self.tl}):
            rep = RG.apply(self.cfg, "reset", ["Highlight"], log=self.log)
        self.assertEqual(rep["Highlight"]["failed"], 1)


class GradeTimelineScopeTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        from wf import resolve_grade
        self.resolve_grade = resolve_grade
        self.by_name = {name: Timeline(name) for name in
                        ("Highlight", "Trailer", "Cerimonia", "Sync reference", "ZZ test - delete me Highlight copy")}
        patch = mock.patch.object(RC, "timelines", lambda p: dict(self.by_name))
        patch.start()
        self.addCleanup(patch.stop)

    def test_default_is_the_deliverables_only(self):
        chosen = self.resolve_grade.target_timelines(self.cfg, self.p)
        self.assertEqual(sorted(chosen), ["Cerimonia", "Highlight", "Trailer"])

    def test_named_suffixes_override_the_default(self):
        chosen = self.resolve_grade.target_timelines(self.cfg, self.p, ["Highlight copy"])
        self.assertEqual(list(chosen), ["ZZ test - delete me Highlight copy"])

    def test_unmatched_suffix_stops_before_anything_changes(self):
        with self.assertRaises(RC.ResolveError):
            self.resolve_grade.apply(self.cfg, "reset", ["Hihglight"], log=self.log)
        del self.by_name["Trailer"]
        with self.assertRaises(RC.ResolveError):
            self.resolve_grade.apply(self.cfg, "reset", log=self.log)

    def test_suffix_matching_two_timelines_stops(self):
        self.by_name["Old Highlight"] = Timeline("Old Highlight")
        with self.assertRaises(RC.ResolveError):
            self.resolve_grade.target_timelines(self.cfg, self.p, ["light"])

    def test_full_name_wins_over_a_longer_name_with_the_same_ending(self):
        self.by_name["Old Highlight"] = Timeline("Old Highlight")
        chosen = self.resolve_grade.target_timelines(self.cfg, self.p, ["Highlight"])
        self.assertEqual(list(chosen), ["Highlight"])

    def test_reset_touches_only_the_chosen_timelines(self):
        graded_timelines = []

        def record_current_timeline(timeline):
            graded_timelines.append(timeline.GetName())
            return True

        self.p.SetCurrentTimeline = record_current_timeline
        report = self.resolve_grade.apply(self.cfg, "reset", log=self.log)
        self.assertEqual(sorted(report), ["Cerimonia", "Highlight", "Trailer"])
        self.assertEqual(sorted(graded_timelines), ["Cerimonia", "Highlight", "Trailer"])


class NodeGraph:
    def __init__(self):
        self.luts = []

    def GetNumNodes(self):
        return 1

    def SetLUT(self, node, lut):
        self.luts.append(lut)
        return True


class GradeFallbackTests(FakeTimelineCase):
    def test_clip_name_with_a_dot_finds_its_grade_from_another_use_of_the_clip(self):
        from wf import resolve_grade as RG
        dotted_clip = Media("m-dot", "C0012.take.2.mp4")
        item = self.tl.put(Item("video", 1, ST, 100, 500, dotted_clip))
        graph = NodeGraph()
        item.GetNodeGraph = lambda: graph
        fit_dir = config.work_path(self.cfg, "grade", "look_v1")
        os.makedirs(os.path.join(fit_dir, "luts"))
        other_use = RG.key_of("C0012.take.2.mp4", 19.0, 4.0)
        with open(os.path.join(fit_dir, "cdl.json"), "w", encoding="utf-8") as cdl_file:
            json.dump({other_use: {"slope": [1.0, 1.0, 1.0], "offset": 0.0, "power": 1.0, "sat": 1.0, "lut": "look/day.cube"}},
                      cdl_file)
        self.cfg["resolve"]["lut_subfolder"] = "look"
        self.cfg["tools"]["resolve_lut_root"] = os.path.join(self.tmp, "LUT")
        self.p.RefreshLUTList = lambda: True
        with mock.patch.object(RC, "timelines", lambda p: {"Highlight": self.tl}):
            report = RG.apply(self.cfg, "look_v1", ["Highlight"], log=self.log)
        self.assertEqual(report["Highlight"], {"items": 1, "set": 1, "failed": 0, "fallback": 1, "multi_node": 0})
        self.assertEqual(graph.luts, ["look/day.cube"])


class NamedTimelinesProject:
    def __init__(self, names):
        self.timelines_in_order = [Timeline(name) for name in names]
        self.current = None

    def GetTimelineCount(self):
        return len(self.timelines_in_order)

    def GetTimelineByIndex(self, index):
        return self.timelines_in_order[index - 1]

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True


class TimelineLookupTests(unittest.TestCase):
    def setUp(self):
        self.project = NamedTimelinesProject(["Old Highlight", "Highlight", "Wedding - Trailer"])

    def test_full_name_wins_over_a_longer_name_with_the_same_ending(self):
        found = TIMELINE_LOOKUP(self.project, "Highlight")
        self.assertEqual(found.GetName(), "Highlight")
        self.assertIs(self.project.current, found)

    def test_unique_suffix_still_works(self):
        self.assertEqual(TIMELINE_LOOKUP(self.project, "Trailer", make_current=False).GetName(), "Wedding - Trailer")
        self.assertIsNone(self.project.current)

    def test_suffix_of_two_timelines_or_of_none_stops(self):
        for suffix in ("light", "Ceremony"):
            with self.assertRaises(RC.ResolveError):
                TIMELINE_LOOKUP(self.project, suffix)

    def test_snapshot_files_follow_the_same_rule(self):
        saved = {"Old Highlight": {"name": "old"}, "Highlight": {"name": "current"}, "Wedding - Trailer": {"name": "trailer"}}
        self.assertEqual(offline_snapshot.timeline(saved, "Highlight")["name"], "current")
        self.assertEqual(offline_snapshot.timeline(saved, "Trailer")["name"], "trailer")
        with self.assertRaises(KeyError):
            offline_snapshot.timeline(saved, "light")


class BackupTagTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        self.n = 0

        test = self

        class PM:
            def ExportProject(self, name, path, with_stills):
                test.n += 1
                with open(path, "w", encoding="utf-8") as f:
                    f.write("drp %d" % test.n)
                return True

        class R:
            EXPORT_DRT = "drt"

        self.tl.Export = lambda path, kind: open(path, "w").close() or True
        self.p.GetName = lambda: "wedding"
        self.p.GetCurrentTimeline = lambda: None
        for p in (mock.patch.object(RC, "connect", lambda cfg=None, **k: (R(), PM(), self.p)),
                  mock.patch.object(RC, "timelines", lambda p: {"Highlight": self.tl}),
                  mock.patch.object(RI, "snapshot_project", lambda p: {"Highlight": {}})):
            p.start()
            self.addCleanup(p.stop)

    def test_rerun_keeps_the_earlier_backup(self):
        first = RB.backup(self.cfg, "phase3_before", log=self.log)
        second = RB.backup(self.cfg, "phase3_before", log=self.log)
        self.assertNotEqual(first, second)
        with open(os.path.join(first, "project.drp"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "drp 1")
        with open(os.path.join(second, "project.drp"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "drp 2")
        self.assertTrue(os.path.exists(os.path.join(first, "live_snapshot.json")))

    def test_snapshot_only_rerun_keeps_the_earlier_one(self):
        first = RB.backup(self.cfg, "phase3_after", snapshot_only=True, log=self.log)
        second = RB.backup(self.cfg, "phase3_after", snapshot_only=True, log=self.log)
        self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
