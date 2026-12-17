"""
Train and evaluate a binary model from YOUR labelled data (risk, deterioration or medication-response outcomes).

    python -m ml.training.labelled data.csv --subject subject_id --label outcome --data-kind real --out runs/risk

Subjects never appear in both training and test rows (nested, subject-wise cross-validation). Probabilities are
Platt-calibrated on out-of-fold predictions; uncertainty is the spread of models fitted on resampled subjects.
Nothing trained here is wired into the patient-facing app: that needs independent clinical validation first.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml import drift
from ml.evalkit.clinical_metrics import comprehensive
from ml.evalkit.nested import inner_select, nested_group_cv

MIN_SUBJECTS_PER_CLASS = 10
FORMAT_VERSION = 2
TASKS = ("risk", "deterioration", "medication_response")


def candidates(seed: int = 0, balanced: bool = False) -> dict:
    weight = "balanced" if balanced else None     # class imbalance; probabilities are recalibrated afterwards
    return {
        "logistic_regression": lambda: make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                                     LogisticRegression(max_iter=2000, class_weight=weight)),
        "random_forest": lambda: make_pipeline(SimpleImputer(strategy="median"),
                                               RandomForestClassifier(100, min_samples_leaf=3, random_state=seed,
                                                                      class_weight=weight)),
        "gradient_boosting": lambda: make_pipeline(SimpleImputer(strategy="median"),
                                                   GradientBoostingClassifier(n_estimators=60, max_depth=2, random_state=seed)),
    }


def features_from_readings(readings: pd.DataFrame, outcomes: pd.DataFrame) -> pd.DataFrame:
    """Per-subject trend features for deterioration / response models.

    readings: subject, metric, value, recorded_at.  outcomes: subject, index_date, label.
    Only readings strictly BEFORE the subject's index_date are used, so the outcome cannot leak into the features."""
    rows = []
    for o in outcomes.itertuples():
        mine = readings[(readings.subject == o.subject)
                        & (pd.to_datetime(readings.recorded_at, utc=True) < pd.to_datetime(o.index_date, utc=True))]
        row: dict = {"subject": o.subject, "label": o.label, "index_date": str(o.index_date)}
        for metric, g in mine.groupby("metric"):
            t = pd.to_datetime(g.recorded_at, utc=True)
            days = (t - t.min()).dt.total_seconds().to_numpy() / 86400
            v = g.value.to_numpy(float)
            row[f"{metric}__last"] = v[np.argmax(days)]
            row[f"{metric}__mean"] = v.mean()
            row[f"{metric}__slope_per_day"] = np.polyfit(days, v, 1)[0] if len(np.unique(days)) > 1 else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def temporal_holdout(df: pd.DataFrame, X: pd.DataFrame, y: pd.Series, groups: pd.Series, time: str,
                     cands: dict, seed: int = 0) -> dict:
    """Fit on the earlier 70% of subjects, score the later ones: does it still work going forward in time?"""
    when = pd.to_datetime(df[time], utc=True).reset_index(drop=True)
    first = when.groupby(groups.reset_index(drop=True)).transform("min")
    early = first <= first.drop_duplicates().quantile(0.7)
    later = ~early
    X, y, groups = (v.reset_index(drop=True) for v in (X, y, groups))
    if min(y[early].nunique(), y[later].nunique()) < 2 or groups[later].groupby(y[later]).nunique().min() < 5:
        return {"status": "abstained", "reason": "too few later subjects of each class to judge"}
    name, _, oofs, _ = inner_select(cands, X[early].reset_index(drop=True), y[early].reset_index(drop=True),
                                    groups[early].reset_index(drop=True), seed=seed)
    if oofs.get(name) is None:
        return {"status": "abstained", "reason": "no candidate could be fitted on the earlier subjects"}
    calibrator = LogisticRegression().fit(_logit(oofs[name]), y[early])
    model = cands[name]().fit(X[early], y[early])
    p = calibrator.predict_proba(_logit(model.predict_proba(X[later])[:, 1]))[:, 1]
    return {"status": "assessed", "candidate": name, "subjects_earlier": int(groups[early].nunique()),
            "subjects_later": int(groups[later].nunique()), "auroc": float(roc_auc_score(y[later], p)),
            "brier": float(brier_score_loss(y[later], p)),
            "brier_of_guessing_the_earlier_rate": float(brier_score_loss(y[later], np.full(len(p), y[early].mean())))}


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def train(df: pd.DataFrame, *, subject: str, label: str, data_kind: str, n_boot: int = 500,
          ensemble: int = 30, seed: int = 0, balanced: bool = False,
          allow_identical_rows: bool = False, time: str | None = None, task: str | None = None) -> tuple[dict, dict]:
    """Returns (model bundle, model card). Raises ValueError when the data cannot support an honest estimate."""
    if task not in (None, *TASKS):
        raise ValueError(f"task must be one of {TASKS}")
    if data_kind not in ("real", "synthetic"):
        raise ValueError("data_kind must be 'real' or 'synthetic'")
    if df[label].isna().any() or df[subject].isna().any() or set(df[label].unique()) != {0, 1}:
        raise ValueError("label must be 0/1 with both present, and subject must never be empty")
    per_class = df.groupby(label)[subject].nunique()
    if per_class.min() < MIN_SUBJECTS_PER_CLASS:
        raise ValueError(f"need >= {MIN_SUBJECTS_PER_CLASS} subjects in each class (have {per_class.to_dict()})")
    X = df.drop(columns=[subject, label] + ([time] if time else [])).select_dtypes("number")
    X = X.loc[:, X.notna().any()]
    if X.shape[1] == 0:
        raise ValueError("no numeric feature columns")
    y, groups, cands = df[label].astype(int), df[subject], candidates(seed, balanced)

    outer = "logo" if groups.nunique() <= 30 else 10
    # Different patients can share the same yes/no symptom pattern, so that check is optional; splits stay subject-wise.
    nested = nested_group_cv(X, y, groups, cands, outer=outer, seed=seed, check_duplicates=not allow_identical_rows)
    report = comprehensive(y, nested.oof, groups, threshold=0.5, n_boot=n_boot, seed=seed)

    name, inner_scores, oofs, _ = inner_select(cands, X.reset_index(drop=True), y.reset_index(drop=True),
                                               groups.reset_index(drop=True), seed=seed)
    if oofs.get(name) is None:
        raise ValueError("no candidate could be cross-validated on the full data")
    calibrator = LogisticRegression().fit(_logit(oofs[name]), y)
    model = cands[name]().fit(X, y)

    rng = np.random.default_rng(seed)
    by_subject = [np.flatnonzero(groups.to_numpy() == s) for s in groups.unique()]
    members = []
    while len(members) < ensemble:
        idx = np.concatenate([by_subject[i] for i in rng.integers(0, len(by_subject), len(by_subject))])
        if y.iloc[idx].nunique() == 2:
            members.append(cands[name]().fit(X.iloc[idx], y.iloc[idx]))

    bundle = {"model": model, "calibrator": calibrator, "ensemble": members, "features": list(X.columns),
              "ranges": {c: (float(X[c].min()), float(X[c].max())) for c in X.columns}, "data_kind": data_kind,
              "medians": {c: float(X[c].median()) for c in X.columns}, "task": task,
              "format_version": FORMAT_VERSION, "sklearn_version": sklearn.__version__,
              "reference": {c: drift.reference(X[c]) for c in X.columns}}
    card = {
        "created": datetime.now(timezone.utc).isoformat(), "data_kind": data_kind, "task": task,
        "format_version": FORMAT_VERSION, "sklearn_version": sklearn.__version__, "calibration": "platt (sigmoid)",
        "warning": ("SYNTHETIC DATA: these numbers test the software only and say nothing about real patients."
                    if data_kind == "synthetic" else
                    "Internal cross-validation only: not externally, prospectively or clinically validated."),
        "rows": int(len(df)), "subjects": int(groups.nunique()), "subjects_per_class": {str(k): int(v) for k, v in per_class.items()},
        "features": list(X.columns), "final_candidate": name, "final_candidate_inner_scores": inner_scores,
        "evaluation": {"protocol": f"nested subject-wise cross-validation (outer={outer}); the estimate is for the "
                                   "select-and-fit procedure", "chosen_per_fold": nested.chosen_counts(), **report},
        "missing_share": {c: round(float(X[c].isna().mean()), 3) for c in X.columns if X[c].isna().any()},
        "temporal_holdout": temporal_holdout(df, X, y, groups, time, cands, seed) if time else
                            {"status": "not_run", "reason": "no time column given"},
        "no_skill_brier": float(brier_score_loss(y, np.full(len(y), y.mean()))),
        "random_seed": seed,
        "intended_use": "research only",
    }
    return bundle, card


