"""Metrics written into every model card."""
from __future__ import annotations

import numpy as np
from sklearn import metrics as M


def ece(confidence: np.ndarray, correct: np.ndarray, bins: int = 10) -> float:
    idx = np.minimum((confidence * bins).astype(int), bins - 1)
    return float(sum(abs(confidence[idx == b].mean() - correct[idx == b].mean()) * (idx == b).mean()
                     for b in range(bins) if (idx == b).any()))


def reliability(confidence: np.ndarray, correct: np.ndarray, bins: int = 10) -> list[dict]:
    """The points of a reliability diagram: for each confidence band, what was claimed and what happened."""
    idx = np.minimum((confidence * bins).astype(int), bins - 1)
    return [{"low": b / bins, "high": (b + 1) / bins, "n": int((idx == b).sum()),
             "mean_confidence": float(confidence[idx == b].mean()), "observed": float(correct[idx == b].mean())}
            for b in range(bins) if (idx == b).any()]


def classwise_ece(y_true, proba: np.ndarray, classes: list) -> float:
    """Calibration of every class's score, not only the winning one."""
    y = np.asarray(y_true)
    return float(np.mean([ece(proba[:, k], (y == c).astype(float)) for k, c in enumerate(classes)]))


def log_loss(y_true, proba: np.ndarray, classes: list) -> float:
    index = np.array([classes.index(v) for v in np.asarray(y_true).tolist()])
    return float(-np.log(np.clip(proba[np.arange(len(index)), index], 1e-12, 1)).mean())


def bootstrap(groups: np.ndarray, statistic, rounds: int = 1000, seed: int = 0) -> list[float]:
    """95% interval of `statistic(row_indices)`, resampling whole patients."""
    rng = np.random.default_rng(seed)
    ids, which = np.unique(groups, return_inverse=True)
    rows = [np.flatnonzero(which == i) for i in range(len(ids))]
    values = [statistic(np.concatenate([rows[i] for i in rng.integers(0, len(ids), len(ids))])) for _ in range(rounds)]
    return [float(np.quantile(values, 0.025)), float(np.quantile(values, 0.975))]


def report(y_true, proba: np.ndarray, classes: list, pred=None) -> dict:
    y = np.asarray(y_true)
    pred = np.asarray(classes)[proba.argmax(1)] if pred is None else np.asarray(pred)
    p, r, f, n = M.precision_recall_fscore_support(y, pred, labels=classes, zero_division=0)
    onehot = np.column_stack([(y == c).astype(int) for c in classes])
    present = [k for k in range(len(classes)) if 0 < onehot[:, k].sum() < len(y)]
    out = {"n": int(len(y)), "accuracy": float(M.accuracy_score(y, pred)),
           "macro_precision": float(p.mean()), "macro_recall": float(r.mean()), "macro_f1": float(f.mean()),
           "roc_auc_ovr_macro": float(np.mean([M.roc_auc_score(onehot[:, k], proba[:, k]) for k in present])),
           "pr_auc_macro": float(np.mean([M.average_precision_score(onehot[:, k], proba[:, k]) for k in present])),
           "brier_multiclass": float(np.mean(((proba - onehot) ** 2).sum(1))),
           "expected_calibration_error": ece(proba.max(1), (np.asarray(classes)[proba.argmax(1)] == y).astype(float)),
           "reliability": reliability(proba.max(1), (np.asarray(classes)[proba.argmax(1)] == y).astype(float)),
           "per_class": {str(c): {"precision": float(p[k]), "recall": float(r[k]), "f1": float(f[k]),
                                  "support": int(n[k])} for k, c in enumerate(classes)},
           "confusion_matrix": {"labels": [str(c) for c in classes],
                                "rows_are_true": M.confusion_matrix(y, pred, labels=classes).tolist()}}
    return out


def selective(y_true, proba: np.ndarray, classes: list, threshold: float) -> dict:
    """What happens when the model only answers above `threshold`."""
    answered = proba.max(1) >= threshold
    right = np.asarray(classes)[proba.argmax(1)] == np.asarray(y_true)
    return {"threshold": float(threshold), "answered_share": float(answered.mean()),
            "accuracy_when_answered": float(right[answered].mean()) if answered.any() else None,
            "accuracy_if_forced": float(right.mean())}


def choose_threshold(y_true, proba, classes, target: float) -> float:
    """Smallest confidence threshold whose answered cases reach `target` accuracy (validation data only)."""
    floor = 0.6 if len(classes) == 2 else 0.4      # two classes: confidence is never below 0.5
    for t in np.arange(floor, 0.96, 0.02):
        s = selective(y_true, proba, classes, float(t))
        if s["accuracy_when_answered"] is None:
            break
        if s["accuracy_when_answered"] >= target:
            return float(round(t, 2))
    return 0.9
