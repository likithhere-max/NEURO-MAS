"""
Signal processing for tremor, gait, voice and spiral drawing.

These are measurements of one recording, NOT disease detectors: no model here has been trained or validated on
patients. Every analyzer abstains (status="abstained" with a reason) when the recording cannot support the number.
Phone sensors, microphones and touch screens differ, so compare recordings only from the same device and task.
"""
from __future__ import annotations

import io
import math
import wave

import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt, welch

DISCLAIMER = "Research measurement from one recording. Not validated for diagnosis."


def _abstain(reason: str) -> dict:
    return {"status": "abstained", "reason": reason, "metrics": {}, "disclaimer": DISCLAIMER}


def _ok(metrics: dict, details: dict, notes: list[str] | None = None) -> dict:
    """`notes` say why a measurement that could be taken should be read with caution."""
    return {"status": "measured", "metrics": {k: round(float(v), 4) for k, v in metrics.items()},
            "details": details, "disclaimer": DISCLAIMER,
            "quality": {"level": "limited" if notes else "adequate", "notes": notes or []}}


GRAVITY_RANGE = (7.0, 13.0)          # median size of an accelerometer reading that includes gravity, m/s^2


def _motion_problem(t: np.ndarray, a: np.ndarray) -> str | None:
    """Faults a phone recording can have that would still produce numbers."""
    if a.ndim != 2 or a.shape[1] != 3 or len(a) != len(t) or len(a) < 10 or not np.isfinite(a).all():
        return None                                   # reported by _uniform
    if np.ptp(a, axis=0).max() == 0:
        return "the sensor returned the same value throughout"
    top = float(np.abs(a).max())
    if top >= 19.0 and float(np.mean(np.abs(a) >= top * 0.999)) > 0.01:
        return "the sensor reached its limit; the recording is clipped"
    size = float(np.median(np.linalg.norm(a, axis=1)))
    if not GRAVITY_RANGE[0] <= size <= GRAVITY_RANGE[1]:
        return "readings do not include gravity in m/s^2 (another unit, or gravity already removed)"
    gaps = np.diff(np.sort(t))
    gaps = gaps[gaps > 0]
    if len(gaps) and float(np.mean(gaps > 2.5 * np.median(gaps))) > 0.1:
        return "samples arrived too irregularly"
    return None


def _moved(fs: float, a: np.ndarray) -> float:
    """Largest change of direction of gravity between one-second stretches, in degrees."""
    n = int(fs)
    parts = [a[i:i + n].mean(axis=0) for i in range(0, len(a) - n + 1, n)]
    if len(parts) < 2:
        return 0.0
    unit = np.array([v / (np.linalg.norm(v) or 1.0) for v in parts])
    middle = np.median(unit, axis=0)
    middle = middle / (np.linalg.norm(middle) or 1.0)
    return float(np.degrees(np.arccos(np.clip(unit @ middle, -1, 1))).max())


def _uniform(t: np.ndarray, x: np.ndarray, min_seconds: float, min_hz: float):
    """Sort, de-duplicate and linearly resample onto a uniform grid. Returns (fs, grid, data) or an abstention."""
    if len(t) < 10 or not (np.isfinite(t).all() and np.isfinite(x).all()):
        return _abstain("too few samples, or non-numeric values")
    order = np.argsort(t, kind="stable")
    t, x = t[order], x[order]
    keep = np.concatenate(([True], np.diff(t) > 0))
    t, x = t[keep], x[keep]
    duration = float(t[-1] - t[0]) if len(t) > 1 else 0.0
    if duration < min_seconds:
        return _abstain(f"recording is {duration:.1f} s; need at least {min_seconds:.0f} s")
    gaps = np.diff(t)
    fs = 1.0 / float(np.median(gaps))
    if fs < min_hz:
        return _abstain(f"sampling rate {fs:.0f} Hz is below the {min_hz:.0f} Hz needed")
    if gaps.max() > 0.5:
        return _abstain("the recording has a gap longer than 0.5 s")
    fs = min(fs, 500.0)
    grid = np.arange(t[0], t[-1], 1.0 / fs)
    data = np.column_stack([np.interp(grid, t, x[:, i]) for i in range(x.shape[1])])
    return fs, grid, data


