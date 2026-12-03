"""Resolve-side safety rules checked against a small fake of the Resolve API (no Resolve needed).

- every script acts on one named project and refuses, never switches, when another one is open;
- `wfrun.py --project <name>` names that project (for the throwaway test project);
- a test delivery setup never touches the real delivery jobs;
- a delivery job recreated by the range reset gets the same full settings as delivery-setup gives it.

The fake only models what these modules call; it proves the scripts' own logic, not Resolve's behaviour.
Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from wf import config  # noqa: E402
from wf import resolve_conn as RC  # noqa: E402
from wf import resolve_render as RR  # noqa: E402
import wfrun  # noqa: E402

EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")


class FakeTimeline:
    def __init__(self, name, st=90000, en=90000 + 25 * 600):
        self.name, self.st, self.en = name, st, en

    def GetName(self):
        return self.name

    def GetStartFrame(self):
        return self.st

    def GetEndFrame(self):
        return self.en


class FakeProject:
    def __init__(self, name, timelines=()):
        self.name = name
        self.tls = [FakeTimeline(n) for n in timelines]
        self.current_tl = None
        self.settings = {}
        self.fmt = None
        self.jobs = []
        self.next_id = 1
        self.started = []
        self.status = {}
        self.render_mode = "complete"       # complete | fail | hang | silent (Complete, no file) | lag (slow start)
        self.lagging = {}
        self.rendering = False
        self.stopped = 0

    def GetName(self):
        return self.name

    def GetTimelineCount(self):
        return len(self.tls)

    def GetTimelineByIndex(self, i):
        return self.tls[i - 1]

    def SetCurrentTimeline(self, tl):
        self.current_tl = tl
        return True

    def GetRenderCodecs(self, container):
        return {"H.265": "H265", "H.264": "H264"}

    def SetCurrentRenderFormatAndCodec(self, container, codec):
        self.fmt = (container, codec)
        return True

    def GetCurrentRenderFormatAndCodec(self):
        return {"format": self.fmt[0], "codec": self.fmt[1]} if self.fmt else {}

    def SetRenderSettings(self, s):
        self.settings.update(s)
        return True

    def AddRenderJob(self):
        s = self.settings
        jid = "job%d" % self.next_id
        self.next_id += 1
        tl = self.current_tl
        self.jobs.append({"JobId": jid, "OutputFilename": s.get("CustomName", "") + ".mp4", "TargetDir": s.get("TargetDir"),
                          "MarkIn": s.get("MarkIn", tl.st) if not s.get("SelectAllFrames") else tl.st,
                          "MarkOut": s.get("MarkOut", tl.en - 1) if not s.get("SelectAllFrames") else tl.en - 1,
                          "TimelineName": tl.name, "_settings": dict(s), "_format": self.fmt})
        return jid

    def GetRenderJobList(self):
        return [dict(j) for j in self.jobs]

    def DeleteRenderJob(self, jid):
        n = len(self.jobs)
        self.jobs = [j for j in self.jobs if j["JobId"] != jid]
        return len(self.jobs) < n

    def StartRendering(self, jobs, isInteractiveMode=False):
        self.started.append(list(jobs))
        for jid in jobs:
            j = next(x for x in self.jobs if x["JobId"] == jid)
            if self.render_mode == "lag":            # IsRenderingInProgress() never says so; the status does
                self.lagging[jid] = 6
                self.status[jid] = {"JobStatus": "Ready"}
                continue
            if self.render_mode == "hang":
                self.status[jid] = {"JobStatus": "Rendering", "CompletionPercentage": 40}
                self.rendering = True
                continue
            if self.render_mode != "silent" and j["TargetDir"]:
                os.makedirs(j["TargetDir"], exist_ok=True)
                with open(os.path.join(j["TargetDir"], j["OutputFilename"]), "w", encoding="utf-8") as f:
                    f.write("new render" if self.render_mode == "complete" else "partial")
            self.status[jid] = ({"JobStatus": "Failed", "Error": "disk full"} if self.render_mode == "fail"
                                else {"JobStatus": "Complete"})
        return True

    def StopRendering(self):
        self.stopped += 1
        self.rendering = False
        for st in self.status.values():
            if st["JobStatus"] == "Rendering":
                st["JobStatus"] = "Cancelled"

    def IsRenderingInProgress(self):
        return self.rendering

    def GetRenderJobStatus(self, jid):
        if jid in self.lagging:
            self.lagging[jid] -= 1
            n = self.lagging[jid]
            if n > 3:
                return {"JobStatus": "Ready"}
            if n > 0:
                return {"JobStatus": "Rendering", "CompletionPercentage": 50}
            del self.lagging[jid]
            j = next(x for x in self.jobs if x["JobId"] == jid)
            with open(os.path.join(j["TargetDir"], j["OutputFilename"]), "w", encoding="utf-8") as f:
                f.write("new render")
            self.status[jid] = {"JobStatus": "Complete"}
        return dict(self.status.get(jid, {"JobStatus": "Ready"}))


class FakePM:
    def __init__(self, projects, current):
        self.projects = {p.name: p for p in projects}
        self.current = self.projects.get(current)
        self.loads = []

    def GetCurrentProject(self):
        return self.current

    def LoadProject(self, name):
        self.loads.append(name)
        self.current = self.projects.get(name)
        return self.current

    def SaveProject(self):
        return True

    def GetProjectListInCurrentFolder(self):
        return list(self.projects)

    def CreateProject(self, name):
        if name in self.projects:
            return None
        self.projects[name] = self.current = FakeProject(name)
        self.created = name
        return self.current


class FakeResolve:
    def __init__(self, pm):
        self.pm = pm

    def GetProjectManager(self):
        return self.pm

    def OpenPage(self, page):
        return True


class FakeDVR:
    def __init__(self, resolve):
        self.resolve = resolve

    def scriptapp(self, name):
        return self.resolve


class SetupReached(Exception):
    """Raised by the fake when setup gets past choosing its project (the rest of setup isn't modelled)."""


FakeProject.SetSettings = lambda self, s: (_ for _ in ()).throw(SetupReached(self.name))


class FakeResolveCase(unittest.TestCase):
    """Patches the Resolve import, the env var and sleeps; cfg's work root is a temp folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config.load(EXAMPLE)
        self.cfg["paths"]["work_root"] = self.tmp.name
        self.working = FakeProject(self.cfg["resolve"]["project"], ["Highlight", "Trailer", "Cerimonia"])
        self.throwaway = FakeProject("throwaway test", ["Highlight", "Trailer", "Cerimonia"])
        self.pm = FakePM([self.working, self.throwaway], current="throwaway test")
        patches = [mock.patch.object(RC, "_import_dvr", lambda cfg=None: FakeDVR(FakeResolve(self.pm))),
                   mock.patch.dict(os.environ, {}, clear=False),
                   mock.patch.object(RR.time, "sleep", lambda s: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(RC.PROJECT_ENV, None)

    def tearDown(self):
        self.tmp.cleanup()

    def log(self, *a):
        pass


class ProjectTargetTests(FakeResolveCase):
    def test_refuses_other_open_project_and_never_switches(self):
        with self.assertRaises(RC.ResolveError) as e:
            RC.connect(self.cfg, log=self.log)
        self.assertIn("Nothing was changed", str(e.exception))
        self.assertEqual(self.pm.loads, [])
        self.assertIs(self.pm.current, self.throwaway)

    def test_named_project_override_acts_on_it(self):
        os.environ[RC.PROJECT_ENV] = "throwaway test"
        r, pm, p = RC.connect(self.cfg, log=self.log)
        self.assertIs(p, self.throwaway)
        self.assertEqual(self.pm.loads, [])

    def test_configured_project_open(self):
        self.pm.current = self.working
        self.assertIs(RC.connect(self.cfg, log=self.log)[2], self.working)

    def test_load_only_when_asked(self):
        r, pm, p = RC.connect(self.cfg, load=True, log=self.log)
        self.assertIs(p, self.working)
        self.assertEqual(self.pm.loads, [self.cfg["resolve"]["project"]])

    def test_unset_project_uses_open_one(self):
        self.cfg["resolve"]["project"] = ""
        self.assertIs(RC.connect(self.cfg, log=self.log)[2], self.throwaway)

    def test_backup_refuses_instead_of_loading(self):
        from wf import resolve_backup
        with self.assertRaises(RC.ResolveError):
            resolve_backup.backup(self.cfg, "phase1_before", log=self.log)
        self.assertEqual(self.pm.loads, [])

    def test_setup_never_switches_to_an_existing_project(self):
        from wf import resolve_build
        with self.assertRaises(RC.ResolveError):
            resolve_build.setup(self.cfg, log=self.log)                 # the working project exists, throwaway open
        self.assertEqual(self.pm.loads, [])
        self.assertIs(self.pm.current, self.throwaway)

    def test_setup_creates_only_from_the_empty_default(self):
        from wf import resolve_build
        self.cfg["resolve"]["project"] = "new wedding"
        with self.assertRaises(RC.ResolveError):
            resolve_build.setup(self.cfg, log=self.log)                 # a user project is open: refuse
        self.assertNotIn("new wedding", self.pm.projects)
        self.pm.current = FakeProject(resolve_build.UNTITLED)
        with self.assertRaises(SetupReached) as e:
            resolve_build.setup(self.cfg, log=self.log)
        self.assertEqual(str(e.exception), "new wedding")

    def test_setup_uses_the_open_named_project(self):
        from wf import resolve_build
        os.environ[RC.PROJECT_ENV] = "throwaway test"
        with self.assertRaises(SetupReached) as e:
            resolve_build.setup(self.cfg, log=self.log)
        self.assertEqual(str(e.exception), "throwaway test")
        self.assertEqual(self.pm.loads, [])

    def test_wfrun_takes_project_flag(self):
        argv = ["wfrun.py", "resolve_backup", "--config", "c.toml", "--project", "throwaway test", "--tag", "t"]
        self.assertEqual(wfrun.take_project(argv),
                         (["wfrun.py", "resolve_backup", "--config", "c.toml", "--tag", "t"], "throwaway test"))
        self.assertEqual(wfrun.take_project(["wfrun.py", "x", "--project=a b"]), (["wfrun.py", "x"], "a b"))
        self.assertEqual(wfrun.take_project(["wfrun.py", "x"]), (["wfrun.py", "x"], None))


class DeliveryJobTests(FakeResolveCase):
    def setUp(self):
        super().setUp()
        self.pm.current = self.working

    def real_jobs(self):
        return [j for j in self.working.jobs if not os.path.splitext(j["OutputFilename"])[0].endswith(RR.TEST_SUFFIX)]

    def test_unsupported_codec_refused_before_any_job_is_touched(self):
        RR.delivery_setup(self.cfg, log=self.log)
        before = [j["JobId"] for j in self.working.jobs]
        self.cfg["delivery"]["codec"] = "prores"
        with self.assertRaises(RC.ResolveError):
            RR.delivery_setup(self.cfg, log=self.log)
        with self.assertRaises(RC.ResolveError):
            RR.delivery_reset_range(self.cfg, self.cfg["deliverables"][0]["key"], log=self.log)
        self.assertEqual([j["JobId"] for j in self.working.jobs], before)

    def test_setup_says_which_delivery_settings_it_does_not_apply(self):
        self.cfg["delivery"].update(bitrate="20000k", letterbox=True, audio_bitrate_kbps=256)
        said = []
        RR.delivery_setup(self.cfg, log=said.append)
        notes = [line for line in said if line.startswith("NOTE: ")]
        self.assertEqual(len(notes), 3)
        self.assertTrue(any("delivery.bitrate 20000k" in note for note in notes))
        self.assertTrue(any("delivery.audio_bitrate_kbps 256" in note for note in notes))
        self.assertTrue(any("delivery.letterbox" in note for note in notes))

    def test_defaults_leave_only_the_audio_rate_note(self):
        self.cfg["delivery"].update(bitrate="auto", letterbox=False, audio_codec="aac")
        self.assertEqual(len(RR.unapplied_delivery_settings(self.cfg)), 1)
        self.cfg["delivery"]["audio_codec"] = "lpcm"
        self.assertEqual(RR.unapplied_delivery_settings(self.cfg), [])

    def test_test_setup_leaves_real_jobs(self):
        real = RR.delivery_setup(self.cfg, log=self.log)
        before = [j["JobId"] for j in self.working.jobs]
        self.assertEqual(len(real), len(self.cfg["deliverables"]))
        test = RR.delivery_setup(self.cfg, test=True, log=self.log)
        self.assertEqual([j["JobId"] for j in self.working.jobs], before)       # real jobs kept, test jobs gone
        self.assertEqual(self.working.started, [test])                          # only the test jobs rendered
        self.assertTrue(all(j not in before for j in test))

    def test_test_jobs_are_not_delivery_jobs(self):
        RR.delivery_setup(self.cfg, log=self.log)
        d = self.cfg["deliverables"][0]
        self.working.current_tl = self.working.tls[0]
        self.working.SetRenderSettings(RR.delivery_settings(self.cfg, d, 0, 1000, test=True))
        self.working.AddRenderJob()                                             # a test job left behind by a crash
        keys = sorted(dd["key"] for j, dd in RR.delivery_jobs(self.working, self.cfg))
        self.assertEqual(keys, sorted(x["key"] for x in self.cfg["deliverables"]))
        self.assertEqual(len(RR.delivery_jobs(self.working, self.cfg, test=True)), 1)

    def test_reset_range_recreates_full_settings(self):
        RR.delivery_setup(self.cfg, log=self.log)
        first = {j["TimelineName"]: j for j in self.real_jobs()}
        self.working.SetRenderSettings({"FormatWidth": 640, "FormatHeight": 360, "FrameRate": 50.0, "AudioBitDepth": 24,
                                        "AudioSampleRate": 44100, "EncodingProfile": "High"})   # a later check render
        self.working.SetCurrentRenderFormatAndCodec("TIFF", "RGB8")
        RR.delivery_reset_range(self.cfg, "highlight", log=self.log)
        again = {j["TimelineName"]: j for j in self.real_jobs()}
        self.assertEqual(len(self.real_jobs()), len(self.cfg["deliverables"]))
        self.assertNotEqual(again["Highlight"]["JobId"], first["Highlight"]["JobId"])
        self.assertEqual(again["Highlight"]["_settings"], first["Highlight"]["_settings"])
        self.assertEqual(again["Highlight"]["_format"], first["Highlight"]["_format"])
        self.assertTrue(all(x["full_range"] for x in RR.delivery_check(self.cfg, log=self.log)))


class RenderTests(FakeResolveCase):
    """Waits end, failures raise, our jobs and settings never stay behind, a killed run is cleaned up next time,
    and a delivery render never leaves the user without a deliverable."""

    def setUp(self):
        super().setUp()
        self.pm.current = self.working
        self.working.fmt = ("mp4", "H265")                  # the user's own render format
        self.out = os.path.join(self.tmp.name, "checks")

    def assert_clean(self, queue_before=()):
        self.assertEqual([j["JobId"] for j in self.working.jobs], list(queue_before))
        self.assertEqual(self.working.fmt, ("mp4", "H265"))
        self.assertTrue(self.working.settings.get("SelectAllFrames"))   # no 1-frame range left behind
        self.assertTrue(self.working.settings.get("ExportVideo"))
        self.assertFalse(os.path.exists(RR._pending_path(self.cfg)))

    def test_frames_put_back_format_and_range(self):
        got = RR.frames(self.cfg, "Highlight", self.out, [10, 20], log=self.log)
        self.assertEqual(len(got), 2)
        self.assert_clean()

    def test_audio_check_restores_picture_and_format(self):
        RR.audio_check(self.cfg, "Highlight", self.out, "hl_audio", log=self.log)
        self.assert_clean()

    def test_timeout_stops_our_render_and_cleans_up(self):
        self.working.render_mode = "hang"
        with self.assertRaises(RC.ResolveError) as e:
            RR.frames(self.cfg, "Highlight", self.out, [10], log=self.log, timeout=5)
        self.assertIn("not finished", str(e.exception))
        self.assertEqual(self.working.stopped, 1)
        self.assert_clean()

    def test_timeout_leaves_someone_elses_render_alone(self):
        self.working.rendering = True                       # the user's own render is going
        with self.assertRaises(RC.ResolveError) as e:
            RR.frames(self.cfg, "Highlight", self.out, [10], log=self.log, timeout=5)
        self.assertIn("not one of ours", str(e.exception))
        self.assertEqual(self.working.stopped, 0)

    def test_failed_job_raises_with_resolve_error_text(self):
        self.working.render_mode = "fail"
        with self.assertRaises(RC.ResolveError) as e:
            RR.segments(self.cfg, "Highlight", self.out, [("seg", 100, 200)], log=self.log)
        self.assertIn("disk full", str(e.exception))
        self.assert_clean()

    def test_killed_run_is_cleaned_up_by_the_next_render(self):
        self.working.current_tl = self.working.tls[0]
        jid = self.working.AddRenderJob()                   # a check job a killed run left queued
        RR._write_pending(self.cfg, [jid], {"format": "mp4", "codec": "H265"})
        self.working.fmt = ("TIFF", "RGB8")
        RR.frames(self.cfg, "Highlight", self.out, [10], log=self.log)
        self.assert_clean()

    def test_recover_waits_while_that_render_is_still_going(self):
        self.working.current_tl = self.working.tls[0]
        jid = self.working.AddRenderJob()
        self.working.status[jid] = {"JobStatus": "Rendering"}
        RR._write_pending(self.cfg, [jid], {"format": "mp4", "codec": "H265"})
        with self.assertRaises(RC.ResolveError):
            RR.frames(self.cfg, "Highlight", self.out, [10], log=self.log)
        self.assertEqual([j["JobId"] for j in self.working.jobs], [jid])

    def old_deliverable(self, key="highlight"):
        RR.delivery_setup(self.cfg, log=self.log)
        j = next(j for j, d in RR.delivery_jobs(self.working, self.cfg) if d["key"] == key)
        f = os.path.join(j["TargetDir"], j["OutputFilename"])
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("old render")
        return f

    def read(self, f):
        with open(f, encoding="utf-8") as fh:
            return fh.read()

    def test_delivery_render_keeps_the_previous_version(self):
        f = self.old_deliverable()
        RR.delivery_render(self.cfg, ["highlight"], log=self.log)
        self.assertEqual(self.read(f), "new render")
        self.assertEqual(self.read(os.path.splitext(f)[0] + ".prev.mp4"), "old render")
        self.assertFalse(os.path.exists(RR._pending_path(self.cfg)))

    def test_failed_delivery_render_puts_the_old_file_back(self):
        f = self.old_deliverable()
        for mode in ("fail", "silent"):
            self.working.render_mode = mode
            with self.assertRaises(RC.ResolveError):
                RR.delivery_render(self.cfg, ["highlight"], log=self.log)
            self.assertEqual(self.read(f), "old render")
            self.assertFalse(os.path.exists(os.path.splitext(f)[0] + ".prev.mp4"))

    def test_slow_start_is_waited_for(self):
        f = self.old_deliverable()
        self.working.render_mode = "lag"
        RR.delivery_render(self.cfg, ["highlight"], log=self.log)
        self.assertEqual(self.read(f), "new render")

    def test_locked_old_file_puts_back_the_ones_already_moved(self):
        keys = [d["key"] for d in self.cfg["deliverables"]][:2]
        files = [self.old_deliverable(k) for k in keys]
        real = os.rename

        def rename(a, b):
            if a == files[1]:
                raise PermissionError("in use")
            return real(a, b)
        with mock.patch.object(RR.os, "rename", rename):
            with self.assertRaises(RC.ResolveError):
                RR.delivery_render(self.cfg, keys, log=self.log)
        self.assertEqual([self.read(f) for f in files], ["old render", "old render"])
        self.assertFalse(any(x.endswith(".prev.mp4") for x in os.listdir(os.path.dirname(files[0]))))

    def test_recover_keeps_a_file_whose_job_was_cleared(self):
        f = self.old_deliverable()
        prev = os.path.splitext(f)[0] + ".prev.mp4"
        os.rename(f, prev)
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("new render")                                  # finished after the run was killed
        RR._write_pending(self.cfg, [], {"format": "mp4", "codec": "H265"}, [{"job": "gone", "file": f, "prev": prev}])
        RR.recover(self.cfg, self.working, log=self.log)
        self.assertEqual(self.read(f), "new render")
        self.assertEqual(self.read(prev), "old render")

    def test_users_job_with_a_longer_name_is_not_a_delivery_job(self):
        RR.delivery_setup(self.cfg, log=self.log)
        d = self.cfg["deliverables"][0]
        self.working.current_tl = self.working.tls[0]
        self.working.SetRenderSettings({"CustomName": RR._output_name(self.cfg, d) + " extended cut", "TargetDir": None})
        mine = self.working.AddRenderJob()
        RR.delivery_setup(self.cfg, log=self.log)
        self.assertIn(mine, [j["JobId"] for j in self.working.jobs])


if __name__ == "__main__":
    unittest.main()
