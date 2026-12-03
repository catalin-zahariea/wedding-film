"""Config loader and validator checks (standard library only).

Run: python -m unittest discover -s tests   (from the wedding-film folder)
"""
import copy
import glob
import json
import os
import re
import sys
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from wf import config  # noqa: E402

EXAMPLE = os.path.join(SKILL, "examples", "example-wedding.toml")
TEMPLATE = os.path.join(SKILL, "config", "wedding.template.toml")
SCHEMA = os.path.join(SKILL, "config", "wedding.schema.json")

KEYS_NO_SCRIPT_READS = {
    "audio.dialogue_source", "audio.duck_lead_s", "audio.duck_merge_gap_s", "audio.duck_tail_s", "audio.mp3_shift_frames",
    "audio.speech_margin_lu",
    "cameras[].body", "cameras[].clock_accuracy_s", "cameras[].colour_profile", "cameras[].quirks",
    "cameras[].start_time_resolution_s",
    "deliverables[].ducked", "deliverables[].end_silence_s", "deliverables[].fade_in_s", "deliverables[].fade_out_s",
    "deliverables[].target_length_s",
    "edit.beat_hit_window_frames", "edit.ceremony_min_shot_s", "edit.montage_max_growth_s", "edit.slowmo_percent",
    "edit.stabilization",
    "grade.check_frames", "grade.look", "grade.references", "grade.skin_reference",
    "mode.working_mode",
    "music[].films", "music[].meter",
    "recorders[].body", "recorders[].clock_trusted", "recorders[].quirks",
    "resolve.render_job_prefix", "resolve.test_timeline_prefix",
    "titles.fonts_dir", "titles.wording",
    "tools.python",
    "wedding.subtitles", "wedding.title_language",
}
TABLES_READ_BY_A_KEY_FROM_DATA = {"audio.duck_db"}
NO_SCRIPT_READS_LABEL = "no script reads this"


def referenced_schema(whole_schema, schema_node):
    while "$ref" in schema_node:
        reference_steps = schema_node["$ref"].lstrip("#/").split("/")
        schema_node = whole_schema
        for step in reference_steps:
            schema_node = schema_node[step]
    return schema_node


def schema_leaves(whole_schema, schema_node, key_path=""):
    schema_node = referenced_schema(whole_schema, schema_node)
    list_entry = referenced_schema(whole_schema, schema_node.get("items", {}))
    if "properties" in list_entry:
        yield from schema_leaves(whole_schema, list_entry, key_path + "[]")
    elif "properties" in schema_node:
        for name, child in schema_node["properties"].items():
            yield from schema_leaves(whole_schema, child, (key_path + "." if key_path else "") + name)
    else:
        yield key_path, schema_node


def load_whole_schema():
    with open(SCHEMA, encoding="utf-8") as schema_file:
        return json.load(schema_file)


def keys_no_script_reads(whole_schema):
    script_source = ""
    for script_path in glob.glob(os.path.join(SKILL, "scripts", "**", "*.py"), recursive=True):
        with open(script_path, encoding="utf-8") as script_file:
            script_source += script_file.read() + "\n"

    def quoted_in_a_script(key_name):
        return re.search(r"""["']%s["']""" % re.escape(key_name), script_source) is not None

    def read_by_a_script(key, leaf_schema):
        if "const" in leaf_schema:
            return True
        key_names = key.replace("[]", "").split(".")
        if key.rsplit(".", 1)[0] in TABLES_READ_BY_A_KEY_FROM_DATA:
            key_names = key_names[:-1]
        return all(quoted_in_a_script(key_name) for key_name in key_names)

    return {key for key, leaf_schema in schema_leaves(whole_schema, whole_schema) if not read_by_a_script(key, leaf_schema)}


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

    def test_keys_no_script_reads_are_the_listed_ones(self):
        found = keys_no_script_reads(load_whole_schema())
        self.assertEqual(found - KEYS_NO_SCRIPT_READS, set(),
                         "new config keys that no script reads: wire them into a script, or list them in "
                         "KEYS_NO_SCRIPT_READS and say so in their schema description")
        self.assertEqual(KEYS_NO_SCRIPT_READS - found, set(),
                         "these keys are read by a script now: take them off KEYS_NO_SCRIPT_READS")

    def test_schema_says_which_keys_no_script_reads(self):
        whole_schema = load_whole_schema()
        labelled = {key for key, leaf_schema in schema_leaves(whole_schema, whole_schema)
                    if NO_SCRIPT_READS_LABEL in leaf_schema.get("description", "").lower()}
        self.assertEqual(labelled, KEYS_NO_SCRIPT_READS)

    def test_time_groups_carry_the_warm_flag(self):
        cfg = config.load(EXAMPLE)
        self.assertEqual([group["name"] for group in cfg["time_groups"] if group["warm"]], ["golden", "night"])
        raw = copy.deepcopy(self.raw)
        raw.pop("time_groups")
        defaults, default_problems = config.validate(raw)
        self.assertEqual(default_problems, [])
        self.assertEqual([group["warm"] for group in defaults["time_groups"]], [False, False, True, True])
        raw["time_groups"] = [{"name": "giorno", "until": "19:00"}, {"name": "notte"}]
        unflagged, unflagged_problems = config.validate(raw)
        self.assertEqual(unflagged_problems, [])
        self.assertEqual([group["warm"] for group in unflagged["time_groups"]], [False, False])

    def test_path_rules(self):
        cfg = config.load(EXAMPLE)
        cfg["paths"]["work_root"] = os.path.join(cfg["paths"]["media_root"], "work")
        self.assertTrue(any("inside media_root" in p for p in config.path_problems(cfg)))
        with self.assertRaises(config.ConfigError):
            config.load(EXAMPLE, check_paths=True)  # placeholder folders don't exist


if __name__ == "__main__":
    unittest.main()
