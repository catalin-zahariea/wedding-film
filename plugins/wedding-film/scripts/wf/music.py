"""Music grid: sections, bars (downbeats), beats, phrase starts and audible accents per song, plus
click-check WAVs for the user's ear. Read-only on the song files.

Ported from the source wedding's beat grid (status: proven; the user OK'd it by ear). Method:
  sections  agglomerative segmentation on chroma+MFCC, snapped to librosa beats; loudness per section
  bars      a downbeat activation (bass onsets + harmonic change + full-band onsets) is tracked by a
            dynamic-programming beat tracker locked to the hinted beat period; beat 1 is anchored where the
            music re-enters after a much quieter section, otherwise the phase with the strongest downbeats.
            Kick-locked dance songs ("steady_kick") get a constant grid fitted to the kick per segment.
  beats     each bar split evenly into its tracked pulses
  phrases   in each section, the 4-bar phase with the strongest downbeats
  accents   clearly audible notes: onset peaks judged against the 4 s around them
Per song the config gives the bar length hint (checked by hand), beats per bar, tracked pulses
(a 15/8 bar tracks as 5 pulses of 3 eighths), rubato and steady_kick.

    python scripts/wfrun.py music --config wedding.toml [--song <file>] [--clicks]
"""
import json
import os

import numpy as np

from . import config as wfconfig
from . import media

SR, HOP = 22050, 256
FR = SR / HOP
ACC_HOP = 128


def _librosa():
    import librosa  # heavy import, only when needed
    return librosa


def load(path):
    return media.decode_audio(path, SR, dtype="f32")


def song_path(cfg, song, key="file"):
    return os.path.join(cfg["paths"]["music_dir"], song[key])


