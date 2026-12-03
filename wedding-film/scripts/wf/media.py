"""ffmpeg / ffprobe helpers shared by the offline modules. Read-only on media.

Every function takes the tool paths from the config (cfg["tools"]) or falls back to PATH.
"""
import json
import os
import subprocess

import numpy as np

_TOOLS = {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"}
_GPU = {"mode": "auto", "cuda": None}       # mode from tools.gpu; cuda: probe result, None = not probed yet


def set_tools(cfg):
    """Use the ffmpeg/ffprobe and the GPU setting named in the config."""
    _TOOLS["ffmpeg"] = cfg["tools"]["ffmpeg"]
    _TOOLS["ffprobe"] = cfg["tools"]["ffprobe"]
    _GPU["mode"] = cfg["tools"].get("gpu", "auto")
    _GPU["cuda"] = None


def gpu_mode():
    return _GPU["mode"]


def ffmpeg_cuda():
    """True if ffmpeg can open a CUDA device (probed once per process; never touches media)."""
    if _GPU["cuda"] is None:
        try:
            r = subprocess.run([_TOOLS["ffmpeg"], "-v", "error", "-init_hw_device", "cuda=wf", "-f", "lavfi",
                                "-i", "nullsrc=s=64x64:d=0.04", "-f", "null", "-"], capture_output=True, timeout=60)
            _GPU["cuda"] = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _GPU["cuda"] = False
    return _GPU["cuda"]


def hwaccel_args():
    """ffmpeg input options that decode video on the NVIDIA card, or [] for the CPU.

    Only the decode moves: frames come back to system memory, so filters and output are byte-identical to the
    CPU path (checked on 4K H.264 and 10-bit H.265). Codecs the card can't decode (ProRes, ...) fall back to the
    CPU inside ffmpeg. tools.gpu: "auto" uses the card when ffmpeg can open it, "cuda" requires it, "off" never.
    Single-frame grabs (grade samples, contact sheets) stay on the CPU: the card saves almost nothing there.
    """
    mode = _GPU["mode"]
    if mode == "off":
        return []
    if ffmpeg_cuda():
        return ["-hwaccel", "cuda"]
    if mode == "cuda":
        raise RuntimeError('tools.gpu = "cuda" but %s cannot open a CUDA device. Check the NVIDIA driver, or set '
                           'tools.gpu = "auto" to fall back to the CPU.' % _TOOLS["ffmpeg"])
    return []


def decode_note():
    """One line for logs: where video decoding runs."""
    if _GPU["mode"] == "off":
        return "video decode: CPU (tools.gpu = off)"
    return "video decode: NVIDIA GPU (CUDA)" if hwaccel_args() else "video decode: CPU (ffmpeg found no CUDA device)"


def ffprobe(path):
    r = subprocess.run([_TOOLS["ffprobe"], "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return json.loads(r.stdout or "{}")


def duration(path):
    return float(ffprobe(path).get("format", {}).get("duration", 0) or 0)


def decode_audio(path, sr, start=None, dur=None, dtype="s16"):
    """Mono audio as float32 in [-1, 1]. dtype 's16' matches the clock-sync code, 'f32' the music code."""
    cmd = [_TOOLS["ffmpeg"], "-v", "error"]
    if start is not None:
        cmd += ["-ss", "%.3f" % max(0.0, start)]
    cmd += ["-i", path]
    if dur is not None:
        cmd += ["-t", "%.3f" % dur]
    fmt = "s16le" if dtype == "s16" else "f32le"
    cmd += ["-vn", "-ac", "1", "-ar", str(sr), "-f", fmt, "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if dtype == "s16":
        return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    return np.frombuffer(raw, np.float32)


def frame_rgb(path, t, width=320, height=180):
    """One frame at source time t as uint8 HxWx3 (BT.709, as a viewer shows it)."""
    cmd = [_TOOLS["ffmpeg"], "-v", "error", "-ss", "%.3f" % max(0.0, t), "-i", path, "-frames:v", "1",
           "-vf", "scale=%d:%d:in_color_matrix=bt709:out_color_matrix=bt709" % (width, height),
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if len(raw) < width * height * 3:
        return None
    return np.frombuffer(raw[:width * height * 3], np.uint8).reshape(height, width, 3)


def frame_rgb16(path, t, width=320, height=180):
    """One frame as float32 0..1 in full range (video-to-full, BT.709 matrix), for grade statistics."""
    cmd = [_TOOLS["ffmpeg"], "-v", "error", "-ss", "%.3f" % max(0.0, t), "-i", path, "-frames:v", "1",
           "-vf", "scale=%d:%d:in_color_matrix=bt709:in_range=tv:out_range=pc" % (width, height),
           "-pix_fmt", "rgb48le", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    n = width * height * 3
    if len(raw) < n * 2:
        return None
    return np.frombuffer(raw[:n * 2], "<u2").reshape(height, width, 3).astype(np.float32) / 65535.0


def run_filter_log(path, afilter=None, vfilter=None, start=None, dur=None):
    """Run ffmpeg with an analysis filter to null output; return stderr text."""
    cmd = [_TOOLS["ffmpeg"], "-hide_banner", "-nostats"]
    if start is not None:
        cmd += ["-ss", "%.3f" % start]
    cmd += ["-i", path]
    if dur is not None:
        cmd += ["-t", "%.3f" % dur]
    if afilter:
        cmd += ["-af", afilter]
    else:
        cmd += ["-an"]
    if vfilter:
        cmd += ["-vf", vfilter]
    else:
        cmd += ["-vn"]
    cmd += ["-f", "null", "-"]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr


def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p
