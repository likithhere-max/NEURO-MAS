"""Cohort grouping over the patients the signed-in clinician may read (RLS decides which)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.core.supabase_client import get_authed_client
from app.ml.clustering import cluster
from app.services.auth import get_current_user

router = APIRouter(prefix="/cohort", tags=["cohort"])


@router.get("/clusters")
def clusters(user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute().data
    if not profile or profile[0]["role"] != "clinician":
        raise HTTPException(403, "cohort analysis is for clinicians")
    patients = client.table("patients").select("*").execute().data
    features: dict[str, dict] = {}
    for p in patients:
        pid = p["id"]
        meds = client.table("medications").select("*").eq("patient_id", pid).execute().data
        conditions = client.table("conditions").select("*").eq("patient_id", pid).execute().data
        readings = client.table("metric_readings").select("*").eq("patient_id", pid).order("recorded_at").execute().data
        adherence = [m["adherence_pct_30d"] for m in meds if m.get("active") and m.get("adherence_pct_30d") is not None]
        row = {"age": p.get("age"), "active_medicines": float(sum(bool(m.get("active")) for m in meds)),
               "conditions": float(len(conditions)),
               "adherence": sum(adherence) / len(adherence) if adherence else None}
        for r in readings:          # ordered oldest-first, so the latest value wins
            row[r["metric"]] = r["value"]
        features[pid] = row
    result = cluster(features)
    names = {p["id"]: p.get("full_name") for p in patients}
    for g in result.get("groups", []):
        g["patients"] = [{"id": i, "name": names[i]} for i in g.pop("patient_ids")]
    return result
