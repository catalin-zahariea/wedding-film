"""Offline library checks on small synthetic inputs (no media, no Resolve).

Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from wf import clocksync, config, grade, music, qc, snapshot  # noqa: E402

SCIPY_INSTALLED = importlib.util.find_spec("scipy") is not None
EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")


def straight_line_tone_curve():
    linear_interpolate = types.ModuleType("scipy.interpolate")
    linear_interpolate.PchipInterpolator = lambda x, y: (lambda values: np.interp(values, x, y))
    scipy_stand_in = types.ModuleType("scipy")
    scipy_stand_in.interpolate = linear_interpolate
    return mock.patch.dict(sys.modules, {"scipy": scipy_stand_in, "scipy.interpolate": linear_interpolate})


def shots_with_faces(shot_count=6):
    rng = np.random.default_rng(7)
    shots = []
    for _ in range(shot_count):
        grey = rng.uniform(0.03, 0.93, (6000, 1)) * np.ones(3) + rng.normal(0, 0.02, (6000, 3))
        skin = np.array([0.60, 0.42, 0.33]) * rng.uniform(0.85, 1.15, (1500, 1))
        shots.append(np.clip(np.concatenate([grey, skin]), 0, 1).reshape(1, -1, 3))
    return shots


class FaceLumaTargetTests(unittest.TestCase):
    def setUp(self):
        interpolator = straight_line_tone_curve()
        interpolator.start()
        self.addCleanup(interpolator.stop)
        self.shots = shots_with_faces()
        self.reference = grade.reference_stats(self.shots)
        self.targets = config.load(EXAMPLE)["grade"]["targets"]
        self.without_target = self.fit_look()

    def fit_look(self, **options):
        return grade.fit_look(self.shots, np.array(self.reference["pf_median"]), self.reference, self.targets,
                              log=lambda *a: None, **options)[1]

    def test_without_a_target_the_mids_follow_the_reference(self):
        self.assertEqual(self.without_target["face_shift"], 0.0)
        self.assertFalse(self.without_target["face_limited"])

    def test_faces_land_on_a_brighter_and_on_a_darker_target(self):
        for change in (0.04, -0.04):
            wanted = self.without_target["faces"] + change
            fitted = self.fit_look(face_target=wanted)
            self.assertAlmostEqual(fitted["faces"], wanted, delta=0.005)
            self.assertFalse(fitted["face_limited"])

    def test_a_target_far_from_the_reference_is_reported_not_forced(self):
        fitted = self.fit_look(face_target=self.without_target["faces"] + 0.30)
        self.assertTrue(fitted["face_limited"])
        self.assertEqual(abs(fitted["face_shift"]), grade.FACE_SHIFT_MAX)
        self.assertGreater(fitted["faces"], self.without_target["faces"])

    def test_shots_that_show_no_faces_do_not_steer_the_target(self):
        fitted = self.fit_look(face_target=self.without_target["faces"] + 0.04, face_frames=[False] * len(self.shots))
        self.assertEqual(fitted["face_shift"], 0.0)
        self.assertEqual(fitted["ours_pf"], self.without_target["ours_pf"])


class DeliveryBitrateTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(EXAMPLE)

    def checks(self, video_mbps, audio_kbps, audio_codec="aac"):
        measured = {"video": {"mbps": video_mbps}, "audio": {"codec": audio_codec, "kbps": audio_kbps}}
        return {name: passed for name, passed, detail in qc.delivery_bitrate_checks(self.cfg, measured)}

    def test_bitrate_setting_is_read_in_megabits(self):
        self.assertIsNone(qc.bitrate_limit_mbps("auto"))
        self.assertEqual(qc.bitrate_limit_mbps("20000k"), 20.0)
        self.assertEqual(qc.bitrate_limit_mbps("12M"), 12.0)
        self.assertEqual(qc.bitrate_limit_mbps("8000000"), 8.0)

    def test_automatic_video_rate_is_not_checked(self):
        self.cfg["delivery"]["bitrate"] = "auto"
        self.assertNotIn("video bitrate", self.checks(10.2, 317))

    def test_video_over_the_configured_limit_fails(self):
        self.cfg["delivery"]["bitrate"] = "8000k"
        self.assertTrue(self.checks(7.9, 317)["video bitrate"])
        self.assertFalse(self.checks(10.2, 317)["video bitrate"])

    def test_audio_rate_is_checked_against_the_config(self):
        self.cfg["delivery"]["audio_bitrate_kbps"] = 320
        self.assertTrue(self.checks(10.2, 317)["audio bitrate"])
        self.assertFalse(self.checks(10.2, 192)["audio bitrate"])

    def test_audio_rate_unknown_or_not_aac_is_not_checked(self):
        self.assertNotIn("audio bitrate", self.checks(10.2, 0))
        self.assertNotIn("audio bitrate", self.checks(10.2, 2304, audio_codec="pcm_s24le"))


class WarmTimeGroupTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(EXAMPLE)
        self.warm_cast = np.full((500, 3), [0.60, 0.50, 0.40])

    def gains(self, group, warm_groups):
        return grade.initial_wb(self.warm_cast, group, 0.5, 0.2, warm_groups)

    def test_groups_come_from_the_flag_not_from_their_names(self):
        self.assertEqual(grade.warm_time_groups(self.cfg), ["golden", "night"])
        self.cfg["time_groups"] = [{"name": "giorno", "until": "19:00", "warm": False},
                                   {"name": "tramonto", "until": "21:00", "warm": True},
                                   {"name": "golden", "warm": False}]
        self.assertEqual(grade.warm_time_groups(self.cfg), ["tramonto"])

    def test_flagged_group_keeps_more_of_its_warmth(self):
        neutral_pull, warm_pull = self.gains("giorno", ["tramonto"]), self.gains("tramonto", ["tramonto"])
        self.assertLess(neutral_pull[0], warm_pull[0])
        self.assertLess(warm_pull[0], 1.0)
        self.assertGreater(neutral_pull[2], warm_pull[2])

    def test_a_group_named_golden_gets_nothing_from_its_name(self):
        self.assertEqual(grade.initial_wb(self.warm_cast, "golden", 0.5, 0.2), grade.initial_wb(self.warm_cast, "giorno", 0.5, 0.2))
        self.assertEqual(grade.initial_wb(self.warm_cast, "night", 0.5, 0.2), grade.initial_wb(self.warm_cast, "giorno", 0.5, 0.2))


class GradeTests(unittest.TestCase):
    def test_identity_cdl(self):
        x = np.random.default_rng(0).random((100, 3))
        c = {"slope": [1, 1, 1], "offset": 0.0, "power": 1.0, "sat": 1.0}
        self.assertTrue(np.allclose(grade.cdl(x, c), x))
        self.assertEqual(grade.clamp_share(x, c), 0.0)

    def test_clamp_detects_negative_offset(self):
        x = np.linspace(0, 1, 3000).repeat(3).reshape(-1, 3)
        c = {"slope": [1, 1, 1], "offset": -0.05, "power": 0.5, "sat": 1.0}
        self.assertAlmostEqual(grade.clamp_share(x, c), 0.05, delta=0.002)
        fixed = grade.enforce_floor(x, c, 0.005)
        self.assertLessEqual(grade.clamp_share(x, fixed), 0.005)

    @unittest.skipUnless(SCIPY_INSTALLED, "scipy not installed")
    def test_refit_respects_power_floor(self):
        rng = np.random.default_rng(1)
        x = np.clip(rng.normal(0.45, 0.2, (20000, 3)), 0, 1)
        c = {"slope": [1, 1, 1], "offset": 0.0, "power": 1.0, "sat": 1.0}
        sl, of, pw = grade.refit(x, c, np.array([0.02, 0.42, 0.95]), power_min=0.8)
        self.assertGreaterEqual(pw, 0.8)
        self.assertGreaterEqual(of, -0.08)

    def test_cube_roundtrip_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "id.cube")
            grade.write_cube(p, lambda v: v, "identity", n=9)
            cube = grade.read_cube(p)
            x = np.random.default_rng(2).random((50, 3))
            self.assertTrue(np.allclose(grade.apply_cube(x, cube), x, atol=1e-5))

    def test_hsv_roundtrip(self):
        x = np.random.default_rng(3).random((200, 3))
        self.assertTrue(np.allclose(grade.hsv2rgb(*grade.rgb2hsv(x)), x, atol=1e-9))

    def test_per_frame_not_pooled(self):
        # two flat frames, one dark and one bright: per-frame IQR is ~0, pooled IQR is large
        dark, bright = np.full((10, 10, 3), 0.2), np.full((10, 10, 3), 0.8)
        self.assertLess(grade.pf_iqr([dark, bright]), 1e-9)


class ClockTests(unittest.TestCase):
    def test_ncc_finds_offset(self):
        rng = np.random.default_rng(4)
        sig = rng.standard_normal(20000).astype(np.float32)
        tpl = sig[7000:9000].copy()
        sc = clocksync.ncc(tpl, sig, np.ones_like(sig))
        self.assertEqual(int(np.argmax(sc)), 7000)

    def test_ncc_ignores_gaps(self):
        rng = np.random.default_rng(5)
        sig = rng.standard_normal(20000).astype(np.float32)
        valid = np.ones_like(sig)
        valid[7000:9000] = 0
        sc = clocksync.ncc(sig[7000:9000].copy(), sig, valid)
        self.assertEqual(sc[7000], 0)

    def test_ncc_silent_reference_scores_zero(self):
        # a loud float32 reference with a near-silent stretch marked as real audio: the old float32 running
        # sums lost that stretch's variance and scored above 1 there (found on a real wedding: up to 90,000)
        rng = np.random.default_rng(6)
        loud = (100 * rng.standard_normal(400000)).astype(np.float32)
        quiet = np.zeros(40000, np.float32)
        quiet[::997] = 1e-3
        sig = np.concatenate([loud, quiet, loud[:40000]])
        sc = clocksync.ncc(rng.standard_normal(3000).astype(np.float32), sig, np.ones_like(sig))
        self.assertLessEqual(float(sc.max()), 1.0)
        self.assertEqual(float(np.abs(sc[401000:437000]).max()), 0.0)

    def test_ncc_zero_filled_reference_scores_zero(self):
        rng = np.random.default_rng(8)
        sig = rng.standard_normal(30000)
        sig[10000:20000] = 0            # zero-filled but marked valid
        sc = clocksync.ncc(rng.standard_normal(2000), sig, np.ones_like(sig))
        self.assertEqual(float(np.abs(sc[10000:18000]).max()), 0.0)
        self.assertLessEqual(float(sc.max()), 1.0)

    def test_match_needs_a_competitor(self):
        # everything but the best place gated: no ratio, so no false "infinite ratio" match
        rng = np.random.default_rng(9)
        sig = np.zeros(20000)
        sig[5000:7000] = rng.standard_normal(2000)
        valid = np.zeros_like(sig)
        valid[5000:7000] = 1
        m = clocksync.match(sig[5000:7000].copy(), sig, valid)
        self.assertEqual(m[0], 5000)
        self.assertEqual(m[2], 0.0)

    def test_offsets_all_disagree(self):
        # median 5.05 lies more than 2 s from every match: used to crash with max() of an empty list
        r = clocksync.summarise_offsets([0.0, 0.1, 10.0, 10.1], 0.3)
        self.assertIsNone(r["offset_s"])
        self.assertTrue(r["spread_warning"])
        self.assertEqual(r["candidates_s"], [0.0, 0.1, 10.0, 10.1])

    def test_offsets_agree(self):
        r = clocksync.summarise_offsets([3.0, 3.1, 3.2, 40.0], 0.3)
        self.assertAlmostEqual(r["offset_s"], 3.15)
        self.assertEqual(r["agreeing"], 3)
        self.assertEqual(r["outliers_s"], [40.0])
        self.assertFalse(r["spread_warning"])
        self.assertIsNone(clocksync.summarise_offsets([], 0.3)["offset_s"])

    def test_classify_recorder_starts(self):
        x = np.arange(0, 3600, 240.0)
        T = 1e6
        self.assertEqual(clocksync.classify_starts(x, T + 0.01 * (x % 2))["status"], "steady")
        drift = clocksync.classify_starts(x, T + 60e-6 * x)                 # 60 ppm, 0.2 s over the hour
        self.assertEqual(drift["status"], "drift")
        self.assertAlmostEqual(drift["rate_ppm"], 60, delta=1)
        drop = clocksync.classify_starts(x, T + 0.6 * np.floor(x / 30))     # 0.6 s lost every 30 s ("2 %")
        self.assertEqual(drop["status"], "dropouts")
        self.assertAlmostEqual(drop["start"], T)
        step = clocksync.classify_starts(x, T + 0.5 * (x > 1800))           # one jump half-way
        self.assertEqual(step["status"], "steps")
        y = T + 0.0 * x
        y[3] += 500                                                         # one false match far away
        self.assertEqual(clocksync.classify_starts(x, y)["status"], "steady")
        self.assertEqual(clocksync.classify_starts([], [])["status"], "unmatched")

    def test_recorder_dropouts_segment_map(self):
        fps = clocksync.FPS
        rng = np.random.default_rng(7)
        tl = rng.standard_normal(1200 * fps).astype(np.float32)
        parts, pos = [], 100 * fps
        while sum(len(p) for p in parts) < 900 * fps:
            parts.append(tl[pos:pos + 30 * fps])
            pos += 30 * fps + int(0.6 * fps)
        rec = np.concatenate(parts)[:900 * fps]
        rec = rec + 0.5 * rng.standard_normal(len(rec)).astype(np.float32)
        t0s = 1e6
        r = clocksync.sync_recorder(rec, t0s, tl, np.ones_like(tl), 1.5)
        self.assertEqual(r["status"], "dropouts")
        self.assertGreaterEqual(len(r["windows"]), 4)
        self.assertAlmostEqual(r["segment_jump_median_s"], 0.6, delta=0.02)
        self.assertAlmostEqual(r["segment_every_median_s"], 30, delta=2)
        self.assertEqual(r["start_on_reference"], clocksync._clock(t0s + 100))
        steady = clocksync.sync_recorder(tl[100 * fps:700 * fps], t0s, tl, np.ones_like(tl), 1.5)
        self.assertEqual(steady["status"], "steady")
        self.assertEqual(steady["start_on_reference"], clocksync._clock(t0s + 100))

    def test_recorder_across_whole_second_reference_clips(self):
        # second reference clip placed 0.4 s early (whole-second clip start): a steady recorder spanning both
        # clips must stay steady, not read as steps or dropouts
        fps = clocksync.FPS
        rng = np.random.default_rng(11)
        true = rng.standard_normal(1300 * fps).astype(np.float32)
        tl = np.concatenate([true[:600 * fps], true[600 * fps + int(0.4 * fps):1200 * fps + int(0.4 * fps)]])
        ref_clip = np.repeat(np.array([0, 1], np.int32), 600 * fps)
        rec = true[100 * fps:1100 * fps] + 0.5 * rng.standard_normal(1000 * fps).astype(np.float32)
        r = clocksync.sync_recorder(rec, 1e6, tl, np.ones_like(tl), 1.5, ref_clip=ref_clip, ref_names=["a1", "a2"])
        self.assertEqual(r["status"], "steady")
        self.assertEqual({w["ref_clip"] for w in r["windows"]}, {0, 1})
        # one start per reference clip, each right for its own clip: 100 s on the first, 99.6 s on the second
        by = {b["clip"]: b for b in r["by_reference_clip"]}
        self.assertEqual(sorted(by), ["a1", "a2"])
        self.assertEqual(by["a1"]["start_on_reference"], clocksync._clock(1e6 + 100))
        self.assertEqual(by["a2"]["start_on_reference"], clocksync._clock(1e6 + 99.6))
        self.assertLess(by["a1"]["file_from_s"], by["a2"]["file_from_s"])
        self.assertIn("by_reference_clip", r["note"])

    def test_starts_by_clip_ignores_rejected_and_unknown(self):
        w = [{"file_s": 0, "start": 10.0, "accepted": True, "ref_clip": 0},
             {"file_s": 240, "start": 10.02, "accepted": True, "ref_clip": 0},
             {"file_s": 480, "start": 55.0, "accepted": False, "ref_clip": 1},      # rejected match
             {"file_s": 720, "start": 10.3, "accepted": True, "ref_clip": -1},      # outside any reference clip
             {"file_s": 960, "start": 9.9, "accepted": True, "ref_clip": 2}]
        by = clocksync.starts_by_clip(w, names=["a1", "a2", "a3"])
        self.assertEqual([(b["clip"], b["windows"]) for b in by], [("a1", 2), ("a3", 1)])
        self.assertAlmostEqual(by[0]["start"], 10.01)
        self.assertEqual(by[0]["file_to_s"], 360)

    def test_dialogue_places_line_by_its_reference_clip(self):
        from wf import dialogue
        spans = [("a1", 1000.0, 1600.0), ("a2", 1600.0, 2200.0)]
        rec = {"start_on_reference": "00:16:40.00", "starts_by_reference_clip": {"a2": "00:16:39.60"}}
        self.assertEqual(dialogue.recorder_start_for(rec, 1700.0, spans), (999.6, "a2"))
        self.assertEqual(dialogue.recorder_start_for(rec, 1100.0, spans), (1000.0, "start_on_reference"))
        self.assertEqual(dialogue.recorder_start_for(rec, 5000.0, spans), (1000.0, "start_on_reference"))
        self.assertEqual(dialogue.recorder_start_for({"start_on_reference": "00:16:40.00"}, 1700.0, spans),
                         (1000.0, "start_on_reference"))

    def test_audio_sync_smoke(self):
        # the camera and recorder glue in audio_sync, with media access mocked: matches that all disagree must
        # not crash, and the result keeps the shape tools/acceptance.py reads
        from datetime import datetime, timedelta
        from unittest import mock
        fps = clocksync.FPS
        rng = np.random.default_rng(12)
        tl = rng.standard_normal(1200 * fps).astype(np.float32)
        t0 = datetime(2026, 7, 20, 16, 0, 0)
        rows = [{"camera": "A", "name": "a1", "start_local": t0.isoformat(), "duration_s": "1200", "audio": "aac",
                 "file": "A/a1.mp4"}]
        offs = [0.0, 0.1, 10.0, 10.1]
        for k in range(4):
            rows.append({"camera": "B", "name": "b%d" % k, "start_local": (t0 + timedelta(seconds=60 * k)).isoformat(),
                         "duration_s": "60", "audio": "aac", "file": "B/b%d.mp4" % k})
        hits = iter([{"_a_time": (t0 + timedelta(seconds=60 * k + o)).timestamp(), "peak": 0.5, "ratio": 3.0,
                      "starts_on_ref_clock": ""} for k, o in enumerate(offs)])
        cfg = {"paths": {"media_root": "m"}, "clock_sync": {"min_peak_ratio": 1.5, "max_spread_s": 0.3},
               "cameras": [{"id": "A"}, {"id": "B", "clock_method": "audio", "has_audio": True}],
               "recorders": [{"id": "R", "folder": "rec"}]}
        rec = tl[100 * fps:700 * fps]
        with mock.patch.object(clocksync.wfconfig, "reference_camera", return_value={"id": "A"}), \
                mock.patch.object(clocksync, "build_reference", return_value=(t0, tl, np.ones_like(tl))), \
                mock.patch.object(clocksync, "locate", side_effect=lambda *a, **k: next(hits)), \
                mock.patch.object(clocksync.inv, "camera_files", return_value=[os.path.join("m", "rec", "r1.wav")]), \
                mock.patch.object(clocksync.media, "decode_audio", return_value=None), \
                mock.patch.object(clocksync, "onset", return_value=rec):
            res, matches = clocksync.audio_sync(cfg, rows, log=lambda *x: None)
        json.dumps({"result": res, "matches": matches})
        self.assertIsNone(res["cameras"]["B"]["offset_s"])
        r = res["recorders"]["R"][0]
        self.assertEqual(r["status"], "steady")
        self.assertEqual(r["start_on_reference"], clocksync._clock(t0.timestamp() + 100))


class SheetsTests(unittest.TestCase):
    def test_range_tag(self):
        from unittest import mock
        from wf import sheets
        with mock.patch.object(sheets.wfconfig, "load", return_value={}), \
                mock.patch.object(sheets, "clip_range", return_value=[]) as cr:
            sheets.main(["range", "--config", "x.toml", "--clip", "c", "--start", "5", "--end", "9", "--tag", "vows"])
        cr.assert_called_once_with({}, "c", 5.0, 9.0, 2.0, "vows")


class MusicTests(unittest.TestCase):
    def test_near_stats(self):
        acc = np.array([1.0, 2.0, 3.0, 4.0])
        hit, med_ms, w2 = music.near_stats(np.array([1.02, 2.5, 3.0]), acc)
        self.assertAlmostEqual(hit, 2 / 3)
        self.assertAlmostEqual(med_ms, 10.0)

    def test_phrases(self):
        bars = list(np.arange(0, 32, 2.0))
        strength = [1.0 if i % 4 == 1 else 0.1 for i in range(len(bars))]
        ph = music.phrases_from(bars, strength, [{"start": 0, "end": 40}])
        self.assertEqual(ph[0], 2.0)


class SnapshotTests(unittest.TestCase):
    def test_diff_with_range(self):
        it = {"kind": "video", "track": 1, "start": 0, "end": 50, "dur": 50, "name": "a"}
        a = {"T": {"end": 100, "markers": {}, "items": [it, dict(it, start=50, end=100, name="b")]}}
        b = {"T": {"end": 100, "markers": {}, "items": [it, dict(it, start=50, end=100, name="c")]}}
        self.assertFalse(snapshot.diff(a, b)["T"]["clean"])
        self.assertTrue(snapshot.diff(a, b, (40, 60))["T"]["clean"])


class GpuTests(unittest.TestCase):
    """tools.gpu handling with the ffmpeg CUDA probe faked (no GPU or ffmpeg needed)."""

    def setUp(self):
        from unittest import mock
        from wf import media
        self.media = media
        self.saved = dict(media._GPU)
        self.calls = []
        self.probe_ok = True

        def fake_run(cmd, **kw):
            self.calls.append(cmd)
            return mock.Mock(returncode=0 if self.probe_ok else 1)
        self.patch = mock.patch.object(media.subprocess, "run", fake_run)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.media._GPU.update(self.saved)

    def use(self, mode, probe_ok):
        self.media.set_tools({"tools": {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe", "gpu": mode}})
        self.probe_ok = probe_ok

    def test_auto_uses_card_and_probes_once(self):
        self.use("auto", True)
        self.assertEqual(self.media.hwaccel_args(), ["-hwaccel", "cuda"])
        self.assertEqual(self.media.hwaccel_args(), ["-hwaccel", "cuda"])
        self.assertEqual(len(self.calls), 1)
        self.assertIn("cuda=wf", self.calls[0])

    def test_auto_falls_back_to_cpu(self):
        self.use("auto", False)
        self.assertEqual(self.media.hwaccel_args(), [])
        self.assertIn("CPU", self.media.decode_note())

    def test_cuda_required_raises_without_card(self):
        self.use("cuda", False)
        with self.assertRaises(RuntimeError):
            self.media.hwaccel_args()

    def test_off_never_probes(self):
        self.use("off", True)
        self.assertEqual(self.media.hwaccel_args(), [])
        self.assertEqual(self.calls, [])

    def test_set_tools_resets_probe(self):
        self.use("auto", False)
        self.assertEqual(self.media.hwaccel_args(), [])
        self.use("auto", True)
        self.assertEqual(self.media.hwaccel_args(), ["-hwaccel", "cuda"])


if __name__ == "__main__":
    unittest.main()
