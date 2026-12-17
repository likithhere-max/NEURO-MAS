"""
SYNTHETIC sensor recordings, measured with the app's own extractors (app/ml/signals.py). "altered" means the
simulator changed the waveform; it does not mean any disease. These test the pipeline; they are not recordings.
"""
from __future__ import annotations

import io
import wave

import numpy as np
import pandas as pd

from app.ml import signals as S

MODALITY_FEATURES = {
    "voice": ["voice_f0_sd_semitones", "voice_jitter_pct", "voice_shimmer_pct", "voice_hnr_db"],
    "gait": ["cadence_spm", "step_time_cv", "step_time_asymmetry"],
    "spiral": ["spiral_deviation", "spiral_speed_cv", "spiral_duration_s", "spiral_wobble"],
    "tremor": ["tremor_rms_ms2", "peak_concentration"],
}


def _as_made(*raw):
    return raw


def _tremor(r, altered, damage=_as_made):
    fs = 100
    t = np.arange(0, 8, 1 / fs)
    amp = r.lognormal(np.log(0.45 if altered else 0.09), 0.6)
    f = r.uniform(3.8, 7.5) if altered else r.uniform(7, 11)
    xyz = r.normal(0, r.uniform(0.02, 0.08), (len(t), 3)) + [0, 0, 9.81]
    xyz[:, 0] += amp * np.sin(2 * np.pi * f * t + r.uniform(0, 6))
    t, xyz = damage(t, xyz)
    out = S.tremor(t.tolist(), xyz.tolist())
    return None if out["status"] != "measured" else {**out["metrics"], **out["details"]}


def _gait(r, altered, damage=_as_made):
    fs = 50
    t = np.arange(0, 20, 1 / fs)
    cadence = r.normal(96 if altered else 108, 10) / 60
    cv = max(0.005, r.normal(0.085 if altered else 0.035, 0.025))
    asym = abs(r.normal(0.07 if altered else 0.02, 0.025))
    times, now, k = [], 0.3, 0
    while now < 20:
        times.append(now)
        now += (1 / cadence) * (1 + r.normal(0, cv)) * (1 + (asym / 2 if k % 2 else -asym / 2))
        k += 1
    mag = 9.81 + r.normal(0, 0.15, len(t))
    for s in times:
        mag += r.uniform(2.2, 3.0) * np.exp(-0.5 * ((t - s) / 0.07) ** 2)
    t, xyz = damage(t, np.column_stack([np.zeros_like(t), np.zeros_like(t), mag]))
    out = S.gait(t.tolist(), xyz.tolist())
    return None if out["status"] != "measured" else out["metrics"]


def _voice(r, altered, damage=_as_made):
    fs = 16000
    f0 = r.uniform(100, 230)
    jitter = abs(r.normal(0.016 if altered else 0.005, 0.005))
    shimmer = abs(r.normal(0.09 if altered else 0.035, 0.025))
    wobble = abs(r.normal(0.018 if altered else 0.006, 0.006))
    x, now, phase = [], 0.0, r.uniform(0, 6)
    while now < 2.2:
        period = (1 / f0) * (1 + r.normal(0, jitter) + wobble * np.sin(2 * np.pi * 4 * now + phase))
        n = max(20, int(round(period * fs)))
        a = 0.45 * max(0.2, 1 + r.normal(0, shimmer))
        k = np.arange(n) / n
        x.extend(a * (np.sin(2 * np.pi * k) + 0.35 * np.sin(4 * np.pi * k)) / 1.3)
        now += n / fs
    x = np.asarray(x) + r.normal(0, abs(r.normal(0.02 if altered else 0.008, 0.006)), len(x))
    x, fs = damage(x, fs)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(fs)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    out = S.voice(buf.getvalue())
    return None if out["status"] != "measured" else out["metrics"]


def _spiral(r, altered, damage=_as_made):
    n = 400
    u = np.linspace(0.02, 1, n)
    theta = u * 6 * np.pi
    wob = abs(r.normal(3.2 if altered else 2.0, 1.6))
    radius = 180 * u + wob * np.sin(theta * r.uniform(6, 11)) + r.normal(0, abs(r.normal(1.5 if altered else 1.1, .5)), n)
    dur = max(4.0, r.normal(15 if altered else 12, 4))
    dt = np.clip(1 + r.normal(0, abs(r.normal(0.42 if altered else 0.32, 0.12)), n), 0.1, None)
    time = np.cumsum(dt) / dt.sum() * dur
    (points,) = damage(np.column_stack([200 + radius * np.cos(theta), 200 + radius * np.sin(theta), time]))
    out = S.spiral(points.tolist())
    return None if out["status"] != "measured" else out["metrics"]


GENERATORS = {"voice": _voice, "gait": _gait, "spiral": _spiral, "tremor": _tremor}


def signal_cohort(modality: str, seed: int, n: int) -> pd.DataFrame:
    """One recording per synthetic person. Recordings the extractor refuses are dropped and counted."""
    rows, refused = [], 0
    for i in range(n):
        r = np.random.default_rng([seed, 5, list(GENERATORS).index(modality), i])
        altered = int(r.random() < 0.5)
        m = GENERATORS[modality](r, bool(altered))
        if m is None:
            refused += 1
            continue
        rows.append({"patient_id": f"SYN-S{seed}-{modality}-{i:05d}", "label_altered": altered,
                     **{f: m.get(f) for f in MODALITY_FEATURES[modality]}})
    frame = pd.DataFrame(rows)
    frame.attrs["refused_by_extractor"] = refused
    return frame
