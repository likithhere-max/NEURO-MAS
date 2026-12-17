"""
Probability calibration, chosen and measured without touching test data.

Every method is fitted on calibration patients only and compared by patient-grouped cross-validation inside them, so
neither the training patients nor any test patient takes part.
"""
from __future__ import annotations

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.model_selection import GroupKFold

from ml.research import evaluate

METHODS = ("none", "sigmoid", "isotonic", "temperature")
FOLDS = 5


def _fit(base, method: str, X, y):
    if method == "none":
        return base
    return CalibratedClassifierCV(FrozenEstimator(base), method=method).fit(X, y)


def compare(base, X: np.ndarray, y: np.ndarray, groups: np.ndarray, methods=METHODS):
    """(calibrated model, {method: scores}, chosen method, out-of-fold probabilities of the chosen one)."""
    folds = list(GroupKFold(FOLDS).split(X, y, groups))
    classes = list(base.classes_)
    table, oof = {}, {}
    for method in methods:
        proba = np.zeros((len(y), len(classes)))
        for fit, held in folds:
            model = _fit(base, method, X[fit], y[fit])
            proba[np.ix_(held, [classes.index(c) for c in model.classes_])] = model.predict_proba(X[held])
        oof[method] = proba
        rep = evaluate.report(y, proba, classes)
        table[method] = {"brier_multiclass": rep["brier_multiclass"], "log_loss": evaluate.log_loss(y, proba, classes),
                         "expected_calibration_error": rep["expected_calibration_error"],
                         "classwise_calibration_error": evaluate.classwise_ece(y, proba, classes)}
    chosen = min(table, key=lambda m: table[m]["brier_multiclass"])
    return _fit(base, chosen, X, y), table, chosen, oof[chosen]
