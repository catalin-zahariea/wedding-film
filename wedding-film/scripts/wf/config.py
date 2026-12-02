"""Load, default-fill and validate a per-wedding config (TOML).

Standard library only, so it runs both in the analysis Python and in Resolve's
bundled, isolated ResolvePython. The schema lives in ../../config/wedding.schema.json;
its "default" keywords are the single source of defaults.

    from wf import config
    cfg = config.load(r"D:\\work\\wedding.toml")      # raises ConfigError with every problem
    config.camera(cfg, "A"); config.work_path(cfg, "notes")
"""
import copy
import datetime as _dt
import io
import json
import os
import re

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA_PATH = os.path.join(SKILL_ROOT, "config", "wedding.schema.json")


class ConfigError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("config has %d problem(s):\n  - %s" % (len(self.problems), "\n  - ".join(self.problems)))


# ---------------------------------------------------------------- schema subset
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "null": lambda v: v is None,
}


def _resolve_ref(schema, root):
    while "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/"):
            raise ValueError("only local $ref supported: " + ref)
        node = root
        for part in ref[2:].split("/"):
            node = node[part]
        schema = node
    return schema


def _check(value, schema, root, path, errors):
    """Validate value against a JSON-Schema subset, filling defaults in place."""
    schema = _resolve_ref(schema, root)
    where = path or "<root>"
    if "const" in schema and value != schema["const"]:
        errors.append("%s: must be %r" % (where, schema["const"]))
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: %r is not one of %s" % (where, value, schema["enum"]))
        return
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_TYPES[x](value) for x in types):
            errors.append("%s: expected %s, got %s" % (where, " or ".join(types), type(value).__name__))
            return
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append("%s: %r does not match %s" % (where, value, schema["pattern"]))
        if len(value) < schema.get("minLength", 0):
            errors.append("%s: too short" % where)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s: %r < minimum %r" % (where, value, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s: %r > maximum %r" % (where, value, schema["maximum"]))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append("%s: needs at least %d item(s)" % (where, schema["minItems"]))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append("%s: at most %d item(s)" % (where, schema["maxItems"]))
        if "items" in schema:
            for i, item in enumerate(value):
                _check(item, schema["items"], root, "%s[%d]" % (path, i), errors)
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append("%s: missing required key '%s'" % (where, key))
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append("%s: unknown key '%s'" % (where, key))
        for key, sub in props.items():
            sub_r = _resolve_ref(sub, root)
            if key not in value and "default" in sub_r:
                value[key] = copy.deepcopy(sub_r["default"])
            if key in value:
                _check(value[key], sub, root, (path + "." if path else "") + key, errors)


def load_schema(path=SCHEMA_PATH):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- semantic checks
def _semantic(cfg):
    errs = []
    w = cfg["wedding"]
    if len(w["roles"]) != len(w["names"]):
        errs.append("wedding.roles must have one role per name")
    ids = [c["id"] for c in cfg["cameras"]] + [r["id"] for r in cfg["recorders"]]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        errs.append("duplicate camera/recorder ids: %s" % dup)
    refs = [c["id"] for c in cfg["cameras"] if c["reference_clock"]]
    want = cfg["clock_sync"]["reference_camera"]
    if want:
        if want not in [c["id"] for c in cfg["cameras"]]:
            errs.append("clock_sync.reference_camera '%s' is not a camera id" % want)
        if refs and refs != [want]:
            errs.append("reference_clock flags %s disagree with clock_sync.reference_camera '%s'" % (refs, want))
    elif len(refs) != 1:
        errs.append("exactly one camera needs reference_clock = true (found %d)" % len(refs))
    for c in cfg["cameras"]:
        if c["reference_clock"] and c["clock_offset_s"] not in (None, 0, 0.0):
            errs.append("camera %s is the reference clock, so its clock_offset_s must be 0" % c["id"])
        if c["kind"] == "drone" and c["has_audio"]:
            errs.append("camera %s: drones are expected to have no audio; set has_audio = false or kind" % c["id"])
    tg = cfg["time_groups"]
    if tg:
        if any("until" not in g for g in tg[:-1]):
            errs.append("time_groups: every group but the last needs 'until'")
        times = [g["until"] for g in tg if "until" in g]
        if times != sorted(times):
            errs.append("time_groups: 'until' times must increase")
    keys = [d["key"] for d in cfg["deliverables"]]
    if len(keys) != len(set(keys)):
        errs.append("deliverable keys must be unique")
    cam_ids = {c["id"] for c in cfg["cameras"]}
    for cid in cfg["grade"]["cdl"]["face_pass_exclude"]:
        if cid not in cam_ids:
            errs.append("grade.cdl.face_pass_exclude: unknown camera '%s'" % cid)
    for s in cfg["sections"]:
        if s["end"] <= s["start"] and s["end"] > "06:00":
            errs.append("section '%s' ends before it starts" % s["name"])
    return errs


