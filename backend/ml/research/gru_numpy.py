"""
The course network (GRU or LSTM) without torch: input preparation and forward pass in numpy, so the app can run it where only
scikit-learn is installed, and load its weights from a file that cannot execute code (npz, allow_pickle=False).
Training (ml/research/progression_neural.py) uses the same `grid`, so both see identical inputs.
"""
from __future__ import annotations

import numpy as np

MAX_WEEKS = 24


def grid(weeks, values, relative: bool) -> np.ndarray:
    """(L, 2): one row per week from the first reading to the last (at most MAX_WEEKS): value, 'week was missing'.
    Gaps carry the last value forward. `relative` expresses values against the patient's own first weeks."""
    w = np.asarray(weeks, int)
    v = np.asarray(values, float)
    start = max(int(w.min()), int(w.max()) - MAX_WEEKS + 1)
    row = np.full(int(w.max()) - start + 1, np.nan)
    for week, value in zip(w, v):
        if week >= start and np.isfinite(value):
            row[week - start] = value
    missing = np.isnan(row)
    filled = row.copy()
    last = row[~missing][0]
    for i in range(len(filled)):
        last = filled[i] = last if missing[i] else row[i]
    if relative:
        head = filled[:6]
        centre = float(np.median(head))
        spread = float(np.median(np.abs(np.diff(filled[:8])))) * 1.05 if len(filled) > 1 else 0.0
        scale = max(spread, 0.05 * abs(centre), 1e-6 + 0.02 * float(np.ptp(filled)), 1e-9)
        filled = np.clip((filled - centre) / scale, -25, 25)
    return np.column_stack([filled, missing]).astype(np.float32)


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def _gru_layer(x, wi, wh, bi, bh):
    n = wh.shape[1]
    h = np.zeros(n)
    steps = []
    for row in x:
        a, b = wi @ row + bi, wh @ h + bh
        r = _sigmoid(a[:n] + b[:n])
        z = _sigmoid(a[n:2 * n] + b[n:2 * n])
        cand = np.tanh(a[2 * n:] + r * b[2 * n:])
        h = (1 - z) * cand + z * h
        steps.append(h)
    return np.stack(steps)


def _lstm_layer(x, wi, wh, bi, bh):
    n = wh.shape[1]
    h, c = np.zeros(n), np.zeros(n)
    steps = []
    for row in x:
        a = wi @ row + bi + wh @ h + bh
        i, f = _sigmoid(a[:n]), _sigmoid(a[n:2 * n])
        c = f * c + i * np.tanh(a[2 * n:3 * n])
        h = _sigmoid(a[3 * n:]) * np.tanh(c)
        steps.append(h)
    return np.stack(steps)


def logits(weights: dict, sequence: np.ndarray) -> np.ndarray:
    """One normalised sequence (L, inputs) through a stacked GRU or LSTM (torch's equations) and the linear head."""
    kind, step = ("gru", _gru_layer) if "gru.weight_ih_l0" in weights else ("lstm", _lstm_layer)
    if f"{kind}.weight_ih_l0" not in weights:
        raise ValueError("unknown network in the weights file")
    out = sequence.astype(np.float64)
    layer = 0
    while f"{kind}.weight_ih_l{layer}" in weights:
        out = step(out, *(weights[f"{kind}.{part}_l{layer}"] for part in ("weight_ih", "weight_hh", "bias_ih", "bias_hh")))
        layer += 1
    return weights["head.weight"] @ out[-1] + weights["head.bias"]


def probabilities(weights: dict, weeks, values, relative: bool) -> np.ndarray:
    x = (grid(weeks, values, relative) - weights["input_mean"]) / weights["input_std"]
    z = logits(weights, x) / float(weights["temperature"])
    e = np.exp(z - z.max())
    return e / e.sum()
