"""
Feature definitions shared by training and serving, so both always compute the same thing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ml.synthetic.spec import HISTORY, SYMPTOM_NAMES

CONTEXT = ["age", "duration_weeks", "sudden_onset", "severity", "sleep_hours", "activity_minutes",
           "function_limitation", "on_medication", "adherence", "recent_medication_change"]
PROFILE_FEATURES = SYMPTOM_NAMES + [f"hx_{h}" for h in HISTORY] + CONTEXT

# One series, expressed relative to the patient's own earlier readings, so it works for any metric once it is
# oriented so that "higher" means "worse".
SERIES_FEATURES = ["z_last", "z_recent3", "z_max_recent3", "z_step", "slope_z_per_week", "recent_slope_z",
                   "volatility_ratio", "turning_share", "n_readings", "span_weeks", "max_gap_weeks"]
MIN_SERIES = 8


def _theil_slope(t: np.ndarray, y: np.ndarray) -> float:
    i, j = np.triu_indices(len(y), 1)
    dt = t[j] - t[i]
    ok = dt > 0
    return float(np.median((y[j] - y[i])[ok] / dt[ok])) if ok.any() else 0.0


def series_features(weeks, values) -> dict | None:
    """None when there are fewer than MIN_SERIES readings. The first six readings at most form the baseline."""
    t, y = np.asarray(weeks, float), np.asarray(values, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    if len(y) < MIN_SERIES:
        return None
    order = np.argsort(t, kind="stable")
    t, y = t[order], y[order]
    head = y[:max(4, min(6, len(y) // 2))]
    centre = float(np.median(head))
    spread = float(np.median(np.abs(np.diff(y[:len(head) + 2])))) * 1.05
    scale = max(spread, 0.05 * abs(centre), 1e-6 + 0.02 * float(np.ptp(y)), 1e-9)
    z = np.clip((y - centre) / scale, -25, 25)
    steps = np.diff(z)
    turns = float(np.mean(np.sign(steps[1:]) != np.sign(steps[:-1]))) if len(steps) > 1 else 0.0
    early, late = np.diff(z[:len(z) // 2]), np.diff(z[len(z) // 2:])
    return {"z_last": z[-1], "z_recent3": float(z[-3:].mean()), "z_max_recent3": float(z[-3:].max()),
            "z_step": float(z[-1] - np.median(z[-5:-1])), "slope_z_per_week": _theil_slope(t, z),
            "recent_slope_z": _theil_slope(t[-6:], z[-6:]),
            "volatility_ratio": float((np.std(late) + 0.1) / (np.std(early) + 0.1)), "turning_share": turns,
            "n_readings": float(len(y)), "span_weeks": float(t[-1] - t[0]), "max_gap_weeks": float(np.diff(t).max())}


# Escalation risk also looks at what tends to change first: sleep, medicine adherence and activity, in their own units.
CONTEXT_CHANNELS = ["sleep_hours", "adherence", "activity_minutes"]
CHANNELS = ["severity"] + CONTEXT_CHANNELS
HISTORY_WEEKS = 8
# The weeks themselves, relative to the patient's own first readings: a model can then see the shape of a build-up,
# which a single slope flattens.
HISTORY_FEATURES = ([f"{c}_lag{k}" for c in CHANNELS for k in range(HISTORY_WEEKS - 1, -1, -1)]
                    + [f"{c}_ramp{k}" for c in CHANNELS for k in (2, 3, 5)]
                    + [f"sleep_unexplained{k}" for k in (1, 2, 3, 5)])
RISK_FEATURES = SERIES_FEATURES + [f"{c}_{s}" for c in CONTEXT_CHANNELS for s in ("change", "slope")] + HISTORY_FEATURES
MIN_CONTEXT = 8


def _mean(a: np.ndarray) -> float:
    a = a[np.isfinite(a)]
    return float(a.mean()) if len(a) else float("nan")


def history_features(series: dict) -> dict:
    """`series` maps each of CHANNELS to (weeks, values), each sorted and without gaps in the values. A week with
    no reading stays unknown (NaN). The last week is the last week with a severity reading."""
    at = {c: {int(w): float(v) for w, v in zip(*series[c])} for c in CHANNELS}
    weeks = sorted(at["severity"])
    end = weeks[-1]
    out: dict[str, float] = {}
    grid = range(end - HISTORY_WEEKS + 1, end + 1)
    for c in CHANNELS:
        base = float(np.median(series[c][1][:6]))
        d = np.array([at[c].get(w, np.nan) - base for w in grid])
        out.update({f"{c}_lag{HISTORY_WEEKS - 1 - i}": float(d[i]) for i in range(HISTORY_WEEKS)})
        for k in (2, 3, 5):
            recent, weight = d[-k:], np.arange(1, k + 1.0)
            ok = np.isfinite(recent)
            out[f"{c}_ramp{k}"] = float((recent[ok] * weight[ok]).sum() / weight[ok].sum()) if ok.any() else np.nan
    # sleep beyond what the same week's severity explains, by the patient's own early weeks
    shared = [w for w in weeks if w in at["sleep_hours"]]
    early = shared[:8]
    x = np.array([at["severity"][w] for w in early])
    z = np.array([at["sleep_hours"][w] for w in early])
    if len(early) >= 3 and x.std() > 0.3:
        intercept, slope = np.linalg.lstsq(np.c_[np.ones(len(x)), x], z, rcond=None)[0]
    else:
        intercept, slope = (float(z.mean()) if len(z) else np.nan), 0.0
    unexplained = np.array([at["sleep_hours"].get(w, np.nan) - (intercept + slope * at["severity"].get(w, np.nan))
                            for w in grid])
    out.update({f"sleep_unexplained{k}": _mean(unexplained[-k:]) for k in (1, 2, 3, 5)})
    return out


def risk_features(weeks, severity, context: dict) -> dict | None:
    """`context` maps each of CONTEXT_CHANNELS to (weeks, values). None unless every series is long enough, or
    when severity is not on the 0-10 scale the model learned."""
    base = series_features(weeks, severity)
    if base is None:
        return None
    t, y = np.asarray(weeks, float), np.asarray(severity, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    if y.min() < 0 or y.max() > 10:
        return None
    order = np.argsort(t, kind="stable")
    series = {"severity": (t[order], y[order])}
    for name in CONTEXT_CHANNELS:
        t, y = (np.asarray(a, float) for a in context.get(name, ([], [])))
        ok = np.isfinite(t) & np.isfinite(y)
        t, y = t[ok], y[ok]
        if len(y) < MIN_CONTEXT:
            return None
        order = np.argsort(t, kind="stable")
        t, y = t[order], y[order]
        base[f"{name}_change"] = float(y[-3:].mean() - np.median(y[:6]))
        base[f"{name}_slope"] = _theil_slope(t[-6:], y[-6:])
        series[name] = (t, y)
    base.update(history_features(series))
    return base


def profile_matrix(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.reindex(columns=PROFILE_FEATURES).astype(float)
