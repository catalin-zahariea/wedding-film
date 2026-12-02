"""Offline audio for song transitions, rendered from the real song file (Fairlight effects can't be added
through the API). Ported from the source wedding (status: tested on copies, not yet applied for real).

echo     one beat taken dry from a downbeat, then tape-style echo: dotted-eighth repeats, feedback 0.74, each
         repeat darker (one-pole low-pass sweeping 7 kHz -> 900 Hz) and thinner (high-pass 120 Hz), ping-pong,
         plus a soft 2.4 s reverb; faded to silence; never louder than the dry hit.
nextroom a stretch of the song low-passed at 400 Hz ("through the door"), rising -24 -> -8 dB, for a song that
         enters from the next room.
Both 48 kHz stereo 24-bit at the song file's own level: place them at the song clip's volume.

    python scripts/wfrun.py transitions echo --song song.m4a --at 89.83 --bpm 125 --len 5.6 --out tail.wav
    python scripts/wfrun.py transitions nextroom --song song.m4a --from 3.96 --dur 3.84 --out room.wav
"""
import subprocess

import numpy as np

from . import media

SR = 48000


def dec(song, ss, t):
    raw = subprocess.run([media._TOOLS["ffmpeg"], "-v", "error", "-ss", "%.4f" % ss, "-t", "%.4f" % t, "-i", song, "-ac", "2",
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def echo_tail(song, at_s, bpm, length_s=5.6, feedback=0.74, reverb=0.22):
    from scipy.signal import butter, sosfilt, fftconvolve
    beat = 60.0 / bpm
    D = int(round(0.75 * beat * SR))
    L = int(length_s * SR)
    hit = dec(song, at_s, beat)
    n = int(0.03 * SR)
    hit[-n:] *= np.linspace(1, 0, n)[:, None]
    out = np.zeros((L, 2), np.float32)
    out[:len(hit)] += hit
    rep, k = hit.copy(), 0
    hp = butter(1, 120, "high", fs=SR, output="sos")
    while True:
        k += 1
        pos = k * D
        if pos >= L:
            break
        fc = max(900.0, 7000.0 * 0.86 ** k)
        a = np.exp(-2 * np.pi * fc / SR)
        rep = sosfilt(hp, rep, axis=0)
        from scipy.signal import lfilter
        rep = lfilter([1 - a], [1, -a], rep, axis=0) * feedback        # one-pole low-pass, darker each repeat
        if k % 2:
            rep = rep[:, ::-1]                                           # ping-pong
        m = min(len(rep), L - pos)
        out[pos:pos + m] += rep[:m]
    rng = np.random.default_rng(7)
    t = np.arange(int(2.4 * SR)) / SR
    ir = (rng.standard_normal((len(t), 2)) * np.exp(-t * 3.0)[:, None]).astype(np.float32)
    ir /= np.sqrt((ir ** 2).sum(0))
    wet = np.stack([fftconvolve(out[:, c], ir[:, c])[:L] for c in range(2)], 1)
    out = out + reverb * wet
    f = int(1.2 * SR)
    out[-f:] *= np.linspace(1, 0, f)[:, None] ** 2
    pk, ref = np.abs(out).max(), np.abs(hit).max()
    if pk > ref:
        out *= ref / pk
    return out


def next_room(song, from_s, dur_s, cutoff=400, db_from=-24, db_to=-8):
    from scipy.signal import butter, sosfilt
    x = dec(song, from_s, dur_s)
    x = sosfilt(butter(4, cutoff, "low", fs=SR, output="sos"), x, axis=0)
    x *= 10 ** (np.linspace(db_from, db_to, len(x)) / 20)[:, None]
    n = int(0.02 * SR)
    x[:n] *= np.linspace(0, 1, n)[:, None]
    return x


def main(argv=None):
    import argparse
    import soundfile as sf
    ap = argparse.ArgumentParser(description="Offline transition audio from the real song")
    ap.add_argument("action", choices=["echo", "nextroom"])
    ap.add_argument("--song", required=True)
    ap.add_argument("--at", type=float, help="echo: downbeat (song seconds)")
    ap.add_argument("--bpm", type=float)
    ap.add_argument("--len", type=float, default=5.6)
    ap.add_argument("--from", dest="from_s", type=float)
    ap.add_argument("--dur", type=float)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    y = echo_tail(a.song, a.at, a.bpm, a.len) if a.action == "echo" else next_room(a.song, a.from_s, a.dur)
    sf.write(a.out, y, SR, subtype="PCM_24")
    print("wrote %s (%.2f s)" % (a.out, len(y) / SR))