def predict(bundle: dict, row: dict) -> dict:
    """Calibrated probability with an uncertainty range, or an abstention."""
    problems = [f for f in bundle["features"] if row.get(f) is None or not np.isfinite(row[f])]
    if problems:
        return {"status": "abstained", "reason": f"missing features: {problems}"}
    outside = [f for f, (lo, hi) in bundle["ranges"].items()
               if not lo - 0.1 * (hi - lo) <= row[f] <= hi + 0.1 * (hi - lo)]
    if outside:
        return {"status": "abstained", "reason": f"outside the training range: {outside}"}
    X = pd.DataFrame([[row[f] for f in bundle["features"]]], columns=bundle["features"])

    def calibrated(m):
        return float(bundle["calibrator"].predict_proba(_logit(m.predict_proba(X)[:, 1]))[0, 1])
    spread = [calibrated(m) for m in bundle["ensemble"]]
    return {"status": "predicted", "probability": calibrated(bundle["model"]),
            "range_5_95": [float(np.percentile(spread, 5)), float(np.percentile(spread, 95))],
            "data_kind": bundle["data_kind"]}


def save(bundle: dict, card: dict, out: str | Path) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, out / "model.joblib")
    card = {**card, "model_sha256": hashlib.sha256((out / "model.joblib").read_bytes()).hexdigest()}
    (out / "model_card.json").write_text(json.dumps(card, indent=2, default=str))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--subject", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--data-kind", required=True, choices=["real", "synthetic"])
    ap.add_argument("--time", help="date column, used to test on later subjects")
    ap.add_argument("--task", choices=TASKS, help="what the label means; required to serve the model in the app")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    bundle, card = train(pd.read_csv(a.csv), subject=a.subject, label=a.label, data_kind=a.data_kind, time=a.time,
                         task=a.task)
    card["dataset"] = {"file": Path(a.csv).name, "sha256": hashlib.sha256(Path(a.csv).read_bytes()).hexdigest()}
    out = Path(a.out)
    save(bundle, card, out)
    m = card["evaluation"]["metrics"]
    print(card["warning"])
    print(f"model={card['final_candidate']} " + " ".join(f"{k}={v['point']}" for k, v in m.items() if v["point"] is not None))


if __name__ == "__main__":
    main()
