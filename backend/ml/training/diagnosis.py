"""
Train a symptom/finding based diagnostic model from YOUR labelled data.

    python -m ml.training.diagnosis data.csv --subject patient_id --label diagnosis --symptoms symptoms \
        --data-kind real --out runs/diagnosis

CSV: one row per visit. `symptoms` is free text with phrases separated by ";". The label column may hold several
diagnoses separated by ";". Any other numeric column (age, test scores ...) is used as a feature too.
One calibrated yes/no model is fitted per diagnosis (nested, subject-wise cross-validation; see labelled.py).
A diagnosis with too few subjects is left out and listed, never guessed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import joblib
import pandas as pd
import sklearn

from app.services.clinical_rules import _is_negated, normalize
from ml.training import labelled

MIN_MENTIONS = 5            # rarer phrases are not learnable
MIN_RECOGNISED = 2          # fewer recognised symptoms than this -> abstain
MAX_UNKNOWN_SHARE = 0.7     # mostly unfamiliar wording -> out of distribution
_FILLER = set("a an and are am at be been but for from had has have i in is it its me my of on or so the to was were "
              "when with very since days weeks months years some also get getting feel feeling".split())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{2,}", text)) - _FILLER


def phrases_in(text: str, vocabulary: list[str]) -> list[str]:
    """Vocabulary phrases present in free text: every word of the phrase occurs in one clause and is not negated."""
    found = []
    for clause in re.split(r"[.;,\n!?]|\bbut\b", normalize(text)):
        words = _words(clause)
        for phrase in vocabulary:
            need = _words(phrase)
            if need and need <= words and phrase not in found:
                first = min(clause.find(w) for w in need)
                if not _is_negated(clause, first):
                    found.append(phrase)
    return found


def _split(cell) -> list[str]:
    return [p.strip() for p in str(cell).split(";") if p.strip()] if pd.notna(cell) else []


def train(df: pd.DataFrame, *, subject: str, label: str, data_kind: str, symptoms: str | None = None,
          n_boot: int = 200, ensemble: int = 20, seed: int = 0) -> tuple[dict, dict]:
    features = df.drop(columns=[subject, label] + ([symptoms] if symptoms else [])).select_dtypes("number")
    vocabulary: list[str] = []
    if symptoms:
        rows = [[normalize(p) for p in _split(c)] for c in df[symptoms]]
        counts = pd.Series([p for r in rows for p in set(r)]).value_counts()
        vocabulary = sorted(counts[counts >= MIN_MENTIONS].index)
        marks = pd.DataFrame([[int(p in r) for p in vocabulary] for r in rows],
                             columns=[f"symptom:{p}" for p in vocabulary], index=df.index)
        features = pd.concat([features, marks], axis=1)
    labels = [_split(c) for c in df[label]]
    names = sorted({x for r in labels for x in r})

    models, cards, skipped = {}, {}, {}
    for name in names:
        one = features.copy()
        one["__subject"] = df[subject]
        one["__label"] = [int(name in r) for r in labels]
        try:
            models[name], cards[name] = labelled.train(one, subject="__subject", label="__label", data_kind=data_kind,
                                                       n_boot=n_boot, ensemble=ensemble, seed=seed, balanced=True,
                                                       allow_identical_rows=bool(symptoms))
        except ValueError as exc:
            skipped[name] = str(exc)
    if not models:
        raise ValueError(f"no diagnosis has enough subjects to train on: {skipped}")
    bundle = {"labels": models, "vocabulary": vocabulary,
              "numeric": [c for c in features.columns if not str(c).startswith("symptom:")], "data_kind": data_kind,
              "modality": "symptoms", "sklearn_version": sklearn.__version__}
    card = {"data_kind": data_kind, "trained_labels": list(models), "skipped_labels": skipped,
            "vocabulary_size": len(vocabulary), "per_label": cards,
            "warning": next(iter(cards.values()))["warning"],
            "identical_rows_across_subjects_allowed": bool(symptoms),
            "limits": "Only the listed labels can be suggested. A patient may have a condition the model has never seen."}
    return bundle, card


def _contributions(model: dict, row: dict, present: list[str], full: float) -> list[dict]:
    """How much the probability drops when one reported symptom is removed (model-agnostic, not causal)."""
    out = []
    for p in present:
        key = f"symptom:{p}"
        if key in model["features"]:
            without = labelled.predict(model, {**row, key: 0})
            if without["status"] == "predicted":
                out.append({"feature": p, "effect": round(full - without["probability"], 3)})
    return sorted(out, key=lambda c: -abs(c["effect"]))[:3]


def predict(bundle: dict, text: str = "", values: dict | None = None) -> dict:
    """Ranked diagnoses with calibrated probabilities, or an abstention with the reason."""
    values = values or {}
    present = phrases_in(text, bundle["vocabulary"])
    if bundle["vocabulary"]:
        if len(present) < MIN_RECOGNISED:
            return {"status": "abstained", "reason": "too few recognised symptoms", "recognised": present}
        said = _words(normalize(text))
        known = set().union(*(_words(p) for p in bundle["vocabulary"]))
        if said and len(said - known) / len(said) > MAX_UNKNOWN_SHARE:
            return {"status": "abstained", "reason": "description is unlike the training data", "recognised": present}
    row = {**{c: values.get(c) for c in bundle["numeric"]},
           **{f"symptom:{p}": int(p in present) for p in bundle["vocabulary"]}}
    ranked, reasons = [], {}
    for name, model in bundle["labels"].items():
        got = labelled.predict(model, row)
        if got["status"] != "predicted":
            reasons[name] = got["reason"]
            continue
        ranked.append({"label": name, "probability": round(got["probability"], 3), "range_5_95": got["range_5_95"],
                       "because_of": _contributions(model, row, present, got["probability"])})
    ranked.sort(key=lambda r: -r["probability"])
    if not ranked:
        return {"status": "abstained", "reason": next(iter(reasons.values()), "no model could score"), "recognised": present}
    status = "predicted" if ranked[0]["probability"] >= 0.5 else "inconclusive"
    return {"status": status, "recognised": present, "ranked": ranked, "not_scored": reasons,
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
    ap.add_argument("--symptoms")
    ap.add_argument("--data-kind", required=True, choices=["real", "synthetic"])
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    bundle, card = train(pd.read_csv(a.csv), subject=a.subject, label=a.label, symptoms=a.symptoms, data_kind=a.data_kind)
    card["dataset"] = {"file": Path(a.csv).name, "sha256": hashlib.sha256(Path(a.csv).read_bytes()).hexdigest()}
    save(bundle, card, a.out)
    print(card["warning"])
    print(f"trained: {card['trained_labels']}  skipped: {list(card['skipped_labels'])}")


if __name__ == "__main__":
    main()
