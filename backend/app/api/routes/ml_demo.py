"""
Roadmap item 6, Track 2: standalone demonstration endpoints for the
Parkinson's models trained in ml/training/train_parkinsons_classifier.py
(disease classifier) and ml/training/train_risk_classifier.py (risk/
worsening-trend classifier).

Deliberately decoupled from the live patient pipeline (per
claude/neuro-mas-architecture-v2.md's two-track ML design):
  - never reads or writes any patient/Supabase table
  - never called from app/orchestrator or any agent
  - requires login (so it's not a wide-open public endpoint) but the
    prediction is NOT tied to the caller's patient record in any way
  - always returns an explicit disclaimer in the response
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from pathlib import Path

import joblib
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException

from app.schemas.ml_demo import (
    ParkinsonsPredictionOut,
    ParkinsonsRiskFeaturesIn,
    ParkinsonsRiskPredictionOut,
    ParkinsonsVoiceFeaturesIn,
)
from app.ml.ood import InputDomain
from app.services.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/demo", tags=["ml-demo"])

# app/api/routes/ml_demo.py -> parents[3] is the backend/ directory.
MODEL_DIR = Path(__file__).resolve().parents[3] / "ml" / "models"

MODEL_PATH = MODEL_DIR / "parkinsons_demo_classifier.joblib"
METADATA_PATH = MODEL_DIR / "parkinsons_demo_classifier_metadata.json"

RISK_MODEL_PATH = MODEL_DIR / "parkinsons_risk_classifier.joblib"
RISK_METADATA_PATH = MODEL_DIR / "parkinsons_risk_classifier_metadata.json"

_model = None
_metadata = None
_risk_model = None
_risk_metadata = None

DISCLAIMER = (
    "This is a DEMONSTRATION classifier trained on a public research dataset "
    "(UCI Parkinsons, 195 voice recordings from roughly 31-32 people; the publisher and the model metadata differ by one). It is NOT connected "
    "to any patient's real data, is NOT part of the NEURO-MAS clinical pipeline, "
    "and does NOT diagnose the person submitting this request. It exists solely "
    "to demonstrate a trained ML component."
)

RISK_DISCLAIMER = (
    "This is a DEMONSTRATION classifier trained on a public research dataset "
    "(UCI Parkinson's Telemonitoring, 5,875 recordings from 42 patients). It "
    "predicts whether a patient's symptom trend (relative to their OWN baseline "
    "visit) is worsening, using a demonstration-only threshold that is NOT a "
    "validated clinical cutoff. It is NOT connected to any patient's real data, "
    "is NOT part of the NEURO-MAS clinical pipeline, and does NOT assess the "
    "person submitting this request. Its reported cross-patient ROC-AUC (~0.64) was "
    "selected on the same cross-validation folds it is reported on, has no confidence interval, and has not been compared with "
    "models that use elapsed time or baseline severity alone; it has NOT been shown to exceed what those non-voice inputs would "
    "give, and it is not clinical-grade. It exists solely to demonstrate a trained ML component."
)


def _verified_load(path):
    """Load a joblib artifact only if its SHA-256 matches ml/models/MANIFEST.json (pickle = code execution)."""
    manifest_path = MODEL_DIR / "MANIFEST.json"
    expected = (json.loads(manifest_path.read_text(encoding="utf-8")).get("sha256", {}) if manifest_path.exists() else {}).get(path.name)
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if not expected or not hmac.compare_digest(expected, actual):
        raise HTTPException(503, "Model artifact failed integrity verification and was not loaded.")
    from app.ml.safe_load import UnsafeModelError, restricted_joblib_load
    try:
        return restricted_joblib_load(path)
    except UnsafeModelError as exc:
        logger.error("model_artifact_rejected name=%s reason=%s", path.name, exc)
        raise HTTPException(503, "Model artifact failed safe-loading checks and was not loaded.")


METRICS_STATUS = ("NOT_INDEPENDENTLY_VALIDATED: the performance figures in this metadata were produced by a procedure that "
                  "selected the model on the same cross-validation folds used to report it (optimistic) and carry no confidence "
                  "intervals. See docs/phase2/ML_VALIDATION_RESULTS.md. Clinically unvalidated.")

_domains: dict[str, InputDomain] = {}


def _domain_for(stem: str, kind: str, model, metadata) -> InputDomain:
    """Fitted domain (ml/models/<stem>_domain.json, produced by training on real data) if present, otherwise a
    PROVISIONAL domain from the model's own StandardScaler moments. Cached."""
    if stem not in _domains:
        fitted = MODEL_DIR / f"{stem}_domain.json"
        if fitted.exists():
            _domains[stem] = InputDomain.from_json(fitted.read_text(encoding="utf-8"))
        else:
            _domains[stem] = InputDomain.from_scaler(kind, metadata["feature_columns_in_order"], _scaler_of(model))
    return _domains[stem]


def _scaler_of(model):
    """The pipeline's StandardScaler (found by type). No scaler -> no provisional domain can be derived -> serving must abstain."""
    from sklearn.preprocessing import StandardScaler
    for step in getattr(model, "named_steps", {}).values():
        if isinstance(step, StandardScaler):
            return step
    raise HTTPException(503, "This model has no fitted input-domain file and no scaler to derive a provisional domain from; "
                             "refusing to serve predictions without an input-domain check.")


