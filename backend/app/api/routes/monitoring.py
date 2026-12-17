"""Monitoring endpoints: chart series with statistics, multivariate anomaly, medication response."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import get_settings
from app.core.supabase_client import get_authed_client
from app.ml import monitoring
from app.services import trajectory_models
from app.services.auth import get_current_user

router = APIRouter(prefix="/patients", tags=["monitoring"])


def _series(client, patient_id: str) -> dict[str, tuple[list, list]]:
    if not client.table("patients").select("id").eq("id", patient_id).execute().data:
        raise HTTPException(404, "patient not found")
    rows = client.table("metric_readings").select("*").eq("patient_id", patient_id).order("recorded_at").execute().data
    out: dict[str, tuple[list, list]] = {}
    for r in rows:
        times, values = out.setdefault(r["metric"], ([], []))
        times.append(r.get("recorded_at"))
        values.append(r["value"])
    return out


@router.get("/{patient_id}/monitoring")
def get_monitoring(patient_id: str, user: dict = Depends(get_current_user)):
    series = _series(get_authed_client(user["_access_token"]), patient_id)
    return {"series": [monitoring.series_view(m, *series[m]) for m in sorted(series)],
            "multivariate": monitoring.multivariate_anomaly(series),
            "model_estimates": trajectory_models.estimates(series, get_settings())}


@router.get("/{patient_id}/medication-response")
def get_medication_response(patient_id: str, metric: str = Query(min_length=1, max_length=100),
                            start_date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
                            user: dict = Depends(get_current_user)):
    series = _series(get_authed_client(user["_access_token"]), patient_id)
    if metric not in series:
        raise HTTPException(404, "no readings for that metric")
    try:
        return monitoring.medication_response(metric, *series[metric], start_date)
    except ValueError:
        raise HTTPException(422, "start_date is not a real date")
