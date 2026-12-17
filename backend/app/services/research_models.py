"""
Modality-specific research models. RESEARCH_MODELS_DIR holds one folder per modality name (see
ml/training/modalities.py), each written by ml/training/datasets.py. A model is only ever given inputs of its own
modality; anything missing or incompatible is an abstention with the reason.
"""
from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from app.services import diagnosis_model
from ml.training import datasets, diagnosis
from ml.training.modalities import MODALITIES, Modality
from ml.validation.data import DatasetVerificationError

MAX_AGE_DAYS = 90


def _load(root: str, modality: str) -> tuple[dict | None, str | None]:
    if not root or not (Path(root) / modality / "model.joblib").exists():
        return None, "no_model_installed"
    bundle, reason = diagnosis_model.load(str(Path(root) / modality))
    if bundle is None:
        return None, reason
    if bundle.get("modality") != modality:
        return None, "model_belongs_to_another_modality"
    if str(bundle.get("sklearn_version", "")).split(".")[:2] != sklearn.__version__.split(".")[:2]:
        return None, "model_was_trained_with_another_scikit_learn_version"
    spec = MODALITIES[modality]
    if spec.features and set(bundle["numeric"]) - set(spec.features):
        return None, "model_inputs_do_not_match_this_modality"
    return bundle, None


def status(root: str) -> list[dict]:
    out = []
    for m in MODALITIES.values():
        if m.name == "symptoms":
            continue                      # served inside the Diagnosis Agent (DIAGNOSIS_MODEL_PATH)
        bundle, reason = _load(root, m.name)
        out.append({"modality": m.name, "kind": m.kind, "input_source": m.source, "task": m.task,
                    "uses_app_measurements": m.app_measured, "available": bundle is not None, "reason": reason,
                    "required_inputs": list(bundle["numeric"]) if bundle else list(m.features or ())})
    return out


def latest_app_inputs(readings: list[dict], needed: list[str], now: datetime | None = None) -> dict | None:
    """The newest single recording (same timestamp) that holds every needed measurement."""
    now = now or datetime.now(timezone.utc)
    by_time: dict[str, dict] = {}
    for r in readings:
        if r.get("recorded_at"):
            by_time.setdefault(str(r["recorded_at"]), {})[r["metric"]] = r["value"]
    for stamp in sorted(by_time, reverse=True):
        when = pd.to_datetime(stamp, utc=True).to_pydatetime()
        if now - timedelta(days=MAX_AGE_DAYS) <= when <= now and set(needed) <= set(by_time[stamp]):
            return {"values": {k: float(by_time[stamp][k]) for k in needed}, "recorded_at": stamp}
    return None


def inputs_from_gait_series(text: str) -> dict:
    try:
        return datasets.gait_features(np.loadtxt(io.StringIO(text), ndmin=2))
    except (ValueError, DatasetVerificationError) as exc:
        raise ValueError(f"not a gaitndd .ts series: {exc}") from exc


def predict(root: str, modality: str, values: dict) -> dict:
    spec: Modality = MODALITIES[modality]
    bundle, reason = _load(root, modality)
    base = {"modality": modality, "kind": spec.kind, "task": spec.task,
            "note": "research model, not clinically validated; not a diagnosis"}
    if bundle is None:
        return {**base, "status": "unavailable", "reason": reason}
    missing = [f for f in bundle["numeric"] if values.get(f) is None]
    if missing:
        return {**base, "status": "abstained", "reason": f"missing inputs: {missing[:10]}"}
    used = {f: float(values[f]) for f in bundle["numeric"]}
    card = json.loads((Path(root) / modality / "model_card.json").read_text(encoding="utf-8"))
    result = diagnosis.predict(bundle, values=used)
    result.pop("recognised", None)
    return {**base, **result, "inputs": used,
            "model": {"sha256": card.get("model_sha256"), "dataset": card.get("dataset")}}
