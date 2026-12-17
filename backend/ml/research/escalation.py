"""
Escalation risk, rebuilt so that the test result is not used for any choice (docs/EXPERIMENT_PROTOCOL.md).

Question: from weeks up to `end`, will a simulated escalation step begin in the 4 weeks after `end`?
  feature set and algorithm  cross-validation on training patients only
  calibration                calibration patients
  alert thresholds           selection patients
  result                     the frozen cohort, scored once
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
from sklearn import metrics as M
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier, VotingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.research import calibration, evaluate, hardware
from ml.research.features import CONTEXT_CHANNELS, HISTORY_FEATURES, RISK_FEATURES, SERIES_FEATURES, risk_features

ENDS = [9, 11, 13, 15, 17, 19]
HORIZON = 4
SEED = 0


def _channel(name: str) -> list[str]:
    return [f"{name}_change", f"{name}_slope"]


FEATURE_SETS = {
    "severity_only": SERIES_FEATURES,
    **{f"severity_and_{c}": SERIES_FEATURES + _channel(c) for c in CONTEXT_CHANNELS},
    "severity_and_all_context": [f for f in RISK_FEATURES if f not in HISTORY_FEATURES],
    "weekly_history_and_summaries": RISK_FEATURES,
    "context_only": [f for c in CONTEXT_CHANNELS for f in _channel(c)],
}


def algorithms() -> dict:
    fill = lambda: SimpleImputer(strategy="median", keep_empty_features=True)
    return {
        "logistic_regression": make_pipeline(fill(), StandardScaler(), LogisticRegression(max_iter=3000)),
        "random_forest": make_pipeline(fill(), RandomForestClassifier(
            n_estimators=150, min_samples_leaf=10, max_depth=10, random_state=SEED, n_jobs=hardware.workers())),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            max_iter=120, learning_rate=0.05, max_leaf_nodes=7, min_samples_leaf=40, l2_regularization=1.0,
            random_state=SEED),
        "logistic_and_boosting_average": VotingClassifier([
            ("logistic", make_pipeline(fill(), StandardScaler(), LogisticRegression(max_iter=4000, C=0.3))),
            ("boosting", HistGradientBoostingClassifier(
                max_iter=200, learning_rate=0.03, max_leaf_nodes=7, min_samples_leaf=40, l2_regularization=1.0,
                random_state=SEED))], voting="soft"),
    }


def windows(frame: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame]:
    """Features (weeks <= end only), label, and facts about each window used to analyse errors, never as inputs."""
    rows, ys, about = [], [], []
    for pid, g in frame.groupby("patient_id", sort=False):
        start = int(g["escalation_week"].iloc[0])
        for end in ENDS:
            if 0 <= start <= end:
                continue                                       # already escalated: not a prediction
            past = g[g["week"] <= end]
            f = risk_features(past["week"], past["severity"],
                              {c: (past["week"], past[c]) for c in CONTEXT_CHANNELS})
            if f is None:
                continue
            rows.append(f)
            ys.append(int(end < start <= end + HORIZON))
            later = g[(g["week"] > end - HORIZON) & (g["week"] <= end)]
            about.append({"patient_id": pid, "end": end, "start": start, "course": g["course"].iloc[0],
                          "lead": start - end if end < start <= end + HORIZON else 0,
                          "recent_one_off_bad_week": bool(later["change_event"].any()),
                          "starts_soon_after_horizon": bool(end + HORIZON < start <= end + 2 * HORIZON),
                          "weeks_missing": int(end + 1 - len(past))})
    return pd.DataFrame(rows, columns=RISK_FEATURES), np.asarray(ys), pd.DataFrame(about)


def at_threshold(y, p, t: float) -> dict:
    flag = p >= t
    tn, fp, fn, tp = M.confusion_matrix(y, flag, labels=[0, 1]).ravel()
    return {"alert_threshold": round(float(t), 3), "recall": float(tp / max(tp + fn, 1)),
            "precision": float(tp / max(tp + fp, 1)), "specificity": float(tn / max(tn + fp, 1)),
            "f1": float(2 * tp / max(2 * tp + fp + fn, 1)),
            "confusion": {"true_negative": int(tn), "false_positive": int(fp), "false_negative": int(fn),
                          "true_positive": int(tp)}}


def choose_thresholds(y, p) -> dict:
    """On selection patients. F2 counts a missed escalation as worse than a false alert."""
    grid = np.round(np.arange(0.02, 0.9, 0.005), 3)
    f2 = [M.fbeta_score(y, p >= t, beta=2, zero_division=0) for t in grid]
    f1 = [M.f1_score(y, p >= t, zero_division=0) for t in grid]
    high = [t for t in grid if M.recall_score(y, p >= t, zero_division=0) >= 0.80]
    return {"max_f2": float(grid[int(np.argmax(f2))]), "max_f1": float(grid[int(np.argmax(f1))]),
            "recall_at_least_0.80": float(max(high)) if high else float(grid[0])}


def missed_analysis(y, p, about: pd.DataFrame, t: float) -> dict:
    flag = p >= t
    pos, false = y == 1, (y == 0) & flag
    episodes = about[pos].assign(flag=flag[pos]).groupby("patient_id")["flag"].any()
    share = lambda mask: float(flag[mask].mean()) if mask.any() else None
    return {
        "recall_by_weeks_of_warning": {str(k): {"recall": share(pos & (about["lead"] == k).to_numpy()),
                                                "windows": int((pos & (about["lead"] == k).to_numpy()).sum())}
                                       for k in range(1, HORIZON + 1)},
        "recall_by_course": {c: share(pos & (about["course"] == c).to_numpy()) for c in sorted(about["course"].unique())},
        "recall_with_many_missing_weeks": share(pos & (about["weeks_missing"] >= 2).to_numpy()),
        "recall_with_few_missing_weeks": share(pos & (about["weeks_missing"] < 2).to_numpy()),
        "episodes": int(len(episodes)), "episodes_flagged_at_least_once": float(episodes.mean()),
        "false_alerts": int(false.sum()),
        "false_alerts_followed_by_escalation_within_8_weeks":
            float(about["starts_soon_after_horizon"].to_numpy()[false].mean()) if false.any() else None,
        "false_alerts_after_a_one_off_bad_week":
            float(about["recent_one_off_bad_week"].to_numpy()[false].mean()) if false.any() else None,
    }


def train(data: dict, split) -> tuple[dict, dict]:
    X, y, about = windows(data["longitudinal"])
    part = split(about["patient_id"])
    groups = about["patient_id"].to_numpy()
    fit_rows, sel, cal = np.isin(part, (0, 3)), part == 1, part == 2
    folds = list(GroupKFold(5).split(X[fit_rows], y[fit_rows], groups[fit_rows]))
    Xtr, ytr = X[fit_rows], y[fit_rows]
    search = []
    for set_name, columns in FEATURE_SETS.items():
        for algo, model in algorithms().items():
            started = time.perf_counter()
            scores = []
            for a, b in folds:
                model.fit(Xtr[columns].to_numpy()[a], ytr[a])
                scores.append(M.average_precision_score(ytr[b], model.predict_proba(Xtr[columns].to_numpy()[b])[:, 1]))
            search.append({"features": set_name, "algorithm": algo, "cv_pr_auc": float(np.mean(scores)),
                           "cv_pr_auc_sd": float(np.std(scores)),
                           "seconds": round(time.perf_counter() - started, 1)})
    best = max(search, key=lambda r: r["cv_pr_auc"])
    columns = FEATURE_SETS[best["features"]]
    base = algorithms()[best["algorithm"]].fit(Xtr[columns].to_numpy(), ytr)
    model, compared, method, proba_cal = calibration.compare(base, X[cal][columns].to_numpy(), y[cal], groups[cal])
    p_sel = model.predict_proba(X[sel][columns].to_numpy())[:, 1]
    thresholds = choose_thresholds(y[sel], p_sel)
    primary = thresholds["max_f2"]
    classes = list(model.classes_)
    confidence_threshold = evaluate.choose_threshold(y[cal], proba_cal, classes, 0.9)

    def score(frame: pd.DataFrame) -> dict:
        Xs, ys, ab = windows(frame)
        proba = model.predict_proba(Xs[columns].to_numpy())
        p = proba[:, 1]
        g = ab["patient_id"].to_numpy()
        alert = {**at_threshold(ys, p, primary), "event_rate": float(ys.mean()),
                 "pr_auc": float(M.average_precision_score(ys, p)), "roc_auc": float(M.roc_auc_score(ys, p))}
        # for a rare event it is the alert score itself that must be calibrated, not the winning class
        alert["calibration_error"] = evaluate.ece(p, ys.astype(float))
        alert["reliability"] = evaluate.reliability(p, ys.astype(float))
        alert["interval_95"] = {
            "recall": evaluate.bootstrap(g, lambda i: M.recall_score(ys[i], p[i] >= primary, zero_division=0)),
            "precision": evaluate.bootstrap(g, lambda i: M.precision_score(ys[i], p[i] >= primary, zero_division=0)),
            "pr_auc": evaluate.bootstrap(g, lambda i: M.average_precision_score(ys[i], p[i]))}
        return {**evaluate.report(ys, proba, classes),
                "with_abstention": evaluate.selective(ys, proba, classes, confidence_threshold),
                "alerting": alert, "operating_points": {k: at_threshold(ys, p, t) for k, t in thresholds.items()},
                "missed_cases": missed_analysis(ys, p, ab, primary)}

    bundle = {"model": model, "classes": [int(c) for c in classes], "features": list(columns),
              "reference_range": {c: [float(Xtr[c].quantile(0.001)), float(Xtr[c].quantile(0.999))]
                                  for c in columns if Xtr[c].notna().any()},
              "threshold": confidence_threshold, "alert_threshold": primary,
              "train_medians": {c: float(v) for c, v in Xtr[columns].median().items()}}
    card = {"algorithm": best["algorithm"], "calibration": f"{method} on separate patients",
            "calibration_method": method, "calibration_comparison": compared,
            "selected_by": "mean PR-AUC, 5-fold patient-grouped cross-validation on training patients",
            "feature_set": best["features"], "feature_search": search,
            "hyperparameters": str(base.steps[-1][1] if hasattr(base, "steps") else base.get_params()),
            "split": {"train_patients": int(about[fit_rows]["patient_id"].nunique()),
                      "threshold_patients": int(about[sel]["patient_id"].nunique()),
                      "calibration_patients": int(about[cal]["patient_id"].nunique()),
                      "train_windows": int(fit_rows.sum()), "threshold_windows": int(sel.sum()),
                      "calibration_windows": int(cal.sum())},
            "alert_thresholds_chosen_on_selection_patients": thresholds,
            "test_set": "sealed cohort: another seed, scored once",
            "evaluation": {"test": score(data["longitudinal_sealed"]),
                           "earlier_frozen": score(data["longitudinal_frozen"]),
                           "shifted": score(data["longitudinal_shifted"])},
            "abstention_threshold": confidence_threshold,
            "extra_limitations": [
                "Most warnings are false: read precision before reading recall.",
                "An escalation 3-4 weeks ahead leaves almost no trace in the simulated data, so it is usually missed.",
                "Only simulated build-ups are learned. A sudden change without one cannot be predicted."]}
    return bundle, card