def path_problems(cfg):
    """Problems with the paths themselves (existence, read-only rule). Separate from load()
    so a config can be validated on another machine."""
    errs = []
    media = os.path.normcase(os.path.abspath(cfg["paths"]["media_root"]))
    work = os.path.normcase(os.path.abspath(cfg["paths"]["work_root"]))
    if not os.path.isdir(media):
        errs.append("media_root does not exist: %s" % cfg["paths"]["media_root"])
    if work == media or work.startswith(media.rstrip(os.sep) + os.sep):
        errs.append("work_root must not be inside media_root (media is read-only)")
    if not os.path.isdir(os.path.dirname(work.rstrip(os.sep)) or work):
        errs.append("work_root's parent folder does not exist: %s" % cfg["paths"]["work_root"])
    if cfg["paths"]["music_dir"] and not os.path.isdir(cfg["paths"]["music_dir"]):
        errs.append("music_dir does not exist: %s" % cfg["paths"]["music_dir"])
    for c in cfg["cameras"] + cfg["recorders"]:
        if os.path.isdir(media) and not os.path.isdir(os.path.join(cfg["paths"]["media_root"], c["folder"])):
            errs.append("%s folder not found under media_root: %s" % (c["id"], c["folder"]))
    return errs


# ---------------------------------------------------------------- load
def _plain(v):
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, _dt.datetime):
        return v.isoformat()
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, _dt.time):
        return v.strftime("%H:%M:%S.%f")[:11] if v.microsecond else v.strftime("%H:%M:%S")
    return v


def parse(path):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ is needed to read TOML (tomllib)")
    with open(path, "rb") as fh:
        return _plain(tomllib.load(fh))


def validate(data, schema=None):
    """Return (filled_copy, problems). Never raises for content problems."""
    schema = schema or load_schema()
    cfg = copy.deepcopy(data)
    errors = []
    _check(cfg, schema, schema, "", errors)
    if not errors:
        errors.extend(_semantic(cfg))
    return cfg, errors


def load(path, check_paths=False):
    cfg, errors = validate(parse(path))
    if not errors and check_paths:
        errors.extend(path_problems(cfg))
    if errors:
        raise ConfigError(errors)
    cfg["_path"] = os.path.abspath(path)
    return cfg


# ---------------------------------------------------------------- helpers
def work_path(cfg, *parts):
    return os.path.join(cfg["paths"]["work_root"], *parts)


def notes_dir(cfg):
    return work_path(cfg, cfg["paths"]["notes_dir"])


def backup_dir(cfg, tag=""):
    return work_path(cfg, cfg["paths"]["backup_dir"], tag) if tag else work_path(cfg, cfg["paths"]["backup_dir"])


def free_path(path):
    """path if nothing is there yet, else path_2, path_3, ... (before the extension for files): undo data and
    backups are never written over."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path) if os.path.isfile(path) else (path, "")
    n = 2
    while os.path.exists("%s_%d%s" % (stem, n, ext)):
        n += 1
    return "%s_%d%s" % (stem, n, ext)


def camera(cfg, cid):
    for c in cfg["cameras"]:
        if c["id"] == cid:
            return c
    raise KeyError("no camera '%s'" % cid)


def reference_camera(cfg):
    want = cfg["clock_sync"]["reference_camera"]
    if want:
        return camera(cfg, want)
    return next(c for c in cfg["cameras"] if c["reference_clock"])


def deliverable(cfg, key):
    for d in cfg["deliverables"]:
        if d["key"] == key:
            return d
    raise KeyError("no deliverable '%s'" % key)


def time_group(cfg, hhmm):
    """Name of the time group for a reference-clock 'HH:MM' (after-midnight times count as the last group)."""
    groups = cfg["time_groups"]
    if hhmm < "06:00":
        return groups[-1]["name"]
    for g in groups:
        if "until" not in g or hhmm < g["until"]:
            return g["name"]
    return groups[-1]["name"]


def camera_label(cfg, c):
    """How to name a camera to the user: by whom it follows, never by folder."""
    who = c["follows"]
    names = dict(zip(cfg["wedding"]["roles"], cfg["wedding"]["names"]))
    person = names.get(who)
    base = c["label"] or ("Cam " + c["id"])
    if person:
        return "%s (follows %s, the %s)" % (base, person, who)
    return "%s (%s)" % (base, who)