def tremor(t: list[float], xyz: list[list[float]]) -> dict:
    """Accelerometer (m/s^2) while holding still. Dominant frequency and size of 3-12 Hz shaking."""
    t, xyz = np.asarray(t, float), np.asarray(xyz, float)
    if problem := _motion_problem(t, xyz):
        return _abstain(problem)
    u = _uniform(t, xyz, min_seconds=5, min_hz=30)
    if isinstance(u, dict):
        return u
    fs, _, a = u
    turned = _moved(fs, a)
    if turned > 25:
        return _abstain("the phone was turned while recording; hold it still and try again")
    sos = butter(4, [1.0, min(15.0, fs / 2 * 0.9)], btype="bandpass", fs=fs, output="sos")
    f_sig = sosfiltfilt(sos, a, axis=0)                      # removes gravity and slow drift
    freqs, psd = welch(f_sig, fs=fs, nperseg=min(len(f_sig), int(fs * 4)), axis=0)
    total = psd.sum(axis=1)                                  # orientation-independent
    band = (freqs >= 3) & (freqs <= 12)
    df = float(freqs[1] - freqs[0])
    band_power = float(total[band].sum() * df)
    rms = math.sqrt(band_power)
    all_power = float(total[(freqs >= 1) & (freqs <= 15)].sum() * df)
    peak = float(freqs[band][np.argmax(total[band])])
    concentration = float(total[band & (np.abs(freqs - peak) <= 1.0)].sum() * df / all_power) if all_power > 0 else 0.0
    metrics = {"tremor_rms_ms2": rms}
    rhythmic = rms >= 0.05 and concentration >= 0.5
    if rhythmic:
        metrics["shake_peak_hz"] = peak
    notes = []
    if fs < 50:
        notes.append("low sampling rate")
    if turned > 12:
        notes.append("the phone moved during the recording")
    return _ok(metrics, {"rhythmic_oscillation": rhythmic, "peak_concentration": round(concentration, 3),
                         "sampling_hz": round(fs, 1)}, notes)


def gait(t: list[float], xyz: list[list[float]], distance_m: float | None = None) -> dict:
    """Phone on the waist or in a pocket while walking steadily."""
    t, xyz = np.asarray(t, float), np.asarray(xyz, float)
    if problem := _motion_problem(t, xyz):
        return _abstain(problem)
    u = _uniform(t, xyz, min_seconds=8, min_hz=20)
    if isinstance(u, dict):
        return u
    fs, grid, a = u
    mag = np.linalg.norm(a, axis=1)
    sos = butter(4, [0.5, 3.5], btype="bandpass", fs=fs, output="sos")
    s = sosfiltfilt(sos, mag - mag.mean())
    if np.std(s) < 0.3:
        return _abstain("too little movement to find steps")
    peaks, _ = find_peaks(s, distance=max(1, int(0.3 * fs)), prominence=max(0.3, 0.6 * float(np.std(s))))
    if len(peaks) < 10:
        return _abstain(f"found {len(peaks)} steps; need at least 10")
    steps = np.diff(grid[peaks])
    steps = steps[(steps > 0.25) & (steps < 2.0)]
    if len(steps) < 9:
        return _abstain("steps were too irregular to time")
    odd, even = steps[0::2].mean(), steps[1::2].mean()
    metrics = {"cadence_spm": 60.0 / steps.mean(), "step_time_cv": steps.std(ddof=1) / steps.mean(),
               "step_time_asymmetry": abs(odd - even) / ((odd + even) / 2)}
    if distance_m:
        metrics["gait_speed_m_s"] = distance_m / float(grid[-1] - grid[0])
    notes = []
    if len(steps) < 20:
        notes.append("few steps: variability and asymmetry are rough")
    if fs < 40:
        notes.append("low sampling rate")
    return _ok(metrics, {"steps_detected": int(len(peaks)), "sampling_hz": round(fs, 1)}, notes)


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() != 2 or w.getcomptype() != "NONE":
                raise ValueError("only 16-bit PCM WAV is supported")
            fs, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
            if not (8000 <= fs <= 96000) or n > fs * 60:
                raise ValueError("need 8-96 kHz and at most 60 s")
            x = np.frombuffer(w.readframes(n), dtype="<i2").astype(float) / 32768.0
    except (wave.Error, EOFError) as exc:
        raise ValueError("not a readable WAV file") from exc
    return (x.reshape(-1, ch).mean(axis=1) if ch > 1 else x), fs


