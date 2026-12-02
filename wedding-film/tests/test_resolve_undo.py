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

EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")
ST = 90000                                    # timeline start frame (01:00:00:00 at 25 fps)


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

    # getters used by item_info / find / clips
    def GetUniqueId(self): return self.id
    def GetName(self): return self.media.name
    def GetStart(self): return self.rec
    def GetEnd(self): return self.rec + self.dur
    def GetDuration(self): return self.dur
    def GetLeftOffset(self): return self.src
    def GetRightOffset(self): return 0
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


class Timeline:
    def __init__(self, name="Highlight"):
        self.name, self.items, self.deletes, self.appends = name, [], 0, 0

    def GetName(self): return self.name
    def GetStartFrame(self): return ST
    def GetTrackCount(self, kind): return 6

    def GetItemListInTrack(self, kind, track):
        return sorted((i for i in self.items if i.kind == kind and i.track == track), key=lambda i: i.rec)

    def DeleteClips(self, items, ripple=False):
        self.deletes += 1
        ids = {i.id for i in items}
        self.items = [i for i in self.items if i.id not in ids]
        return True

    def add(self, item):
        clash = [i for i in self.items if i.kind == item.kind and i.track == item.track
                 and i.rec < item.rec + item.dur and item.rec < i.rec + i.dur]
        if clash:
            return None                      # Resolve: items on one track can't overlap, the append fails
        self.items.append(item)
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

    def GetRootFolder(self):
        return Folder(self.media)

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