# ---------------------------------------------------------------- sections (music_analysis)
def analyse(path):
    librosa = _librosa()
    y = load(path)
    dur = len(y) / SR
    tempo, beats = librosa.beat.beat_track(y=y, sr=SR, units="time")
    tempo = float(np.atleast_1d(tempo)[0])
    hop = SR // 2
    rms = librosa.feature.rms(y=y, frame_length=SR, hop_length=hop)[0]
    db = 20 * np.log10(rms / (rms.max() + 1e-9) + 1e-9)
    t_rms = np.arange(len(db)) * hop / SR
    feat = np.vstack([librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=2048),
                      librosa.feature.mfcc(y=y, sr=SR, hop_length=2048, n_mfcc=13)])
    k = max(4, min(10, int(dur // 30)))
    bounds = librosa.segment.agglomerative(feat, k)
    bt = librosa.frames_to_time(bounds, sr=SR, hop_length=2048)
    if len(beats):
        bt = [float(beats[np.argmin(np.abs(beats - b))]) for b in bt]
    sections = []
    edges = sorted(set([0.0] + list(bt) + [dur]))
    for a, b in zip(edges[:-1], edges[1:]):
        if b - a < 2:
            continue
        m = (t_rms >= a) & (t_rms < b)
        sections.append({"start": round(a, 2), "end": round(b, 2),
                         "loud_db": round(float(db[m].mean()), 1) if m.any() else None})
    return {"duration": round(dur, 3), "tempo_bpm": round(tempo, 1), "sections": sections,
            "loudness_1s": [round(float(v), 1) for v in db[::2]]}


# ---------------------------------------------------------------- bars (beat_grid.track)
def _norm(x):
    x = x - np.median(x)
    return np.clip(x / (np.percentile(x, 99) + 1e-9), 0, 1.5)


def track(path, bar_s, bpb, secs, tightness=400, steady=False, debug=False):
    librosa = _librosa()
    y = load(path)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
    lowS = librosa.amplitude_to_db(S[freqs < 220])
    bass = np.maximum(0, np.diff(lowS, axis=1, prepend=lowS[:, :1])).mean(0)
    full = librosa.onset.onset_strength(S=librosa.amplitude_to_db(S), sr=SR, hop_length=HOP)
    ch = librosa.feature.chroma_stft(S=S ** 2, sr=SR, hop_length=HOP)
    ch = librosa.decompose.nn_filter(ch, aggregate=np.median, metric="cosine") if ch.shape[1] > 50 else ch
    ch /= np.linalg.norm(ch, axis=0) + 1e-9
    w = int(0.35 * FR)
    cs = np.cumsum(np.pad(ch, ((0, 0), (1, 0))), axis=1)
    n = ch.shape[1]
    idx = np.arange(n)
    a0, a1 = np.clip(idx - w, 0, n), idx
    b0, b1 = idx, np.clip(idx + w, 0, n)
    before = (cs[:, a1] - cs[:, a0]) / np.maximum(1, a1 - a0)
    after = (cs[:, b1] - cs[:, b0]) / np.maximum(1, b1 - b0)
    harm = 1 - np.sum(before * after, 0) / (np.linalg.norm(before, axis=0) * np.linalg.norm(after, axis=0) + 1e-9)
    m = min(len(bass), len(full), len(harm))
    act = 0.45 * _norm(bass[:m]) + 0.35 * _norm(harm[:m]) + 0.2 * _norm(full[:m])
    beat_s = bar_s / bpb
    _, bf = librosa.beat.beat_track(onset_envelope=_norm(full[:m]) + 0.5 * _norm(bass[:m]), sr=SR, hop_length=HOP,
                                    bpm=60.0 / beat_s, tightness=tightness, trim=False)
    beats = librosa.frames_to_time(bf, sr=SR, hop_length=HOP)
    r = int(0.04 * FR)
    sm = np.convolve(act, np.ones(2 * r + 1) / (2 * r + 1), "same")
    bstr = np.array([sm[min(m - 1, f)] for f in bf])
    lvl_full = librosa.amplitude_to_db(np.sqrt((S[:, :m] ** 2).mean(0)) + 1e-9)
    lvl_bass = librosa.amplitude_to_db(np.sqrt((S[freqs < 150, :m] ** 2).mean(0)) + 1e-9)
    hw = int(0.25 * FR)

    def level_step(lvl, f0, f1):
        cs_ = np.cumsum(np.concatenate([[0], lvl]))
        fr_ = np.arange(f0, f1)
        return (cs_[fr_ + hw] - cs_[fr_]) / hw - (cs_[fr_] - cs_[fr_ - hw]) / hw

    def first_sound(t_from, t_to):
        f0, f1 = int(max(hw, t_from * FR)), int(min(m - hw, t_to * FR))
        if f1 <= f0:
            return None
        sb = level_step(lvl_bass, f0, f1)
        st_ = sb if sb.max() > 8 else level_step(lvl_full, f0, f1)
        return (f0 + int(np.argmax(st_))) / FR

    def phase_scores(ii):
        return [np.mean(bstr[ii][p::bpb]) if len(ii[p::bpb]) else 0 for p in range(bpb)]

    allii = np.arange(len(beats))
    ref, strength = [], []
    edges = [s_["start"] for s_ in secs] + [1e9]
    last_one = None
    for k, (a_, b_) in enumerate(zip(edges[:-1], edges[1:])):
        ii = allii[(beats >= a_ - 0.2) & (beats < b_ - 0.2)]
        if not len(ii):
            continue
        anchored = k > 0 and (secs[k - 1]["loud_db"] is not None and secs[k]["loud_db"] is not None
                              and secs[k]["loud_db"] - secs[k - 1]["loud_db"] >= 10)
        ph = None
        if anchored:
            t_on = first_sound(a_ - 0.8, a_ + 0.8)
            if t_on is not None:
                j = int(np.argmin(np.abs(beats[ii] - t_on)))
                if debug:
                    print("   anchor", round(a_, 2), "onset", round(t_on, 2), "beat", round(float(beats[ii][j]), 2))
                if abs(beats[ii][j] - t_on) < 0.6 * beat_s:
                    ph = j % bpb
        if ph is None:
            sc = phase_scores(ii)
            ph_c = (last_one - ii[0]) % bpb if last_one is not None else int(np.argmax(sc))
            ph = int(np.argmax(sc)) if max(sc) > 1.35 * sc[ph_c] else ph_c
        for i in ii[ph::bpb]:
            ref.append(float(beats[i]))
            strength.append(float(bstr[i]))
            last_one = i
    if steady:
        low = librosa.amplitude_to_db(S[freqs < 120, :m])
        kick = np.convolve(np.maximum(0, np.diff(low, axis=1, prepend=low[:, :1])).mean(0), np.ones(3) / 3, "same")
        segs, cur = [], None
        for s_ in secs:
            quiet = s_["loud_db"] is not None and s_["loud_db"] < -20
            if quiet:
                if cur:
                    segs.append(cur)
                    cur = None
            elif cur is None:
                cur = [s_["start"], s_["end"]]
            else:
                cur[1] = s_["end"]
        if cur:
            segs.append(cur)
        ref, strength = [], []
        for k, (a_, b_) in enumerate(segs):
            t_on = (np.where(lvl_full > lvl_full.max() - 45)[0][0] / FR) if k == 0 else first_sound(a_ - 0.8, a_ + 0.8)
            best = (-1, 0, 0)
            beat_s = bar_s / bpb
            for P in np.arange(beat_s * 0.995, beat_s * 1.005, 0.00002):
                for ph in np.arange(t_on - 0.06, t_on + 0.06, 0.002):
                    g = np.arange(ph, b_ - 0.05, P)
                    sc = kick[(g * FR).astype(int)].mean()
                    if sc > best[0]:
                        best = (sc, P, ph)
            _, P, ph = best
            for t in np.arange(ph, b_ - 0.05, P * bpb):
                ref.append(float(t))
                strength.append(float(sm[min(m - 1, int(t * FR))]))
            if debug:
                print("   segment %.2f-%.2f: beat 1 at %.3f, %.3f bpm" % (a_, b_, ph, 60 / P))
    return np.array(ref), np.array(strength), len(y) / SR


# ---------------------------------------------------------------- accents, phrases, grid
def accents(y):
    librosa = _librosa()
    from scipy.ndimage import maximum_filter1d
    env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=ACC_HOP)
    local = env / (maximum_filter1d(env, size=int(4 * SR / ACC_HOP)) + 1e-6)
    on = librosa.util.peak_pick(local, pre_max=4, post_max=4, pre_avg=12, post_avg=12, delta=0.06, wait=10)
    keep = local[on] >= 0.35
    return librosa.frames_to_time(on[keep], sr=SR, hop_length=ACC_HOP), local[on][keep]


def phrases_from(bars, strength, secs):
    out = []
    for s in secs:
        ii = [i for i, t in enumerate(bars) if s["start"] - 0.3 <= t < s["end"] - 0.3]
        if ii:
            ph = max(range(4), key=lambda p: np.mean([strength[i] for i in ii[p::4]] or [0]))
            out += [round(float(bars[i]), 3) for i in ii[ph::4]]
    return sorted(set(out))


def near_stats(grid, acc, win=0.10):
    """share of grid marks within win of an accent, signed median distance (ms, + = grid late), share within 0.08 s."""
    grid = np.asarray(grid)
    i = np.clip(np.searchsorted(acc, grid), 1, len(acc) - 1)
    d = np.where(np.abs(acc[i] - grid) < np.abs(acc[i - 1] - grid), grid - acc[i], grid - acc[i - 1])
    hit = np.abs(d) <= win
    return float(hit.mean()), (float(np.median(d[hit]) * 1000) if hit.any() else float("nan")), float((np.abs(d) <= 0.08).mean())


def grid(cfg, song, sections=None, debug=False):
    path = song_path(cfg, song)
    bar_s = song["bar_s"]
    bpb = song["beats_per_bar"]
    pulses = song["track_pulses"] or bpb
    if sections is None:
        ana_path = song_path(cfg, song, "analysis_file") if song["analysis_file"] else path
        sections = analyse(ana_path)["sections"]
    bt, st, dur = track(path, bar_s, pulses, sections, 150 if song["rubato"] else 400, song["steady_kick"], debug)
    beats = []
    for a, b in zip(bt[:-1], bt[1:]):
        beats += list(a + (b - a) * np.arange(pulses) / pulses)
    if len(bt):
        beats.append(bt[-1])
    beats = np.array(beats)
    acc, rank = accents(load(path))
    ibi = np.diff(bt) if len(bt) > 1 else np.array([0.0])
    hb, mb, w2b = near_stats(bt, acc) if len(acc) > 1 else (0, float("nan"), 0)
    entry = {"bar_s": bar_s, "beats_per_bar": bpb, "pulses_per_bar": pulses, "rubato": song["rubato"],
             "bars": [round(float(t), 4) for t in bt], "bar_strength": [round(float(v), 3) for v in st],
             "beats": [round(float(t), 4) for t in beats], "phrases": phrases_from(bt, st, sections),
             "accents": [round(float(t), 4) for t in acc], "accent_rank": [round(float(v), 3) for v in rank],
             "sections": sections, "duration": round(dur, 3)}
    report = {"bars": len(bt), "bar_median_s": round(float(np.median(ibi)), 3),
              "bar_p10_p90_s": [round(float(np.percentile(ibi, 10)), 3), round(float(np.percentile(ibi, 90)), 3)],
              "bars_near_note_pct": round(100 * hb, 1), "grid_vs_note_ms": round(mb, 1), "bars_within_2fr_pct": round(100 * w2b, 1)}
    return entry, report


def file_lag_ms(path_a, path_b, seconds=30):
    """Time offset of b against a (ms), e.g. a remux against its source. + = b later."""
    ya, yb = load(path_a), load(path_b)
    n = seconds * SR
    X = np.fft.rfft(ya[:n], 2 ** 21)
    Y = np.fft.rfft(yb[:n], 2 ** 21)
    cc = np.fft.irfft(np.conj(X) * Y)
    lag = int(np.argmax(cc))
    lag = lag if lag < 2 ** 20 else lag - 2 ** 21
    return lag / SR * 1000


# ---------------------------------------------------------------- click check
def click_wav(song_file, g, out_path, sr=44100):
    """Song at -6 dB with clicks: high click = downbeat, low tick = beat, double click = phrase start."""
    import subprocess
    from scipy.io import wavfile

    def click(f, ms, amp):
        t = np.arange(int(sr * ms / 1000)) / sr
        return amp * np.sin(2 * np.pi * f * t) * np.exp(-t * 60)

    hi, lo = click(2000, 40, 0.5), click(1000, 25, 0.22)
    raw = subprocess.run([media._TOOLS["ffmpeg"], "-v", "error", "-i", song_file, "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, np.float32).reshape(-1, 2) * 0.5
    c = np.zeros(len(y), np.float32)

    def put(t, k):
        i = int(round(t * sr))
        if 0 <= i < len(c) - len(k):
            c[i:i + len(k)] += k

    bars = set(round(t, 3) for t in g["bars"])
    for t in g["beats"]:
        if round(t, 3) not in bars:
            put(t, lo)
    for t in g["bars"]:
        put(t, hi)
    for t in g["phrases"]:
        put(t + 0.06, hi)
    mix = np.clip(y + c[:, None], -1, 1)
    wavfile.write(out_path, sr, (mix * 32767).astype(np.int16))
    return out_path


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Music grid (read-only on songs)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--song", help="only this song file (as in the config)")
    ap.add_argument("--clicks", action="store_true", help="also write click-check WAVs")
    ap.add_argument("--out", help="grid JSON (default <work>/music/grid.json)")
    a = ap.parse_args(argv)
    cfg = wfconfig.load(a.config)
    media.set_tools(cfg)
    out = a.out or wfconfig.work_path(cfg, "music", "grid.json")
    media.ensure_dir(os.path.dirname(out))
    result = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
    for song in cfg["music"]:
        if a.song and song["file"] != a.song:
            continue
        if not song["bar_s"]:
            print("%s: no bar_s hint in the config; estimate it by ear first (see music method)" % song["file"])
            continue
        entry, rep = grid(cfg, song)
        name = os.path.basename(song["file"])
        result[name] = entry
        print(name, json.dumps(rep))
        if a.clicks:
            cdir = media.ensure_dir(wfconfig.work_path(cfg, "music", "grid_check"))
            click_wav(song_path(cfg, song), entry, os.path.join(cdir, os.path.splitext(name)[0] + "_grid.wav"))
    json.dump(result, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("wrote", out)