MIN_HNR_DB = 8.0


def voice(data: bytes) -> dict:
    """A sustained vowel ("aaah"). Pitch, jitter, shimmer and harmonics-to-noise ratio, cycle by cycle."""
    x, fs = read_wav(data)
    frame, hop = int(0.04 * fs), int(0.01 * fs)
    if len(x) < fs * 1.5:
        return _abstain("need at least 1.5 s of sound")
    starts = range(0, len(x) - frame, hop)
    energy = np.array([np.sqrt(np.mean(x[i:i + frame] ** 2)) for i in starts])
    if energy.max() < 0.01:
        return _abstain("the recording is nearly silent")
    if np.mean(np.abs(x) > 0.99) > 0.01:
        return _abstain("the recording is clipped; move away from the microphone")
    loud = energy > 0.2 * np.percentile(energy, 95)
    lo_lag, hi_lag = int(fs / 500), int(fs / 70)
    f0s, rs, voiced = [], [], []
    for k, i in enumerate(starts):
        if not loud[k]:
            continue
        seg = x[i:i + frame] - x[i:i + frame].mean()
        spec = np.fft.rfft(seg, 2 * frame)
        ac = np.fft.irfft(spec * np.conj(spec))[:frame]
        if ac[0] <= 0:
            continue
        # unbiased normalised autocorrelation
        ac = ac / ac[0] * frame / (frame - np.arange(frame))
        window = ac[lo_lag:min(hi_lag, frame - 1)]
        cand, _ = find_peaks(window)
        cand = [c for c in cand if window[c] >= 0.9 * window[cand].max()] if len(cand) else []
        if not cand:
            continue
        lag = cand[0] + lo_lag                               # shortest strong lag avoids octave errors
        r = float(min(ac[lag], 0.999999))
        if r >= 0.5:
            f0s.append(fs / lag)
            rs.append(r)
            voiced.append(i)
    if len(f0s) < 50:
        return _abstain("less than 0.5 s of steady voiced sound was found")
    steady = len(f0s) / max(int(loud.sum()), 1)
    if steady < 0.6:
        return _abstain("too much of the sound has no clear pitch: background noise, or not a steady vowel")

    f0 = float(np.median(f0s))
    period = fs / f0
    a, b = voiced[0], voiced[-1] + frame
    sos = butter(4, min(f0 * 1.8, fs / 2 * 0.9), btype="lowpass", fs=fs, output="sos")
    smooth = sosfiltfilt(sos, x)
    peaks = [a + int(np.argmax(smooth[a:a + int(period) + 1]))]
    while peaks[-1] + int(1.3 * period) < min(b, len(x) - 1):
        s0, s1 = peaks[-1] + int(0.7 * period), peaks[-1] + int(1.3 * period)
        peaks.append(s0 + int(np.argmax(smooth[s0:s1])))
    pos, amp = [], []
    for p in peaks:
        if 0 < p < len(x) - 1:
            l, c, r_ = smooth[p - 1:p + 2]
            den = l - 2 * c + r_
            pos.append(p + (0.5 * (l - r_) / den if den else 0.0))     # parabolic sub-sample peak
            seg = x[max(0, p - int(period / 2)):p + int(period / 2)]
            amp.append(float(seg.max() - seg.min()))
    periods = np.diff(pos) / fs
    good = (periods > 0.7 / f0) & (periods < 1.3 / f0)
    if good.sum() < 30:
        return _abstain("could not follow enough voice cycles")
    pairs = good[:-1] & good[1:]
    jitter = 100 * np.mean(np.abs(np.diff(periods))[pairs]) / periods[good].mean()
    amp = np.asarray(amp)
    shimmer = 100 * np.mean(np.abs(np.diff(amp))) / amp.mean()
    mean_r = float(np.mean(rs))
    semitones = 12 * np.log2(np.asarray(f0s) / f0)
    hnr = 10 * math.log10(mean_r / (1 - mean_r))
    if hnr < MIN_HNR_DB:
        # noise and a very breathy voice cannot be told apart here, and neither leaves cycles that can be measured
        return _abstain("the voice is buried in noise or breath; record again somewhere quiet, close to the microphone")
    return _ok({"voice_f0_hz": f0, "voice_f0_sd_semitones": float(np.std(semitones)), "voice_jitter_pct": jitter,
                "voice_shimmer_pct": shimmer, "voice_hnr_db": hnr},
               {"voiced_seconds": round(len(f0s) * 0.01, 2), "cycles": int(good.sum()), "sample_rate": fs},
               [note for bad, note in ((steady < 0.85, "noise or breaks in the voice"),
                                       (len(f0s) < 100, "less than 1 s of steady voice"),
                                       (energy.max() < 0.05, "very quiet recording"),
                                       (hnr < 12, "noisy or breathy: jitter and shimmer are less reliable"),
                                       (fs < 16000, "low sample rate")) if bad])


