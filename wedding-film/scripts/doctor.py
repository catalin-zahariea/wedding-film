"""Check that this machine and a wedding config are ready for the wedding-film skill.

Read-only: it writes nothing, installs nothing, never starts Resolve or its Python,
and never connects to Resolve.

Usage:
    python doctor.py [--config path/to/wedding.toml] [--no-paths]

--no-paths   validate the config without checking that its folders exist
Exit code 1 if any check FAILs.
"""
import argparse
import glob
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from wf import config as wfconfig  # noqa: E402

IMPORT_NAMES = {"pillow": "PIL", "opencv-python": "cv2", "faster-whisper": "faster_whisper"}
FFMPEG_FILTERS = ["ebur128", "blackdetect", "freezedetect", "afftdn", "adeclip", "aecho", "loudnorm"]

results = []


def report(status, what, detail=""):
    results.append((status, what, detail))
    print("%-5s %-34s %s" % (status, what, detail))


def requirements():
    req, optional = [], False
    for line in io.open(os.path.join(SKILL_ROOT, "requirements.txt"), encoding="utf-8"):
        s = line.strip()
        if s.lower().startswith("# optional"):
            optional = True
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        name = re.split(r"[<>=!~ ]", s, 1)[0]
        req.append((name, s, optional))
    return req


def check_python():
    v = sys.version_info
    ok = v >= (3, 11)
    report("OK" if ok else "FAIL", "analysis Python", "%d.%d.%d at %s%s" % (
        v.major, v.minor, v.micro, sys.executable, "" if ok else " (3.11+ needed for tomllib)"))


def check_packages():
    for name, spec, optional in requirements():
        mod = IMPORT_NAMES.get(name.lower(), name.replace("-", "_"))
        try:
            m = importlib.import_module(mod)
            report("OK", "package " + name, getattr(m, "__version__", "installed"))
        except Exception as e:  # ImportError, or a broken install
            report("WARN" if optional else "FAIL", "package " + name,
                   "missing (%s). Install: python -m pip install \"%s\"" % (type(e).__name__, spec))


def run_version(exe):
    path = shutil.which(exe) or (exe if os.path.isfile(exe) else None)
    if not path:
        return None, None
    try:
        out = subprocess.run([path, "-hide_banner", "-version"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30).stdout
        return path, out.splitlines()[0] if out else "?"
    except Exception as e:
        return path, "error: %s" % e


def check_ffmpeg(tools):
    for key in ("ffmpeg", "ffprobe"):
        path, ver = run_version(tools[key])
        report("OK" if path else "FAIL", key, ver or "not found (%s)" % tools[key])
    path = shutil.which(tools["ffmpeg"]) or tools["ffmpeg"]
    try:
        out = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30).stdout
        missing = [f for f in FFMPEG_FILTERS if not re.search(r"\s%s\s" % f, out)]
        report("OK" if not missing else "FAIL", "ffmpeg filters", "missing: %s" % missing if missing else ", ".join(FFMPEG_FILTERS))
    except Exception:
        pass


def check_gpu(tools):
    """Where video decoding and Whisper will run (tools.gpu). Probes only; loads no model, reads no media."""
    mode = tools.get("gpu", "auto")
    if mode == "off":
        report("INFO", "GPU", "tools.gpu = off: video decoding and Whisper run on the CPU")
        return
    bad = "FAIL" if mode == "cuda" else "WARN"
    path = shutil.which(tools["ffmpeg"]) or tools["ffmpeg"]
    try:
        ok = subprocess.run([path, "-v", "error", "-init_hw_device", "cuda=wf", "-f", "lavfi", "-i",
                             "nullsrc=s=64x64:d=0.04", "-f", "null", "-"], capture_output=True, timeout=60).returncode == 0
    except Exception:
        ok = False
    report("OK" if ok else bad, "GPU video decode (ffmpeg CUDA)",
           "motion scan, QC and previews decode on the NVIDIA card" if ok else "no CUDA device: decoding runs on the CPU")
    try:
        import ctranslate2
        n = ctranslate2.get_cuda_device_count()
        report("OK" if n else bad, "GPU Whisper (CTranslate2 CUDA)",
               "%d device(s)" % n if n else "no CUDA device: transcription runs on the CPU, many times slower")
    except Exception as e:
        report("INFO", "GPU Whisper (CTranslate2 CUDA)", "not checked (%s)" % type(e).__name__)


