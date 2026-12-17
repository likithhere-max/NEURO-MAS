"""Run a modality-specific research model for a patient, only on inputs of that modality."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.orchestrator import orchestrator
from app.core.supabase_client import get_authed_client
from app.schemas.symptom_assessment import ExtractedSymptomProfile
from app.services import (diagnosis_model, model_monitor, model_registry, research_models, research_sandbox, symptom_features,
                          synthetic_research, trajectory_models)
from app.services.auth import get_current_user
from app.services.repository import build_case_context, build_patient_state
from app.services.symptom_extraction import extracted_profile_to_symptom_ins
from ml.research.train import TASKS
from ml.training.modalities import MODALITIES

router = APIRouter(tags=["research-models"])
logger = logging.getLogger("neuromas.research_models")


class ResearchInputIn(BaseModel):
    features: dict[str, float] | None = Field(default=None, max_length=2000)
    gait_series_text: str | None = Field(default=None, max_length=2_000_000)


@router.get("/research-models")
def list_models(user: dict = Depends(get_current_user)):
    return research_models.status(get_settings().research_models_dir)


@router.get("/model-health")
def model_health(user: dict = Depends(get_current_user)):
    """Which optional models are configured and loadable. No paths, so nothing about the server is disclosed."""
    s = get_settings()
    out = []
    for kind, folder in (("diagnosis", s.diagnosis_model_path), ("risk", s.risk_model_path),
                         ("deterioration", s.deterioration_model_path)):
        if not folder:
            out.append({"model": kind, "configured": False, "usable": False, "reason": "not_configured"})
            continue
        bundle, reason = diagnosis_model.load(folder)
        if bundle is not None and kind != "diagnosis":
            reason = trajectory_models.why_incompatible(bundle, kind)
        out.append({"model": kind, "configured": True, "usable": bundle is not None and reason is None,
                    "reason": reason})
    return {"models": out, "research_models": research_models.status(s.research_models_dir)}


@router.get("/model-monitoring")
def model_monitoring(user: dict = Depends(get_current_user)):
    """Clinicians only: can each research model be served, and how often has it declined to answer. Counts only."""
    client = get_authed_client(user["_access_token"])
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute().data
    if not profile or profile[0]["role"] != "clinician":
        raise HTTPException(403, "model monitoring is for clinicians only")
    tasks = [*TASKS, synthetic_research.NEURAL_COURSE]
    return {"enabled": synthetic_research.enabled(), "health": synthetic_research.health(tasks),
            "use": model_monitor.snapshot()}


class SandboxIn(BaseModel):
    example: int = Field(default=0, ge=0, le=100_000)
    text: str | None = Field(default=None, max_length=2000)


@router.get("/model-registry")
def get_registry(user: dict = Depends(get_current_user)):
    return model_registry.registry()


@router.post("/research-sandbox/{task}")
def run_sandbox(task: str, payload: SandboxIn, user: dict = Depends(get_current_user)):
    """Synthetic input only: no patient is read and nothing is stored."""
    if task not in TASKS:
        raise HTTPException(404, "unknown research model")
    if payload.text is not None and task != "symptom_pattern":
        raise HTTPException(422, "only the symptom model takes text")
    with model_monitor.muted():
        return research_sandbox.run(task, payload.example, payload.text)


def _latest_symptoms(client, patient_id: str) -> list[dict] | None:
    """The observations the agents saw in the newest saved symptom assessment."""
    rows = client.table("symptom_assessments").select("*").eq("patient_id", patient_id).execute().data
    if not rows:
        return None
    row = max(rows, key=lambda r: str(r.get("created_at") or ""))
    profile = ExtractedSymptomProfile.model_validate(row.get("extracted_json") or {})
    return [s.model_dump() for s in extracted_profile_to_symptom_ins(row.get("free_text") or "", profile)]


@router.get("/patients/{patient_id}/research-signal")
def research_signal(patient_id: str, user: dict = Depends(get_current_user)):
    """SYNTHETIC research output about one patient. Clinicians only, computed on request, nothing is stored."""
    client = get_authed_client(user["_access_token"])
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute().data
    if not profile or profile[0]["role"] != "clinician":
        raise HTTPException(403, "research output is for clinicians only")
    patient = client.table("patients").select("*").eq("id", patient_id).execute().data
    if not patient:
        raise HTTPException(404, "patient not found")
    if not synthetic_research.enabled():
        return {"enabled": False, "diagnosis": None, "series": None}

    state = build_patient_state(client, patient[0])
    latest = build_case_context(client, patient_id, patient[0])
    review = orchestrator.research_review(
        state, _latest_symptoms(client, patient_id),
        {"is_emergency": latest.get("is_emergency"), "risk_bucket": latest.get("risk_overall_bucket")})
    diagnosis, series = review.pop("diagnosis"), review.pop("series")
    logger.info("research_review computed")        # no identifiers: this is not a clinical record
    return {"enabled": True, "diagnosis": diagnosis, "series": series, "orchestrator": review}


@router.post("/patients/{patient_id}/research-models/{modality}")
def run_model(patient_id: str, modality: str, payload: ResearchInputIn, user: dict = Depends(get_current_user)):
    spec = MODALITIES.get(modality)
    if spec is None or modality == "symptoms":
        raise HTTPException(404, "unknown modality")
    client = get_authed_client(user["_access_token"])
    if not client.table("patients").select("id").eq("id", patient_id).execute().data:
        raise HTTPException(404, "patient not found")
    root = get_settings().research_models_dir
    info = next(m for m in research_models.status(root) if m["modality"] == modality)
    if not info["available"]:
        return {"modality": modality, "status": "unavailable", "reason": info["reason"]}

    if spec.app_measured:
        if payload.features or payload.gait_series_text:
            raise HTTPException(422, "this model uses only the app's saved measurements")
        rows = client.table("metric_readings").select("*").eq("patient_id", patient_id).execute().data
        found = research_models.latest_app_inputs(rows, info["required_inputs"])
        if not found:
            return {"modality": modality, "status": "abstained",
                    "reason": f"no recording in the last {research_models.MAX_AGE_DAYS} days has all the inputs"}
        values = found["values"]
    elif modality == "physionet-gait" and payload.gait_series_text:
        try:
            values = research_models.inputs_from_gait_series(payload.gait_series_text)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    elif payload.features:
        values = payload.features
    else:
        raise HTTPException(422, "send the measurements in this dataset's own format")

    result = research_models.predict(root, modality, values)
    if result["status"] in ("predicted", "inconclusive"):       # audit record: which model saw which inputs
        client.table("observations").insert(
            [{"patient_id": patient_id, "modality": "research_model", "payload": result}]).execute()
    return result
