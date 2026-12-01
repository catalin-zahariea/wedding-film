"""Offline library checks on small synthetic inputs (no media, no Resolve).

Run: python -m unittest discover -s tests   (from the plugin folder)
"""
import os
import sys
import tempfile
import unittest

import numpy as np

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
from wf import clocksync, grade, music, snapshot  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
