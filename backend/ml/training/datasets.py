"""
Adapters for published, labelled neurological datasets. You obtain the file from the publisher page yourself.

    python -m ml.training.datasets <name> <path> --out runs/<name>

name            source                                          what <path> is
uci-174         UCI 174, Parkinsons (voice)                     parkinsons.data
uci-470         UCI 470, Parkinson's Disease Classification     pd_speech_features.csv
uci-darwin      UCI 732, DARWIN (handwriting, Alzheimer's)      data.csv
physionet-gait  PhysioNet gaitndd 1.0.0 (ALS, Huntington, PD)   folder holding the .ts files

A file is accepted only if its subject and class counts match the published ones; anything else is refused rather
than trained as "real". These models need voice, handwriting or gait measurements that this app does not record, so
they are research models: they do not change what the Diagnosis Agent says about typed symptoms.
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

import numpy as np
import pandas as pd

from ml.training import diagnosis
from ml.training.modalities import GAIT_SERIES, MODALITIES
from ml.validation.data import DISEASE_FEATURES, DatasetVerificationError, load_disease

GAIT_SUBJECTS = {"als": 13, "control": 16, "hunt": 20, "park": 15}
_GAIT_LABEL = {"als": "amyotrophic lateral sclerosis", "hunt": "Huntington disease", "park": "Parkinson disease",
               "control": ""}


def _require(ok: bool, strict: bool, message: str) -> None:
    if strict and not ok:
        raise DatasetVerificationError(message)


def _frame(subject, label, features: pd.DataFrame) -> pd.DataFrame:
    values = features.apply(pd.to_numeric, errors="coerce").reset_index(drop=True)
    if values.isna().any().any() or not np.isfinite(values.to_numpy(float)).all():
        raise DatasetVerificationError("missing or non-numeric feature values")
    head = pd.DataFrame({"subject": list(subject), "diagnosis": list(label)})
    return pd.concat([head, values], axis=1)


def uci_174(path: Path, strict: bool = True) -> pd.DataFrame:
    df, _ = load_disease(path, strict_counts=strict)
    return _frame(df["subject"], np.where(df["status"] == 1, "Parkinson disease", ""), df[DISEASE_FEATURES])


def uci_470(path: Path, strict: bool = True) -> pd.DataFrame:
    with open(path, encoding="utf-8") as fh:
        first = [c.strip() for c in fh.readline().split(",")]
    df = pd.read_csv(path, header=0 if "id" in first else 1)      # the file may open with a row of group names
    if not {"id", "class"} <= set(df.columns):
        raise DatasetVerificationError("uci-470: expected 'id' and 'class' columns")
    if not set(df["class"].unique()) <= {0, 1}:
        raise DatasetVerificationError("uci-470: class must be 0 or 1")
    per = df.groupby("id")["class"].agg(["nunique", "first"])
    _require((per["nunique"] == 1).all(), True, "uci-470: a subject has both classes")
    pd_n, healthy = int((per["first"] == 1).sum()), int((per["first"] == 0).sum())
    _require((len(df), pd_n, healthy) == (756, 188, 64), strict,
             f"uci-470: expected 756 rows, 188 patients, 64 controls; got {len(df)}, {pd_n}, {healthy}")
    return _frame(df["id"].astype(str), np.where(df["class"] == 1, "Parkinson disease", ""),
                  df.drop(columns=["id", "class"]))


def uci_darwin(path: Path, strict: bool = True) -> pd.DataFrame:
    df = pd.read_csv(path)
    if not {"ID", "class"} <= set(df.columns):
        raise DatasetVerificationError("darwin: expected 'ID' and 'class' columns")
    if set(df["class"].unique()) != {"P", "H"}:
        raise DatasetVerificationError("darwin: class must be P (patient) or H (healthy)")
    _require(len(df) == 174 and df["ID"].nunique() == 174 and df.shape[1] == 452, strict,
             f"darwin: expected 174 participants and 452 columns; got {len(df)} rows, {df.shape[1]} columns")
    return _frame(df["ID"].astype(str), np.where(df["class"] == "P", "Alzheimer disease", ""),
                  df.drop(columns=["ID", "class"]))


def gait_features(series: np.ndarray) -> dict:
    """Mean and coefficient of variation of the 12 gait series. Used for training AND inference, so they match."""
    series = np.asarray(series, float)
    if series.ndim != 2 or series.shape[1] != 13 or len(series) < 10 or not np.isfinite(series).all():
        raise DatasetVerificationError("gait: need at least 10 rows of 13 numbers (elapsed time, then 12 series)")
    values = series[:, 1:]                                    # column 0 is elapsed time
    mean, sd = values.mean(axis=0), values.std(axis=0, ddof=1)
    cv = np.divide(sd, np.abs(mean), out=np.zeros_like(sd), where=mean != 0)
    return {**{f"{n}_mean": float(v) for n, v in zip(GAIT_SERIES, mean)},
            **{f"{n}_cv": float(v) for n, v in zip(GAIT_SERIES, cv)}}


def app_measurements(path: Path, modality: str) -> pd.DataFrame:
    """Your own labelled recordings made with this app: subject, diagnosis ('' = none), and the app's metric names."""
    df = pd.read_csv(path, keep_default_na=False, na_values=[])
    need = ["subject", "diagnosis", *MODALITIES[modality].features]
    if missing := [c for c in need if c not in df.columns]:
        raise DatasetVerificationError(f"{modality}: missing columns {missing}")
    if (df["subject"].astype(str).str.strip() == "").any():
        raise DatasetVerificationError(f"{modality}: every row needs a subject")
    return _frame(df["subject"].astype(str), df["diagnosis"].astype(str), df[list(MODALITIES[modality].features)])