def check_resolve(tools):
    rp = tools["resolve_python"]
    if os.path.isfile(rp):
        folder = os.path.dirname(rp)
        dlls = sorted(glob.glob(os.path.join(folder, "python3*.dll")))
        vers = [m.group(1) for d in dlls for m in [re.search(r"python3(\d+)\.dll$", d)] if m]
        isolated = bool(glob.glob(os.path.join(folder, "python*._pth")))
        detail = rp
        if vers:
            minor = int(vers[-1])
            detail += " (Python 3.%d%s)" % (minor, ", isolated: standard library only" if isolated else "")
            report("OK" if minor >= 11 else "FAIL", "Resolve's Python", detail + ("" if minor >= 11 else ": 3.11+ needed for tomllib"))
        else:
            report("WARN", "Resolve's Python", detail + " (version not detected)")
    else:
        report("FAIL", "Resolve's Python", "not found: %s (set tools.resolve_python)" % rp)
    for key, what in (("resolve_exe", "Resolve executable"), ("resolve_lut_root", "Resolve LUT folder"),
                      ("resolve_api_stub", "Resolve API stub")):
        p = tools[key]
        ok = os.path.isfile(p) if key != "resolve_lut_root" else os.path.isdir(p)
        report("OK" if ok else ("WARN" if key == "resolve_api_stub" else "FAIL"), what, p if ok else "not found: %s" % p)


def check_config(path, check_paths):
    try:
        data = wfconfig.parse(path)
    except Exception as e:
        report("FAIL", "config parse", "%s: %s" % (type(e).__name__, e))
        return None
    cfg, problems = wfconfig.validate(data)
    if problems:
        for p in problems:
            report("FAIL", "config", p)
        return None
    report("OK", "config schema", path)
    try:
        import jsonschema
        jsonschema.validate(data_for_jsonschema(data), wfconfig.load_schema())
        report("OK", "config (jsonschema cross-check)", "jsonschema %s" % getattr(jsonschema, "__version__", ""))
    except ImportError:
        report("INFO", "config (jsonschema cross-check)", "skipped: jsonschema not installed")
    except Exception as e:
        report("FAIL", "config (jsonschema cross-check)", str(e).splitlines()[0])
    if check_paths:
        probs = wfconfig.path_problems(cfg)
        for p in probs:
            report("FAIL", "config paths", p)
        if not probs:
            report("OK", "config paths", "media_root, work_root, music_dir, camera folders")
    ref = wfconfig.reference_camera(cfg)
    for c in cfg["cameras"]:
        off = c["clock_offset_s"]
        state = "reference" if c is ref else ("not measured" if off is None else "%+.2f s (%s)" % (off, c["clock_method"]))
        report("INFO", "camera " + c["id"], "%s, clock %s" % (wfconfig.camera_label(cfg, c), state))
    return cfg


def data_for_jsonschema(data):
    # jsonschema doesn't fill defaults; validate the raw data as written
    return json.loads(json.dumps(data))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config")
    ap.add_argument("--no-paths", action="store_true")
    a = ap.parse_args()
    print("wedding-film doctor (read-only)\n")
    check_python()
    check_packages()
    tools = None
    if a.config:
        cfg = check_config(a.config, not a.no_paths)
        tools = cfg["tools"] if cfg else None
    if tools is None:
        schema_tools = wfconfig.load_schema()["properties"]["tools"]["properties"]
        tools = {k: v.get("default") for k, v in schema_tools.items()}
    check_ffmpeg(tools)
    check_gpu(tools)
    check_resolve(tools)
    fails = sum(1 for r in results if r[0] == "FAIL")
    warns = sum(1 for r in results if r[0] == "WARN")
    print("\n%d FAIL, %d WARN" % (fails, warns))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
