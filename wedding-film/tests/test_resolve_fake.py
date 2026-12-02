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
        return True

    def IsRenderingInProgress(self):
        return False

    def GetRenderJobStatus(self, jid):
        return {"JobStatus": "Complete"}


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


if __name__ == "__main__":
    unittest.main()
