"""
Optional trained risk and deterioration models (ml/training/labelled.py).

Off unless RISK_MODEL_PATH / DETERIORATION_MODEL_PATH point to a run folder. A model is used only if the file
matches its card, it was trained on data declared real, for the same task, with a compatible scikit-learn, and
every input it needs is present, recent and inside the training range. Otherwise the answer says why not.
Each estimate carries the model version and the exact inputs, so it can be audited.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import sklearn

from app.services import diagnosis_model
from ml.training import labelled

MAX_AGE_DAYS = 90       # an estimate from older measurements would describe the past, not the patient today
KINDS = ("risk", "deterioration")


def _series_frame(series: dict) -> pd.DataFrame:
    return pd.DataFrame([{"subject": "p", "metric": m, "value": v, "recorded_at": t}
                         for m, (times, values) in series.items() for t, v in zip(times, values)
                         if t is not None and v is not None],
                        columns=["subject", "metric", "value", "recorded_at"])


def _card(folder: str) -> dict:
    try:
        return json.loads((Path(folder) / "model_card.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def why_incompatible(bundle: dict, kind: str) -> str | None:
    if bundle.get("format_version") != labelled.FORMAT_VERSION:
        return "model_format_version_not_supported_retrain_it"
    if bundle.get("task") != kind:
        return f"model_was_not_trained_for_{kind}"
    if str(bundle.get("sklearn_version", "")).split(".")[:2] != sklearn.__version__.split(".")[:2]:
        return "model_was_trained_with_another_scikit_learn_version"
    return None


def _drivers(bundle: dict, row: dict, probability: float) -> list[dict]:
    """How far the estimate moves when one input is replaced by the training median. Association, not cause."""
    out = []
    for f in bundle["features"]:
        other = labelled.predict(bundle, {**row, f: bundle["medians"][f]})
        if other["status"] == "predicted":
            out.append({"input": f, "value": round(float(row[f]), 4), "typical": round(bundle["medians"][f], 4),
                        "effect": round(probability - other["probability"], 3)})
    return sorted(out, key=lambda d: -abs(d["effect"]))[:3]


def estimate(series: dict[str, tuple[list, list]], folder: str, kind: str, now: datetime | None = None) -> dict:
    if not folder:
        return {"status": "unavailable", "reason": "not_configured"}
    bundle, reason = diagnosis_model.load(folder)
    if bundle is None:
        return {"status": "unavailable", "reason": reason}
    if reason := why_incompatible(bundle, kind):
        return {"status": "unavailable", "reason": reason}
    card = _card(folder)
    model = {"sha256": card.get("model_sha256"), "created": card.get("created"),
             "algorithm": card.get("final_candidate"), "calibration": card.get("calibration")}

    def abstain(why: str, **extra) -> dict:
        return {"status": "abstained", "reason": why, "model": model, **extra}

    now = now or datetime.now(timezone.utc)
    readings = _series_frame(series)
    if readings.empty:
        return abstain("no measurements")
    when = pd.to_datetime(readings.recorded_at, utc=True)
    used = readings[when < now]
    if used.empty or when[when < now].max() < now - timedelta(days=MAX_AGE_DAYS):
        return abstain(f"no measurement in the last {MAX_AGE_DAYS} days")
    row = labelled.features_from_readings(used, pd.DataFrame([{"subject": "p", "index_date": now, "label": 0}]))
    values = row.iloc[0].to_dict()
    inputs = {f: (round(float(values[f]), 6) if f in values and pd.notna(values[f]) else None)
              for f in bundle["features"]}
    got = labelled.predict(bundle, values)
    if got["status"] != "predicted":
        return abstain(got["reason"], inputs=inputs)
    return {**got, "model": model, "inputs": inputs, "readings_used": int(len(used)),
            "drivers": _drivers(bundle, values, got["probability"])}


def estimates(series: dict, settings) -> list[dict]:
    """For the Monitoring view: one entry per configured model."""
    paths = {"risk": settings.risk_model_path, "deterioration": settings.deterioration_model_path}
    return [{"kind": k, **estimate(series, paths[k], k)} for k in KINDS if paths[k]]