def physionet_gait(folder: Path, strict: bool = True) -> pd.DataFrame:
    """One row per subject: mean and coefficient of variation of each published gait series."""
    subjects, labels, rows = [], [], []
    for f in sorted(Path(folder).glob("*.ts")):
        m = re.fullmatch(r"(als|control|hunt|park)\d+\.ts", f.name)
        if not m:
            raise DatasetVerificationError(f"gait: unexpected file {f.name}")
        try:
            rows.append(gait_features(np.loadtxt(f, ndmin=2)))
        except ValueError as exc:
            raise DatasetVerificationError(f"gait: {f.name}: {exc}") from exc
        subjects.append(f.stem)
        labels.append(_GAIT_LABEL[m[1]])
    if not rows:
        raise DatasetVerificationError("gait: no .ts files found")
    got = {g: sum(s.startswith(g) for s in subjects) for g in GAIT_SUBJECTS}
    _require(got == GAIT_SUBJECTS, strict, f"gait: expected {GAIT_SUBJECTS}, got {got}")
    return _frame(subjects, labels, pd.DataFrame(rows))


ADAPTERS = {"uci-174": uci_174, "uci-470": uci_470, "uci-darwin": uci_darwin, "physionet-gait": physionet_gait}


def fingerprint(path: Path) -> str:
    files = sorted(Path(path).glob("*.ts")) if Path(path).is_dir() else [Path(path)]
    h = hashlib.sha256()
    for f in files:
        h.update(f.read_bytes())
    return h.hexdigest()


def run(name: str, path: Path, out: Path, *, strict: bool = True, data_kind: str | None = None, **train_args) -> dict:
    if name in ADAPTERS:
        df = ADAPTERS[name](path, strict)
        # A file that was not checked against the published counts is never labelled real data.
        kind = "real" if strict else "synthetic"
    else:
        if data_kind not in ("real", "synthetic"):
            raise DatasetVerificationError(f"{name}: say whether your data is real or synthetic (--data-kind)")
        df, kind = app_measurements(path, name), data_kind
    bundle, card = diagnosis.train(df, subject="subject", label="diagnosis", data_kind=kind, **train_args)
    bundle["modality"] = card["modality"] = name
    card["dataset"] = {"adapter": name, "sha256": fingerprint(path), "rows": len(df),
                       "subjects": int(df["subject"].nunique()), "published_counts_checked": strict and name in ADAPTERS}
    diagnosis.save(bundle, card, out)
    return card


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", choices=sorted(ADAPTERS) + sorted(m for m in MODALITIES if MODALITIES[m].app_measured))
    ap.add_argument("path", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--data-kind", choices=["real", "synthetic"], help="required for your own app-* data")
    a = ap.parse_args(argv)
    card = run(a.name, a.path, a.out, data_kind=a.data_kind)
    print(card["warning"])
    print(f"trained: {card['trained_labels']}  skipped: {card['skipped_labels']}")


if __name__ == "__main__":
    main()
