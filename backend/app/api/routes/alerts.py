from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.core import audit
from app.core.server_writes import server_writer
from app.core.supabase_client import get_authed_client
from app.schemas.api import AlertAcknowledgeIn
from app.services.auth import get_current_user

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _caller_role(client, user: dict) -> str:
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute()
    return profile.data[0]["role"] if profile.data else "patient"


@router.post("/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, payload: AlertAcknowledgeIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    # Audit fix (High): any authenticated role (including the patient the alert is about) could
    # acknowledge/dismiss a critical alert. Acknowledgement is a clinical-staff action.
    if _caller_role(client, user) != "clinician":
        raise HTTPException(403, "only a clinician may acknowledge an alert")
    result = client.table("alerts").update({
        "status": "acknowledged",
        "acknowledged_by": user["sub"],
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", alert_id).execute()
    if not result.data:
        raise HTTPException(404, "alert not found")
    alert = result.data[0]
    if alert.get("patient_id"):
        audit.record(server_writer(client, alert["patient_id"]), alert["patient_id"], "alert_acknowledged",
                     {"by": user["sub"], "alert_id": alert["id"]}, alert.get("workflow_id"), actor_id=user["sub"])
    return {"id": alert["id"], "status": alert["status"]}


@router.get("")
def list_alerts(status_filter: str | None = None, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    query = client.table("alerts").select("*")
    if status_filter:
        query = query.eq("status", status_filter)
    alerts = query.order("created_at", desc=True).execute().data
    return [{
        "id": a["id"], "patient_id": a["patient_id"], "severity": a["severity"], "reason": a["reason"],
        "status": a["status"], "created_at": a["created_at"],
    } for a in alerts]


@router.get("/actions/pending")
def pending_approvals(user: dict = Depends(get_current_user)):
    """Actions waiting for this clinician's decision, across the patients they treat, oldest first."""
    client = get_authed_client(user["_access_token"])
    if _caller_role(client, user) != "clinician":
        raise HTTPException(403, "only a clinician has a review list")
    actions = client.table("actions").select("*").eq("status", "pending_approval").execute().data
    if not actions:
        return []
    patient_ids = sorted({a["patient_id"] for a in actions})
    workflow_ids = sorted({a["workflow_id"] for a in actions if a.get("workflow_id")})
    names, started = {}, {}
    for i in range(0, len(patient_ids), 100):
        for p in client.table("patients").select("id,full_name").in_("id", patient_ids[i:i + 100]).execute().data:
            names[p["id"]] = p["full_name"]
    for i in range(0, len(workflow_ids), 100):
        for w in client.table("workflows").select("id,started_at").in_("id", workflow_ids[i:i + 100]).execute().data:
            started[w["id"]] = w["started_at"]
    items = [{
        "action_id": a["id"], "patient_id": a["patient_id"], "patient_name": names.get(a["patient_id"]),
        "workflow_id": a.get("workflow_id"), "raised_at": started.get(a.get("workflow_id")),
        "action_type": a["action_type"], "reason": a.get("reason"), "risk_level": a.get("risk_level"),
        "autonomy_level": a.get("autonomy_level"),
    } for a in actions]
    return sorted(items, key=lambda x: x["raised_at"] or "")


@router.post("/actions/{action_id}/approve")
def approve_action(action_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    if _caller_role(client, user) != "clinician":
        raise HTTPException(403, "only a clinician may authorize a restricted action")
    # Only an action that is actually awaiting approval can be approved. "approved" records the clinician's decision
    # and nothing more: nothing has been performed or delivered.
    result = (
        client.table("actions")
        .update({"status": "approved", "approved_by": user["sub"]})
        .eq("id", action_id)
        .eq("status", "pending_approval")
        .execute()
    )
    if not result.data:
        raise HTTPException(404, "no pending action with that id")
    action = result.data[0]
    if action.get("patient_id"):
        audit.record(server_writer(client, action["patient_id"]), action["patient_id"], "action_approved",
                     {"by": user["sub"], "action_id": action["id"], "action_type": action.get("action_type")},
                     action.get("workflow_id"), actor_id=user["sub"])
    return {"id": action["id"], "status": action["status"], "approved_by": action["approved_by"]}
