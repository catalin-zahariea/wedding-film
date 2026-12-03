"""Config loader and validator checks (standard library only).

Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import copy
import os
import sys
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from wf import config  # noqa: E402

EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")
TEMPLATE = os.path.join(SKILL, "config", "wedding.template.toml")


def problems(data):
    return config.validate(data)[1]


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.raw = config.parse(EXAMPLE)

    def test_example_and_template_valid(self):
        self.assertEqual(problems(self.raw), [])
        self.assertEqual(problems(config.parse(TEMPLATE)), [])

    def test_defaults_filled(self):
        cfg = config.load(EXAMPLE)
        self.assertEqual(cfg["audio"]["duck_db"]["vows"], -15)
        self.assertEqual(cfg["grade"]["cdl"]["sat_cap"], 1.15)
        self.assertEqual(cfg["resolve"]["marker_tag"], "wedding-film")
        self.assertEqual(cfg["deliverables"][2]["target_length_s"], None)
        self.assertEqual(cfg["wedding"]["date"], "2026-06-19")

    def test_helpers(self):
        cfg = config.load(EXAMPLE)
        self.assertEqual(config.reference_camera(cfg)["id"], "A")
        self.assertEqual(config.camera(cfg, "B")["clock_offset_s"], -1929.07)
        self.assertEqual(config.time_group(cfg, "17:40"), "day")
        self.assertEqual(config.time_group(cfg, "20:30"), "golden")
        self.assertEqual(config.time_group(cfg, "23:10"), "night")
        self.assertEqual(config.time_group(cfg, "00:20"), "night")
        self.assertIn("follows " + cfg["wedding"]["names"][0], config.camera_label(cfg, config.camera(cfg, "A")))

    def bad(self, mutate, expect):
        d = copy.deepcopy(self.raw)
        mutate(d)
        p = problems(d)
        self.assertTrue(any(expect in x for x in p), "expected %r in %s" % (expect, p))

    def test_rejects(self):
        self.bad(lambda d: d.pop("cameras"), "missing required key 'cameras'")
        self.bad(lambda d: d["wedding"].update(date="19/06/2026"), "does not match")
        self.bad(lambda d: d["wedding"].update(colour="x"), "unknown key 'colour'")
        self.bad(lambda d: d["cameras"][0].update(follows="max"), "is not one of")
        self.bad(lambda d: d["cameras"][1].update(reference_clock=True), "reference_clock flags")
        self.bad(lambda d: d["cameras"].append(dict(d["cameras"][0])), "duplicate camera")
        self.bad(lambda d: d["deliverables"][0].update(loudness_lufs=3), "maximum")
        self.bad(lambda d: d.setdefault("audio", {}).update(duck_db={"vows": "-15"}), "expected number")
        self.bad(lambda d: d.setdefault("grade", {}).update(cdl={"face_pass_exclude": ["Z"]}), "unknown camera 'Z'")
        self.bad(lambda d: d["time_groups"].reverse(), "needs 'until'")
        self.bad(lambda d: d["wedding"].update(roles=["bride"]), "one role per name")
        self.bad(lambda d: d["recorders"][0].update(start_on_reference="17:34"), "does not match")
        self.bad(lambda d: d.update(schema_version=2), "must be 1")
        self.bad(lambda d: d.setdefault("tools", {}).update(gpu="nvidia"), "is not one of")

    def test_path_rules(self):
        cfg = config.load(EXAMPLE)
        cfg["paths"]["work_root"] = os.path.join(cfg["paths"]["media_root"], "work")
        self.assertTrue(any("inside media_root" in p for p in config.path_problems(cfg)))
        with self.assertRaises(config.ConfigError):
            config.load(EXAMPLE, check_paths=True)  # placeholder folders don't exist


if __name__ == "__main__":
    unittest.main()
