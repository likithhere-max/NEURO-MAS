"""
Run a synthetic research model on SYNTHETIC input (or text typed for the purpose). Reads and stores no patient data.
The simulator's own answer is returned next to the model's, so mistakes are visible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.services import symptom_features, synthetic_research
from ml.research.features import profile_matrix
from ml.synthetic import engine
from ml.synthetic.signals import GENERATORS, MODALITY_FEATURES

FIRST_EXAMPLE = 500_000        # far beyond any training patient, and from the shifted configuration
SERIES_TASKS = ("progression", "anomaly", "risk_escalation")


def run(task: str, example: int = 0, text: str | None = None) -> dict:
    i = FIRST_EXAMPLE + example
    if task == "symptom_pattern":
        if text:
            features = symptom_features.extract([{"free_text": text}])
            shown, truth = {"text": text}, None
        else:
            p = engine.patient(engine.SHIFTED, i)
            features = symptom_features.extract([{"free_text": p["text"]}])
            if not np.isnan(p["severity"]):
                features["values"]["severity"] = p["severity"]
            features["values"]["age"] = p["age"]
            shown = {"text": p["text"], "age": p["age"]}
            truth = {"pattern": p["label_pattern"], "also_mixed_with": p["label_secondary"] or None}
        return {"input": shown, "simulator_answer": truth, "result": synthetic_research.symptom_pattern(features)}

    if task in SERIES_TASKS:
        frame = engine.timeline(engine.SHIFTED, i)
        times = [f"2026-01-05T00:00:00Z"] * len(frame)
        times = list(pd.to_datetime(times, utc=True) + pd.to_timedelta(frame["week"] * 7, unit="D"))
        series = {("symptom_severity" if c == "severity" else c): (times, frame[c].tolist())
                  for c in ("severity", "sleep_hours", "adherence", "activity_minutes")}
        out = synthetic_research.series_estimates(series)["symptom_severity"]
        start = int(frame["escalation_week"].iloc[0])
        return {"input": {"weeks": frame["week"].tolist(), "severity": frame["severity"].tolist()},
                "simulator_answer": {"course": frame["course"].iloc[0],
                                     "escalation_starts_week": None if start < 0 else start},
                "result": out.get(task)}

    bundle, card, reason = synthetic_research.load(task)
    if bundle is None:
        return {"result": synthetic_research._result(task, card, status="unavailable", reason=reason)}
    if task == "medication_response":
        row = engine.medication_course(engine.SHIFTED, i)
        shown = {k: row[k] for k in bundle["features"]}
        truth = {"response": row["label_response"]}
        values = shown
    elif task == "clustering":
        p = engine.patient(engine.SHIFTED, i)
        X = pd.DataFrame([p]).reindex(columns=bundle["features"]).to_numpy(float)
        group = int(bundle["model"].predict(bundle["prep"].transform(X))[0]) + 1
        return {"input": {"text": p["text"], "age": p["age"]}, "simulator_answer": {"pattern": p["label_pattern"]},
                "result": synthetic_research._result(task, card, status="grouped", group=group,
                                                     group_profile=card["groups"][group - 1])}
    elif task.startswith("signal_"):
        modality = task.removeprefix("signal_")
        r = np.random.default_rng([engine.SHIFTED.seed, 6, list(GENERATORS).index(modality), example])
        altered = bool(r.random() < 0.5)
        measured = GENERATORS[modality](r, altered)
        if measured is None:
            return {"result": synthetic_research._result(task, card, status="abstained",
                                                         reason="the recording could not be measured")}
        values = shown = {f: measured.get(f) for f in MODALITY_FEATURES[modality]}
        truth = {"altered_by_simulator": altered}
    else:
        raise KeyError(task)
    if odd := synthetic_research.unfamiliar(bundle, values):
        return {"input": shown, "simulator_answer": truth,
                "result": synthetic_research._result(task, card, status="abstained",
                                                     reason=f"inputs unlike anything the model was trained on: {', '.join(odd[:3])}")}
    proba = synthetic_research._proba(bundle, [values])[0]
    classes = bundle["classes"]
    top = int(proba.argmax())
    probabilities = {str(c): round(float(p), 3) for c, p in zip(classes, proba)}
    result = (synthetic_research._result(task, card, status="predicted", answer=classes[top], probabilities=probabilities)
              if proba[top] >= bundle["threshold"] else
              synthetic_research._result(task, card, status="abstained", reason="not confident enough",
                                         probabilities=probabilities))
    return {"input": shown, "simulator_answer": truth, "result": result}
