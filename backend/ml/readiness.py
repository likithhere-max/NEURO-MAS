"""
Check a dataset BEFORE training. It trains nothing and reports what would stop or weaken a pipeline.

    python -m ml.readiness uci-174 ml/data/cache/parkinsons.data
    python -m ml.readiness uci-189 ml/data/cache/parkinsons_updrs.data
    python -m ml.readiness physionet-gait path/to/gaitndd
    python -m ml.readiness risk my_labelled.csv --subject subject_id --label outcome
    python -m ml.readiness symptoms visits.csv --subject subject_id --label diagnosis

Passing means the file is usable by the code, not that it is representative, unbiased or clinically adequate.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml.training import datasets
from ml.training.labelled import MIN_SUBJECTS_PER_CLASS, TASKS
from ml.training.modalities import MODALITIES
from ml.validation.data import DatasetVerificationError, load_disease, verify_risk_frame

APP = tuple(m for m in MODALITIES if MODALITIES[m].app_measured)
PIPELINES = ("uci-189", *sorted(datasets.ADAPTERS), *APP, "symptoms", *TASKS)
_SUSPECT = re.compile(r"label|diagnos|outcome|target|class|status|result", re.I)


def _features_report(X: pd.DataFrame, y: pd.Series, groups: pd.Series, warnings: list[str]) -> None:
    """Signs of leakage: one column that gives the answer away, and identical rows under different people."""
    for col in X.columns:
        known = X[col].notna()
        if known.sum() > 20 and y[known].nunique() == 2 and X[col][known].nunique() > 1:
            auc = roc_auc_score(y[known], X[col][known])
            if max(auc, 1 - auc) >= 0.999:
                warnings.append(f"column '{col}' alone separates the classes perfectly: check it is not the answer")
    dup = X.assign(_g=groups.to_numpy()).drop_duplicates().drop(columns="_g")
    if len(X.columns) >= 4 and dup.duplicated().any():
        warnings.append(f"{int(dup.duplicated().sum())} identical feature rows appear under different subjects")
    missing = {c: round(float(X[c].isna().mean()), 2) for c in X.columns if X[c].isna().mean() > 0.3}
    if missing:
        warnings.append(f"columns missing more than 30% of values: {missing}")


def _per_class(groups: pd.Series, positive: pd.Series) -> tuple[int, int]:
    return int(groups[positive == 1].nunique()), int(groups[positive == 0].nunique())


def check(pipeline: str, path: Path, *, subject: str = "subject", label: str | None = None,
          strict: bool = True) -> dict:
    path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []
    out: dict = {"pipeline": pipeline, "path": str(path), "errors": errors, "warnings": warnings}
    try:
        out["sha256"] = datasets.fingerprint(path)
        if pipeline == "uci-189":
            info = verify_risk_frame(pd.read_csv(path), strict_counts=strict)
            out.update(rows=info["n_rows_raw"], subjects=info["n_subjects"])
            warnings.append("labels are derived from total_UPDRS at the same visit: concurrent, not a forecast")
        elif pipeline == "uci-174":
            df, info = load_disease(path, strict_counts=strict)
            out.update(rows=info["n_rows"], subjects=info["n_subjects"],
                       subjects_positive_negative=[info["subjects_pd"], info["subjects_healthy"]])
            _features_report(df.select_dtypes("number").drop(columns="status"), df["status"], df["subject"], warnings)
            if min(info["subjects_pd"], info["subjects_healthy"]) < MIN_SUBJECTS_PER_CLASS:
                warnings.append(f"fewer than {MIN_SUBJECTS_PER_CLASS} subjects in one class: fine for the research "
                                "validation study, but ml.training.datasets will refuse to train a model to serve")
        else:
            if pipeline in datasets.ADAPTERS:
                df = datasets.ADAPTERS[pipeline](path, strict)
                subject, label = "subject", "diagnosis"
            else:
                df = pd.read_csv(path, keep_default_na=True)
                label = label or ("outcome" if pipeline in TASKS else "diagnosis")
                need = [subject, label, *(MODALITIES[pipeline].features if pipeline in APP else ())]
                if missing := [c for c in need if c not in df.columns]:
                    raise DatasetVerificationError(f"missing columns {missing}")
            if df[subject].isna().any() or (df[subject].astype(str).str.strip() == "").any():
                raise DatasetVerificationError("every row needs a subject id (splitting is by subject)")
            out.update(rows=int(len(df)), subjects=int(df[subject].nunique()))
            X = df.drop(columns=[subject, label]).select_dtypes("number")
            if pipeline in TASKS:
                if df[label].isna().any() or set(df[label].unique()) != {0, 1}:
                    raise DatasetVerificationError(f"'{label}' must be 0 or 1, with both present, and never empty")
                pos, neg = _per_class(df[subject], df[label])
                out["subjects_positive_negative"] = [pos, neg]
                if min(pos, neg) < MIN_SUBJECTS_PER_CLASS:
                    errors.append(f"need at least {MIN_SUBJECTS_PER_CLASS} subjects in each class, have {pos} and {neg}")
                _features_report(X, df[label].astype(int), df[subject], warnings)
            else:
                text = df[label].fillna("").astype(str).str.strip()
                names = sorted({p.strip() for cell in text for p in re.split(r"[;,|]", cell) if p.strip()})
                counts = {n: int(df[subject][text.str.contains(re.escape(n))].nunique()) for n in names}
                out["subjects_per_label"] = counts
                usable = [n for n, c in counts.items()
                          if c >= MIN_SUBJECTS_PER_CLASS and out["subjects"] - c >= MIN_SUBJECTS_PER_CLASS]
                out["trainable_labels"] = usable
                if not usable:
                    errors.append(f"no label has {MIN_SUBJECTS_PER_CLASS} subjects with it and as many without")
                if usable:
                    y = text.str.contains(re.escape(usable[0])).astype(int)
                    _features_report(X, y, df[subject], warnings)
            suspects = [c for c in X.columns if _SUSPECT.search(str(c))]
            if suspects:
                warnings.append(f"column names that may carry the answer: {suspects}")
    except (DatasetVerificationError, OSError, ValueError, KeyError) as exc:
        errors.append(str(exc))
    out["ok"] = not errors
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pipeline", choices=PIPELINES)
    ap.add_argument("path", type=Path)
    ap.add_argument("--subject", default="subject")
    ap.add_argument("--label")
    a = ap.parse_args(argv)
    result = check(a.pipeline, a.path, subject=a.subject, label=a.label)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
