"""
How well could ANY model predict the simulated escalation? (SYNTHETIC)

An "oracle" that is told every hidden setting of each simulated patient (their baseline, trend, fluctuation, noise
level, usual adherence, the week of a one-off bad week) and the generator's rules, and does not know only when, or
whether, an escalation will start. It computes the exact probability from the same weeks a model sees. No model
working from the data alone can be expected to rank windows better, so its precision and recall are a ceiling.

Approximations: clipping of severity and sleep is ignored.

    python -m ml.research.escalation_ceiling
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn import metrics as M

from ml.research import escalation
from ml.synthetic import engine
from ml.synthetic.spec import TRAJECTORIES

STARTS = range(9, 21)
P_ESCALATES = 0.28
WEEKS = 24


def hidden(cfg: engine.Config, i: int) -> dict:
    """Replays engine.timeline's random draws, in the same order, to recover what the patient was made from."""
    r = engine._rng(cfg, 3, i)
    course = TRAJECTORIES[int(r.integers(len(TRAJECTORIES)))]
    base = float(np.clip(r.normal(4.2, 1.3), 1.5, 7))
    slopes = {"stable": r.normal(0, 0.012), "improving": -abs(r.normal(0.11, 0.05)),
              "worsening": abs(r.normal(0.11, 0.05)), "fluctuating": r.normal(0, 0.02)}
    amp = r.uniform(0.9, 1.9) if course == "fluctuating" else r.uniform(0.0, 0.25)
    period, phase = r.uniform(5, 10), r.uniform(0, 2 * np.pi)
    noise = r.uniform(0.25, 0.6) * (1.0 if cfg.name in engine.IN_DISTRIBUTION else 1.4)
    adherence0 = float(np.clip(r.beta(9, 2), 0.3, 1))
    start = int(r.integers(9, WEEKS - 3)) if r.random() < P_ESCALATES else None
    r.uniform(1.8, 3.5)
    spike = int(r.integers(7, WEEKS)) if r.random() < 0.15 else None
    return {"base": base, "slope": slopes[course], "amp": amp, "period": period, "phase": phase, "noise": noise,
            "adherence0": adherence0, "start": start, "spike": spike}


def _log_likelihood(h: dict, past: pd.DataFrame, start: int | None) -> float:
    w = past["week"].to_numpy(float)
    build = np.zeros_like(w) if start is None else np.clip((w - (start - 5)) / 5, 0, 1)
    sev = past["severity"].to_numpy(float)
    keep = w != (h["spike"] if h["spike"] is not None else -1)
    mean = h["base"] + h["slope"] * w + h["amp"] * np.sin(2 * np.pi * w / h["period"] + h["phase"]) + 0.9 * build
    res, wk = (sev - mean)[keep], w[keep]
    var = h["noise"] ** 2 * (1 - 0.45 ** (2 * (wk + 1))) / (1 - 0.45 ** 2)
    lag = np.abs(wk[:, None] - wk[None, :])
    cov = 0.45 ** lag * np.where(wk[:, None] <= wk[None, :], var[:, None], var[None, :])
    total = -0.5 * (res @ np.linalg.solve(cov, res))            # the determinant does not depend on `start`
    adh, mu = past["adherence"].to_numpy(float), h["adherence0"] - 0.28 * build
    total += np.sum(np.where(adh >= 1.0, norm.logsf(0.995, mu, 0.07),
                             np.where(adh <= 0.0, norm.logcdf(0.005, mu, 0.07), norm.logpdf(adh, mu, 0.07))))
    total += np.sum(norm.logpdf(past["sleep_hours"].to_numpy(float), 7.3 - 0.22 * sev - 0.5 * build, 0.5))
    return float(total)


def oracle(cfg: engine.Config, frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, pd.DataFrame]:
    _, y, about = escalation.windows(frame)
    p = np.zeros(len(y))
    by_patient = dict(tuple(frame.groupby("patient_id", sort=False)))
    cache: dict[str, dict] = {}
    for n, row in enumerate(about.itertuples()):
        pid, end = row.patient_id, row.end
        h = cache.setdefault(pid, hidden(cfg, int(pid.rsplit("-L", 1)[1])))
        assert (h["start"] if h["start"] is not None else -1) == row.start, "replay does not match the generator"
        past = by_patient[pid][by_patient[pid]["week"] <= end]
        options = [None] + [s for s in STARTS if s > end]
        prior = np.array([1 - P_ESCALATES] + [P_ESCALATES / len(STARTS)] * (len(options) - 1))
        ll = np.array([_log_likelihood(h, past, s) for s in options])
        post = prior * np.exp(ll - ll.max())
        post /= post.sum()
        p[n] = sum(q for s, q in zip(options, post) if s is not None and s <= end + escalation.HORIZON)
    return p, y, about


def limits(y: np.ndarray, p: np.ndarray) -> dict:
    precision, recall, _ = M.precision_recall_curve(y, p)
    best = lambda mask, values: float(values[mask].max()) if mask.any() else 0.0
    return {"pr_auc": float(M.average_precision_score(y, p)), "roc_auc": float(M.roc_auc_score(y, p)),
            "best_recall_with_precision_0.90": best(precision >= 0.90, recall),
            "best_precision_with_recall_0.95": best(recall >= 0.95, precision),
            "best_precision_with_recall_0.90": best(recall >= 0.90, precision),
            "best_precision_with_recall_0.80": best(recall >= 0.80, precision),
            "best_f1": float(np.max(2 * precision * recall / np.maximum(precision + recall, 1e-9)))}
