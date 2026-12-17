"""
Stress test on the independent SYNTHETIC generator, through the same code path the app uses.

    python -m ml.research.independent_eval        # writes ml/research_artifacts/independent_evaluation.json

Nothing is trained, chosen or thresholded here. It is still synthetic evaluation, by the same author as the training
simulator: it can show where the models break, never that they work on people.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn import metrics as M

from app.services import symptom_features, synthetic_research
from ml.research import escalation, independent
from ml.research.features import series_features
from ml.research.train import LABEL


def answer(text: str, age=None, severity=None) -> dict:
    observation = {"free_text": text, "severity": None if severity is None else str(int(severity))}
    features = symptom_features.extract([observation])
    if age is not None:
        features["values"]["age"] = float(age)
    result = synthetic_research.symptom_pattern(features)
    result["_said"] = features["recognised_symptoms"]
    return result


def labelled(frame) -> dict:
    results = [answer(r.text, r.age, r.severity) for r in frame.itertuples()]
    answered = [x["status"] == "predicted" for x in results]
    right = [x["ranked"][0]["pattern"] in (r.label_pattern, r.label_secondary) if x["status"] == "predicted" else False
             for x, r in zip(results, frame.itertuples())]
    said = sum(len(r.said) for r in frame.itertuples())
    hit = sum(len(set(r.said) & set(x["_said"])) for x, r in zip(results, frame.itertuples()))
    found = sum(len(x["_said"]) for x in results)
    return {"cases": len(results), "answered_share": float(np.mean(answered)),
            "accuracy_when_answered": float(np.sum(right) / max(np.sum(answered), 1)),
            "symptom_recall_of_text_extraction": float(hit / max(said, 1)),
            "symptom_precision_of_text_extraction": float(hit / max(found, 1))}


def should_abstain(texts) -> dict:
    results = [answer(t, age=60) for t in texts]
    wrong = [{"text": t, "answered": r["ranked"][0]["pattern"], "score": r["ranked"][0]["probability"]}
             for t, r in zip(texts, results) if r["status"] == "predicted"]
    return {"cases": len(results), "abstained_share": float(1 - len(wrong) / max(len(results), 1)),
            "answered_anyway": wrong[:12]}


def escalation_on(frame) -> dict:
    bundle, _, reason = synthetic_research.load("risk_escalation")
    if bundle is None:
        return {"unavailable": reason}
    X, y, about = escalation.windows(frame)
    p = bundle["model"].predict_proba(X[bundle["features"]].to_numpy())[:, 1]
    flag = p >= bundle["alert_threshold"]
    warned = frame.groupby("patient_id")["warned"].first().reindex(about["patient_id"]).to_numpy()
    out = {**escalation.at_threshold(y, p, bundle["alert_threshold"]), "event_rate": float(y.mean()),
           "pr_auc": float(M.average_precision_score(y, p))}
    for name, value in (("with_a_build_up", 1), ("sudden_without_build_up", 0)):
        mask = (y == 1) & (warned == value)
        out[f"recall_{name}"] = float(flag[mask].mean()) if mask.any() else None
    return out


def anomaly_on(frame) -> dict:
    bundle, _, reason = synthetic_research.load("anomaly")
    if bundle is None:
        return {"unavailable": reason}
    rows, y = [], []
    for _, g in frame.groupby("patient_id", sort=False):
        start = int(g["escalation_week"].iloc[0])
        for end in range(7, 24):
            past = g[g["week"] <= end]
            f = series_features(past["week"], past["severity"])
            if f is None or past["week"].iloc[-1] != end or 0 <= start < end < start + 4:
                continue
            rows.append([f[c] for c in bundle["features"]])
            y.append(int(past["change_event"].iloc[-1]))
    y = np.asarray(y)
    flag = bundle["model"].predict_proba(np.asarray(rows))[:, 1] >= bundle["alert_threshold"]
    return {"precision": float(M.precision_score(y, flag, zero_division=0)),
            "recall": float(M.recall_score(y, flag, zero_division=0)),
            "false_alerts_per_100_normal_weeks": float(100 * flag[y == 0].mean())}


def run() -> dict:
    symptom = {
        "new_wording": labelled(independent.pattern_cases()),
        "new_wording_with_typos": labelled(independent.pattern_cases(n=800, typos=0.04)),
        "only_two_symptoms_mentioned": labelled(independent.pattern_cases(n=800, keep_at_most=2)),
        "two_patterns_mixed": labelled(independent.pattern_cases(n=800, mix=True)),
        "unrelated_symptoms_combined": should_abstain(independent.unseen_combinations()),
        "out_of_scope": {k: should_abstain(v) for k, v in independent.OUT_OF_SCOPE.items()},
    }
    series = {name: {"escalation": escalation_on(f), "anomaly": anomaly_on(f)}
              for name, f in (("usual_gaps", independent.timelines(800)),
                              ("many_missing_weeks", independent.timelines(800, gap=0.35)))}
    return {"label": LABEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seed": independent.SEED,
            "limitation": "Synthetic, and written by the author of the training simulator: a stress test, not "
                          "independent or clinical validation. The symptom reader's phrase lists cover some of "
                          "this wording; see symptom_reader_evaluation_v2.json for wording it never saw.",
            "symptom_pattern": symptom, "series": series}


if __name__ == "__main__":
    report = run()
    path = synthetic_research.root() / "independent_evaluation.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=1))