def spiral(points: list[list[float]]) -> dict:
    """Points [x, y, t_seconds] of a spiral drawn outwards from the centre."""
    p = np.asarray(points, float)
    if p.ndim != 2 or p.shape[1] != 3 or len(p) < 50 or not np.isfinite(p).all():
        return _abstain("need at least 50 points of [x, y, time]")
    p = p[np.argsort(p[:, 2], kind="stable")]
    p = p[np.concatenate(([True], np.diff(p[:, 2]) > 0))]
    jumps = np.hypot(*np.diff(p[:, :2], axis=0).T)
    extent = float(np.ptp(p[:, :2], axis=0).max())
    if extent > 0 and jumps.max() > max(0.2 * extent, 12 * np.median(jumps)):
        return _abstain("the line jumps; draw the spiral without lifting your finger")
    centre = p[0, :2]
    d = p[:, :2] - centre
    r = np.hypot(d[:, 0], d[:, 1])
    use = r > 0.08 * r.max() if r.max() > 0 else r > 0
    if r.max() < 50 or use.sum() < 40:
        return _abstain("the drawing is too small")
    theta = np.unwrap(np.arctan2(d[use, 1], d[use, 0]))
    turns = abs(theta[-1] - theta[0]) / (2 * math.pi)
    if turns < 2:
        return _abstain(f"only {turns:.1f} turns were drawn; draw at least 2")
    slope, inter = np.polyfit(theta, r[use], 1)              # Archimedean spiral r = a + b*theta
    resid = r[use] - (inter + slope * theta)
    spacing = abs(slope) * 2 * math.pi
    if spacing <= 0 or np.std(r[use] - r[use].mean()) == 0:
        return _abstain("this does not look like a spiral")
    deviation = math.sqrt(float(np.mean(resid ** 2))) / r.max()
    t = p[use, 2]
    step = np.hypot(*np.diff(p[:, :2], axis=0).T)
    speed = step / np.diff(p[:, 2])
    metrics = {"spiral_deviation": deviation, "spiral_speed_cv": np.std(speed) / np.mean(speed),
               "spiral_duration_s": p[-1, 2] - p[0, 2]}
    u = _uniform(t, resid[:, None], min_seconds=3, min_hz=20)
    if not isinstance(u, dict):
        fs, _, res = u
        hi = min(12.0, fs / 2 * 0.9)
        sos = butter(4, [3.0, hi], btype="bandpass", fs=fs, output="sos")
        fr, psd = welch(res[:, 0] - res.mean(), fs=fs, nperseg=min(len(res), int(fs * 3)))
        band = (fr >= 3) & (fr <= hi)
        share = float(psd[band].sum() / psd[fr >= 0.5].sum()) if psd[fr >= 0.5].sum() > 0 else 0.0
        wobble = float(np.std(sosfiltfilt(sos, res[:, 0])) / r.max())
        metrics["spiral_wobble"] = wobble
        if share >= 0.4 and wobble >= 0.005:
            metrics["spiral_shake_peak_hz"] = float(fr[band][np.argmax(psd[band])])
    rate = (len(p) - 1) / max(float(p[-1, 2] - p[0, 2]), 1e-9)
    notes = [note for bad, note in ((len(p) < 150, "few points"), (rate < 30, "low sampling rate"),
                                    (turns < 2.5, "barely two turns")) if bad]
    return _ok(metrics, {"turns": round(float(turns), 1), "points": int(len(p))}, notes)