def _provenance(kind: str) -> dict:
    """Provenance-completeness report of the artifact (ml/validation/artifact_contract.py). Never raises; INVALID if the sidecar is absent."""
    from ml.validation.artifact_contract import load_sidecar_report
    rep = load_sidecar_report(kind, MODEL_DIR)
    return {**rep, "note": "INCOMPLETE_DECLARED/INVALID means the data, code or date behind this model cannot be traced; see the sidecar"}


def _version_info() -> dict:
    import sklearn
    man = json.loads((MODEL_DIR / "MANIFEST.json").read_text(encoding="utf-8")) if (MODEL_DIR / "MANIFEST.json").exists() else {}
    trained = man.get("trained_with_sklearn")
    return {"runtime_sklearn": sklearn.__version__, "trained_with_sklearn": trained,
            "version_mismatch": bool(trained and trained != sklearn.__version__)}


def _load_model():
    global _model, _metadata
    if _model is None:
        if not MODEL_PATH.exists() or not METADATA_PATH.exists():
            raise HTTPException(
                503,
                "Demonstration classifier is not available -- it has not been trained yet. "
                "Run ml/training/train_parkinsons_classifier.py first.",
            )
        _model = _verified_load(MODEL_PATH)
        with open(METADATA_PATH, encoding="utf-8") as f:
            _metadata = json.load(f)
    return _model, _metadata


def _load_risk_model():
    global _risk_model, _risk_metadata
    if _risk_model is None:
        if not RISK_MODEL_PATH.exists() or not RISK_METADATA_PATH.exists():
            raise HTTPException(
                503,
                "Demonstration risk classifier is not available -- it has not been trained yet. "
                "Run ml/training/train_risk_classifier.py first.",
            )
        _risk_model = _verified_load(RISK_MODEL_PATH)
        with open(RISK_METADATA_PATH, encoding="utf-8") as f:
            _risk_metadata = json.load(f)
    return _risk_model, _risk_metadata


@router.post("/parkinsons-classifier", response_model=ParkinsonsPredictionOut)
def classify_parkinsons_voice_sample(payload: ParkinsonsVoiceFeaturesIn, user: dict = Depends(get_current_user)):
    model, metadata = _load_model()
    row = payload.model_dump(by_alias=True)
    verdict = _domain_for("parkinsons_demo_classifier", "voice", model, metadata).check(row)
    if not verdict.in_domain:
        return ParkinsonsPredictionOut(abstained=True, domain=verdict.as_dict(), disclaimer=DISCLAIMER)
    X_row = pd.DataFrame([row])[metadata["feature_columns_in_order"]]

    predicted_class = int(model.predict(X_row)[0])
    probabilities = model.predict_proba(X_row)[0]  # [P(healthy), P(parkinsons)]

    return ParkinsonsPredictionOut(
        domain=verdict.as_dict(),
        predicted_class=predicted_class,
        predicted_label="parkinsons" if predicted_class == 1 else "healthy",
        probability_healthy=round(float(probabilities[0]), 4),
        probability_parkinsons=round(float(probabilities[1]), 4),
        disclaimer=DISCLAIMER,
    )


@router.get("/parkinsons-classifier/info")
def parkinsons_classifier_info(user: dict = Depends(get_current_user)):
    """Returns the model's training metadata (dataset, metrics, thresholds) for transparency."""
    _, metadata = _load_model()
    return {**metadata, "runtime": _version_info(), "metrics_status": METRICS_STATUS, "provenance": _provenance("disease")}


@router.post("/parkinsons-risk-classifier", response_model=ParkinsonsRiskPredictionOut)
def classify_parkinsons_risk_trend(payload: ParkinsonsRiskFeaturesIn, user: dict = Depends(get_current_user)):
    model, metadata = _load_risk_model()
    row = payload.model_dump(by_alias=True)
    verdict = _domain_for("parkinsons_risk_classifier", "risk", model, metadata).check(row)
    if not verdict.in_domain:
        return ParkinsonsRiskPredictionOut(abstained=True, domain=verdict.as_dict(), disclaimer=RISK_DISCLAIMER)
    X_row = pd.DataFrame([row])[metadata["feature_columns_in_order"]]

    predicted_class = int(model.predict(X_row)[0])
    probabilities = model.predict_proba(X_row)[0]  # [P(stable/improving), P(worsening)]

    return ParkinsonsRiskPredictionOut(
        domain=verdict.as_dict(),
        predicted_class=predicted_class,
        predicted_label="worsening" if predicted_class == 1 else "stable_or_improving",
        probability_stable_or_improving=round(float(probabilities[0]), 4),
        probability_worsening=round(float(probabilities[1]), 4),
        disclaimer=RISK_DISCLAIMER,
    )


@router.get("/parkinsons-risk-classifier/info")
def parkinsons_risk_classifier_info(user: dict = Depends(get_current_user)):
    """Returns the model's training metadata (dataset, metrics, thresholds) for transparency."""
    _, metadata = _load_risk_model()
    return {**metadata, "runtime": _version_info(), "metrics_status": METRICS_STATUS, "provenance": _provenance("risk")}