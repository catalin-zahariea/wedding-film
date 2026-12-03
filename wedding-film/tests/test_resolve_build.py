"""resolve_build against a fake Resolve: setup can be re-run, a build never stops half-way, the guard sees what a
rebuild would lose (and not the EDL's own values), titles can be re-run and undone and never lengthen the film.
The fake models only what these functions call: it proves the scripts' own logic, not Resolve's behaviour.
Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_resolve_undo import ST, FakeTimelineCase, Item, Media  # noqa: E402
from wf import resolve_build as RB  # noqa: E402
from wf import resolve_conn as RC  # noqa: E402


class BuildCase(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        self.cfg["mode"]["locked_in_place"] = False
        p = mock.patch.object(RC, "timelines", lambda p: {t.GetName(): t for t in [self.tl] + self.mp.created})
        p.start()
        self.addCleanup(p.stop)
        self.edl = {"name": "Highlight v2", "events": [
            {"track": "V1", "clip": "A001.mp4", "src_in": 2.0, "dur": 4.0, "rec": 0.0},
            {"track": "V1", "clip": "B001.mp4", "src_in": 1.0, "dur": 4.0, "rec": 4.0, "speed": 100.0},
            {"track": "A2", "clip": "song.wav", "src_in": 0.0, "dur": 8.0, "rec": 0.0, "volume": -3.0, "fade_in": 5}]}

    def build(self):
        tl = RB.build(self.cfg, self.edl, log=self.log)
        self.tl = tl
        return tl

    def guard(self):
        return RB.guard(self.cfg, self.edl, "v2", log=self.log)


class BuildTests(BuildCase):
    def test_missing_or_doubled_clip_creates_nothing(self):
        self.edl["events"].append({"track": "V1", "clip": "C404.mp4", "src_in": 0, "dur": 1, "rec": 8})
        with self.assertRaises(RC.ResolveError) as e:
            self.build()
        self.assertIn("C404.mp4", str(e.exception))
        self.assertEqual(self.mp.created, [])
        self.edl["events"].pop()
        self.mp.media.append(Media("m-a2", "A001.mp4"))            # the same name twice in the pool
        with self.assertRaises(RC.ResolveError):
            self.build()
        self.assertEqual(self.mp.created, [])

    def test_media_pool_walked_once(self):
        self.build()
        self.assertEqual(self.mp.walks, 1)

    def marker(self):
        return RB.building_marker_path(self.cfg, "Highlight v2")

    def test_build_that_fails_removes_its_timeline_so_the_rerun_works(self):
        self.mp.fail_after = 1                                       # Resolve refuses the second clip
        with self.assertRaises(RC.ResolveError) as refusal:
            self.build()
        self.assertIn("deleted again", str(refusal.exception))
        self.assertEqual(self.mp.created, [])
        self.assertFalse(os.path.exists(self.marker()))
        self.assertFalse(os.path.exists(RB.built_path(self.cfg, "Highlight v2")))
        self.mp.fail_after = None
        self.build()
        self.assertEqual([timeline.GetName() for timeline in self.mp.created], ["Highlight v2"])
        self.assertFalse(os.path.exists(self.marker()))
        self.assertTrue(os.path.exists(RB.built_path(self.cfg, "Highlight v2")))

    def test_leftover_that_cannot_be_deleted_is_named_as_one(self):
        self.mp.fail_after, self.mp.refuse_timeline_delete = 1, True
        with self.assertRaises(RC.ResolveError) as failed_build:
            self.build()
        self.assertIn("could NOT be deleted", str(failed_build.exception))
        self.mp.fail_after = None
        with self.assertRaises(RC.ResolveError) as refused_rerun:
            self.build()
        self.assertIn("half-built leftover", str(refused_rerun.exception))
        self.assertEqual(len(self.mp.created), 1)

    def test_killed_build_is_recognised_and_never_deleted_by_the_rerun(self):
        with mock.patch.object(RB.RI, "place_video", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.build()
        self.assertEqual(len(self.mp.created), 1)
        with self.assertRaises(RC.ResolveError) as refused_rerun:
            self.build()
        self.assertIn("half-built leftover", str(refused_rerun.exception))
        self.assertEqual(len(self.mp.created), 1)

    def test_finished_timeline_is_still_never_overwritten(self):
        self.build()
        with self.assertRaises(RC.ResolveError) as refused_rerun:
            self.build()
        self.assertIn("never overwrite", str(refused_rerun.exception))

    def test_locked_in_place_refuses_a_build_unless_told_the_film_is_new(self):
        self.cfg["mode"].update(locked_in_place=True, locked_reason="limiter on the main bus")
        with self.assertRaises(RC.ResolveError) as refusal:
            self.build()
        self.assertIn("limiter on the main bus", str(refusal.exception))
        self.assertEqual(self.mp.created, [])
        RB.build(self.cfg, self.edl, log=self.log, although_locked=True)
        self.assertEqual(len(self.mp.created), 1)


class GuardTests(BuildCase):
    def setUp(self):
        super().setUp()
        self.build()

    def item(self, track, kind="video"):
        return next(i for i in self.tl.items if i.kind == kind and i.track == track)

    def test_fresh_build_matches_including_its_own_volume(self):
        self.assertEqual(self.guard(), [])

    def test_sees_what_a_rebuild_would_lose(self):
        a = self.item(1)
        for change in (lambda: a.props.update({"ZoomX": 1.2}),               # punch-in
                       lambda: setattr(a, "speed", 80.0),
                       lambda: setattr(a, "src", a.src + 3),                  # slipped source
                       lambda: setattr(a, "color", "Orange"),
                       lambda: setattr(a, "enabled", False),
                       lambda: a.AddMarker(10, "Red", "note", "", 1, ""),
                       lambda: a.AddTransition({"type": "Cross Dissolve", "position": "start", "duration": 10}),
                       lambda: self.item(2, "audio").props.update({"AudioVolume": -6.0})):
            self.setUp()
            a = self.item(1)
            change()
            self.assertNotEqual(self.guard(), [], change)

    def test_skill_markers_are_labelled_but_still_refuse(self):
        self.item(2, "audio").AddMarker(50, "Sky", "bar 1", "", 1, self.cfg["resolve"]["marker_tag"] + ":beat")
        d = self.guard()
        self.assertEqual([x[0] for x in d], ["this skill (markers)"])

    def test_without_the_build_snapshot_falls_back_to_the_edl(self):
        os.remove(RB.built_path(self.cfg, "Highlight v2"))
        self.assertEqual(self.guard(), [])                          # EDL volume -3 dB is not a hand edit
        self.item(1).props["ZoomX"] = 1.2
        self.assertNotEqual(self.guard(), [])


class TitleTests(FakeTimelineCase):
    def setUp(self):
        super().setUp()
        self.tl.put(Item("video", 1, ST, 250, 0, self.clip_a))
        os.makedirs(os.path.join(self.tmp, "titles"))
        self.titles([{"id": "names", "t": 1.0, "dur": 50, "comp": "X:/names.comp"},
                     {"id": "date", "t": 3.0, "dur": 50, "comp": "X:/date.comp"}])
        self.end = self.tl.GetEndFrame()

    def titles(self, rows):
        with open(os.path.join(self.tmp, "titles", "titles.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f)

    def v3(self):
        return sorted((i.rec - ST, i.dur) for i in self.tl.items if i.track == 3)

    def test_rerun_replaces_and_undo_removes(self):
        RB.place_titles(self.cfg, "Highlight", log=self.log)
        self.assertEqual(self.v3(), [(25, 50), (75, 50)])
        RB.place_titles(self.cfg, "Highlight", log=self.log)        # re-run: replaced, not doubled
        self.assertEqual(self.v3(), [(25, 50), (75, 50)])
        RB.place_titles(self.cfg, "Highlight", ["date"], log=self.log)
        self.assertEqual(self.v3(), [(25, 50), (75, 50)])
        RB.titles_undo(self.cfg, "Highlight", log=self.log)          # newest run: "date" only
        self.assertEqual(self.v3(), [(25, 50)])
        RB.titles_undo(self.cfg, "Highlight", log=self.log)          # undo after undo: nothing
        self.assertEqual(self.v3(), [(25, 50)])
        self.assertEqual(self.tl.GetEndFrame(), self.end)

    def test_failed_move_is_deleted_and_reported(self):
        self.tl.fail_move = True
        with self.assertRaises(RC.ResolveError) as e:
            RB.place_titles(self.cfg, "Highlight", log=self.log)
        self.assertIn("move", str(e.exception))
        self.assertEqual(self.v3(), [])
        self.assertEqual(self.tl.GetEndFrame(), self.end)             # nothing left past the end of V1
        self.assertEqual(len(self.tl.items), 1)

    def test_comp_that_does_not_load_is_deleted(self):
        self.titles([{"id": "names", "t": 1.0, "dur": 50, "comp": "X:/bad.comp"}])
        with self.assertRaises(RC.ResolveError):
            RB.place_titles(self.cfg, "Highlight", log=self.log)
        self.assertEqual(len(self.tl.items), 1)

    def test_occupied_v3_is_left_alone(self):
        self.tl.put(Item("video", 3, ST + 30, 20, 0, self.clip_b))  # the user's own graphic
        with self.assertRaises(RC.ResolveError) as e:
            RB.place_titles(self.cfg, "Highlight", log=self.log)
        self.assertIn("names", str(e.exception))
        self.assertEqual(self.v3(), [(30, 20), (75, 50)])


class SetupTests(FakeTimelineCase):
    """A re-run of setup imports nothing twice."""

    def setUp(self):
        super().setUp()
        media = os.path.join(self.tmp, "media")
        for f in ("A/c1.mp4", "B/c2.mp4", "recorder/r1.wav"):
            os.makedirs(os.path.dirname(os.path.join(media, f)), exist_ok=True)
            open(os.path.join(media, f), "w").close()
        self.cfg["paths"]["media_root"] = media
        os.makedirs(os.path.join(self.tmp, "inventory"))
        with open(os.path.join(self.tmp, "inventory", "inventory.csv"), "w", encoding="utf-8") as f:
            f.write("camera,file,start_local\nA,A/c1.mp4,2026-06-01T15:00:00\nB,B/c2.mp4,2026-06-01T18:00:00\n")
        self.pool = Pool()
        project = SetupProject(self.cfg["resolve"]["project"], self.pool)

        class PM:
            def GetCurrentProject(self):
                return project

            def GetProjectListInCurrentFolder(self):
                return [project.GetName()]

        class R:
            def GetProjectManager(self):
                return PM()

        class DVR:
            def scriptapp(self, name):
                return R()

        p = mock.patch.object(RC, "_import_dvr", lambda cfg=None: DVR())
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(RC.PROJECT_ENV, None)

    def test_rerun_imports_nothing_twice(self):
        RB.setup(self.cfg, log=self.log)
        first = sorted(self.pool.paths())
        self.assertEqual(len(first), 3)
        RB.setup(self.cfg, log=self.log)
        self.assertEqual(sorted(self.pool.paths()), first)


class Bin:
    def __init__(self, name):
        self.name, self.subs, self.clips = name, [], []

    def GetName(self):
        return self.name

    def GetSubFolderList(self):
        return list(self.subs)

    def GetClipList(self):
        return list(self.clips)


class Clip:
    def __init__(self, path):
        self.path = path

    def GetName(self):
        return os.path.basename(self.path)

    def GetClipProperty(self, k):
        return self.path if k == "File Path" else ""


class Pool:
    def __init__(self):
        self.root = self.cur = Bin("Master")

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, parent, name):
        b = Bin(name)
        parent.subs.append(b)
        return b

    def SetCurrentFolder(self, f):
        self.cur = f
        return True

    def ImportMedia(self, paths):
        got = [Clip(p) for p in paths]
        self.cur.clips.extend(got)
        return got

    def paths(self, b=None):
        b = b or self.root
        return [c.path for c in b.clips] + [p for s in b.subs for p in self.paths(s)]


class SetupProject:
    def __init__(self, name, pool):
        self.name, self.pool = name, pool

    def GetName(self):
        return self.name

    def SetSettings(self, s):
        return True

    def GetMediaPool(self):
        return self.pool


if __name__ == "__main__":
    unittest.main()
