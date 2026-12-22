from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core import audit, consent
from app.core.server_writes import server_writer
from app.core.actions import shown_status
from app.core.config import get_settings
from app.core.ratelimit import rate_limit_user

from app.core.supabase_client import get_supabase_admin_client, get_authed_client
from app.schemas.api import (
    AllergyIn,
    ConditionIn,
    LongitudinalMetricIn,
    MedicationIn,
    MetricReadingIn,
    ObservationBatchIn,
    PatientCreate,
    PatientOut,
)
from app.services import safe_presentation
from app.services.auth import get_current_user
from app.services.repository import risk_of

router = APIRouter(prefix="/patients", tags=["patients"])

MIGRATION_NEEDED = "Run scripts/migration_phase7_history.sql on the database first."


class MedicationChangeIn(BaseModel):
    started_on: date | None = None
    stopped_on: date | None = None


def _as_date(value) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def _visible_patient(client, patient_id: str) -> dict:
    """The patient row if the caller may see it; otherwise 404 (row-level security returns no row)."""
    try:
        uuid.UUID(patient_id)
    except ValueError:
        raise HTTPException(404, "patient not found")
    rows = client.table("patients").select("*").eq("id", patient_id).execute().data
    if not rows:
        raise HTTPException(404, "patient not found")
    return rows[0]


def _check_dates(started: date | None, stopped: date | None) -> None:
    if any(d and d > date.today() for d in (started, stopped)):
        raise HTTPException(422, "a start or stop date cannot be in the future")
    if started and stopped and stopped < started:
        raise HTTPException(422, "the stop date is before the start date")


def _fetch_condition_names(client, patient_id: str) -> list[str]:
    rows = client.table("conditions").select("preferred_name").eq("patient_id", patient_id).execute().data
    return [r["preferred_name"] for r in rows]


def _conditions_by_patient(client, patient_ids: list[str]) -> dict[str, list[str]]:
    """One query per 100 patients (keeps the URL short) instead of one per patient."""
    found: dict[str, list[str]] = {}
    for i in range(0, len(patient_ids), 100):
        rows = (client.table("conditions").select("patient_id,preferred_name")
                .in_("patient_id", patient_ids[i:i + 100]).execute().data)
        for r in rows:
            found.setdefault(r["patient_id"], []).append(r["preferred_name"])
    return found


def _patient_out(p: dict, conditions: list[str]) -> PatientOut:
    return PatientOut(id=p["id"], full_name=p["full_name"], age=p["age"], sex=p["sex"], conditions=conditions,
                      created_at=p.get("created_at"))


# -- MIGRATED to Supabase (real RLS, real auth) -----------------------------

def _resolve_clinician_id(requested: str | None, user: dict, caller_role: str) -> str | None:
    """Audit fix: `clinician_id` was taken verbatim from the request body, so a caller could attach a
    patient record to ANY clinician id. A clinician always owns their own patients; anyone else may only
    name an id that really belongs to a clinician profile."""
    if caller_role == "clinician":
        if requested and requested != user["sub"]:
            raise HTTPException(403, "a clinician can only create patients assigned to themselves")
        return user["sub"]
    if not requested:
        return None
    try:
        uuid.UUID(requested)
    except ValueError:
        raise HTTPException(422, "clinician_id must be a UUID")
    rows = get_supabase_admin_client().table("profiles").select("role").eq("id", requested).execute().data
    if not rows or rows[0]["role"] != "clinician":
        raise HTTPException(422, "clinician_id does not refer to a clinician")
    return requested


@router.post("", response_model=PatientOut)
def create_patient(payload: PatientCreate, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute()
    caller_role = profile.data[0]["role"] if profile.data else "patient"
    row = {
        "full_name": payload.full_name,
        "age": payload.age,
        "sex": payload.sex,
        "preferred_language": payload.preferred_language,
        "user_id": user["sub"] if caller_role == "patient" else None,
        "clinician_id": _resolve_clinician_id(payload.clinician_id, user, caller_role),
    }
    result = client.table("patients").insert(row).execute()
    if not result.data:
        raise HTTPException(500, "Failed to create patient")
    p = result.data[0]
    # NOTE: condition tracking (payload.conditions) is still not persisted here --
    # each string is ambiguously either a disease_id or a preferred_name (see the
    # field's own docstring), and resolving that needs a real knowledge-base
    # lookup decision that hasn't been made yet. Use POST /patients/{id}/conditions
    # below for now, which takes explicit, unambiguous fields.
    return _patient_out(p, [])


class AIConsentIn(BaseModel):
    granted: bool
    # Needed to GIVE consent: the version of the text that was shown (consent.CONSENT_TEXT), so agreeing is never implied.
    text_version: str | None = Field(default=None, max_length=40)
    # Needed when the patient has no login of their own and a clinician records what the patient said.
    patient_agreed_in_person: bool = False


@router.put("/{patient_id}/ai-consent")
def set_ai_consent(patient_id: str, payload: AIConsentIn, user: dict = Depends(get_current_user)):
    """
    Record (or withdraw) the patient's own consent to external AI processing (rules: app/core/consent.py).
    Giving: only the patient, if they have a login; otherwise a clinician who confirms the patient agreed in person.
    Withdrawing: anyone who may update the record, at any time, with nothing to confirm.
    Runs as the caller under RLS. Withdrawal is seen by the next request, because consent is re-read before each one;
    data already sent cannot be recalled.
    Requires scripts/migration_phase2_privacy.sql to have been applied (the columns do not exist before that).
    """
    client = get_authed_client(user["_access_token"])
    on_behalf = False
    if payload.granted:
        patient = _visible_patient(client, patient_id)
        if payload.text_version != consent.CONSENT_TEXT_VERSION:
            raise HTTPException(409, "the consent text has changed or was not shown; read the current text and choose again")
        if patient.get("user_id"):
            if str(patient["user_id"]) != str(user["sub"]):
                raise HTTPException(403, "only the patient can give this consent, from their own account")
        else:
            role = client.table("profiles").select("role").eq("id", user["sub"]).execute().data
            if not role or role[0].get("role") != "clinician":
                raise HTTPException(403, "only a clinician can record consent for a patient without an account")
            if not payload.patient_agreed_in_person:
                raise HTTPException(422, "confirm that the patient was shown this text and agreed in person")
            on_behalf = True
    row = {"external_ai_consent": payload.granted,
           "external_ai_consent_at": datetime.now(timezone.utc).isoformat(),
           "external_ai_consent_by": user["sub"]}
    try:
        res = client.table("patients").update(row).eq("id", patient_id).execute()
    except Exception:
        raise HTTPException(500, "could not record consent (is the privacy migration applied?)")
    if not res.data:
        raise HTTPException(404, "patient not found")      # also what RLS-filtered rows look like
    audit.record(server_writer(client, patient_id), patient_id, "ai_consent_changed",
                 {"by": user["sub"], "granted": payload.granted, "text_version": payload.text_version,
                  "recorded_by_clinician_for_patient": on_behalf}, actor_id=user["sub"])
    return {"patient_id": patient_id, "external_ai_consent": payload.granted, "recorded_at": row["external_ai_consent_at"]}


@router.get("/{patient_id}", response_model=PatientOut)
def get_patient(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    result = client.table("patients").select("*").eq("id", patient_id).execute()
    if not result.data:
        raise HTTPException(404, "patient not found")
    return _patient_out(result.data[0], _fetch_condition_names(client, patient_id))


def _like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").replace("*", "")


@router.get("")
def list_patients(
    q: str | None = Query(default=None, max_length=200, description="part of the name, any letter case"),
    limit: int | None = Query(default=None, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Newest first where the record has a creation time. Without `limit` the response is the same list as before; the
    database may still cap how many rows one request returns (Supabase: 1000 by default), so page large practices."""
    client = get_authed_client(user["_access_token"])

    def fetch(column: str):
        query = client.table("patients").select("*")
        if q and q.strip():
            query = query.ilike("full_name", f"%{_like_literal(q.strip())}%")
        query = query.order(column, desc=column == "created_at")
        if limit is not None:
            query = query.range(offset, offset + limit - 1)
        elif offset:
            query = query.range(offset, offset + 999)
        return query.execute().data

    try:
        rows = fetch("created_at")
    except Exception:                  # a database without the column: stable order, no "recent" meaning
        rows = fetch("id")
    conditions = _conditions_by_patient(client, [p["id"] for p in rows])
    return [_patient_out(p, conditions.get(p["id"], [])) for p in rows]


@router.get("/{patient_id}/allergies")
def list_allergies(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _visible_patient(client, patient_id)
    rows = client.table("allergies").select("*").eq("patient_id", patient_id).order("substance").execute().data
    return [{"id": r["id"], "substance": r["substance"]} for r in rows]


@router.get("/{patient_id}/ai-consent")
def get_ai_consent(patient_id: str, user: dict = Depends(get_current_user)):
    """The recorded choice. "unavailable" means this database cannot record one (privacy migration not applied): it is
    never read as consent. "needs_renewal": a consent is stored but does not count (reason says why), so nothing is sent.
    `enforced` says whether this server requires consent before external processing (always in production)."""
    client = get_authed_client(user["_access_token"])
    row = _visible_patient(client, patient_id)
    settings = get_settings()
    counts, reason = consent.evaluate(row)
    if "external_ai_consent" not in row:
        status, at, by_you = "unavailable", None, False
    else:
        status = "granted" if counts else "needs_renewal" if row["external_ai_consent"] is True else "not_granted"
        at = row.get("external_ai_consent_at")
        by_you = row.get("external_ai_consent_by") == user["sub"]
    return {"patient_id": patient_id, "status": status, "recorded_at": at, "recorded_by_you": by_you,
            "reason": reason, "text": consent.CONSENT_TEXT,
            "patient_has_account": bool(row.get("user_id")),
            "you_are_the_patient": bool(row.get("user_id")) and str(row["user_id"]) == str(user["sub"]),
            "enforced": bool(settings.require_patient_consent),
            # on_by_default is the server owner's setting for invented patients. It is not consent and is never stored as one.
            "policy": "consent_required" if settings.require_patient_consent else "on_by_default",
            "ai_active": consent.processing_allowed(row) and str(settings.external_processing_mode).lower() != "disabled",
            "opted_out": consent.opted_out(row), "ai_processing_enabled": bool(settings.ai_processing_enabled),
            "external_processing_mode": str(settings.external_processing_mode).lower()}


# Everything about one patient that the caller's own access rules allow them to read. (table, columns, patient column)
EXPORT_TABLES = [
    ("conditions", "*"), ("allergies", "*"), ("medications", "*"), ("longitudinal_metrics", "*"),
    ("metric_readings", "*"), ("observations", "*"), ("symptom_assessments", "*"), ("chat_messages", "*"),
    ("workflows", "*"), ("agent_event_log", "*"), ("actions", "*"), ("alerts", "*"), ("audit_events", "*"),
    ("emergency_contacts", "*"),
    ("caregiver_links", "id,invite_email,relationship,permission,status,caregiver_name,notify,is_emergency_contact,"
                        "consented_at,accepted_at,revoked_at"),       # never the invitation code's hash
]
_TABLE_MISSING = {"PGRST205", "42P01"}


def _all_rows(client, table: str, columns: str, patient_id: str) -> list[dict]:
    """Every row, whatever the database's per-request cap; raises rather than return a shortened list."""
    rows: list[dict] = []
    while True:
        page = (client.table(table).select(columns, count="exact").eq("patient_id", patient_id).order("id")
                .range(len(rows), len(rows) + 999).execute())
        rows += page.data
        total = page.count if page.count is not None else len(rows)
        if len(rows) >= total:
            return rows
        if not page.data:
            raise RuntimeError("incomplete read")


@router.get("/{patient_id}/export", dependencies=[Depends(rate_limit_user("export", "export_rate_limit_per_minute"))])
def export_record(patient_id: str, user: dict = Depends(get_current_user)):
    """A copy of the record for the patient or their treating clinician (row-level security decides; caregivers have no
    table access). All or nothing: a failed read, or a failed audit entry, returns an error and no data."""
    client = get_authed_client(user["_access_token"])
    patient = _visible_patient(client, patient_id)
    data: dict[str, list] = {}
    not_available: list[str] = []
    for table, columns in EXPORT_TABLES:
        try:
            data[table] = _all_rows(client, table, columns, patient_id)
        except Exception as exc:
            if getattr(exc, "code", None) in _TABLE_MISSING:
                not_available.append(table)
                continue
            raise HTTPException(500, "The export could not be completed, so nothing was exported.")
    counts = {t: len(r) for t, r in data.items()}
    if not audit.record(server_writer(client, patient_id), patient_id, "record_exported",
                        {"by": user["sub"], "rows": counts}, actor_id=user["sub"]):
        raise HTTPException(500, "The export could not be recorded in the audit history, so nothing was exported.")
    body = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "exported_by": user["sub"],
        "patient": patient,
        "records": data,
        "not_available": not_available,
        "not_included": ["delivery records of notifications (kept by the server, ids and states only)",
                         "uploaded report files and voice recordings (they are not stored)"],
        "note": "Machine-generated entries are decision support, not confirmed diagnoses.",
    }
    return JSONResponse(body, headers={"Cache-Control": "no-store",
                                       "Content-Disposition": f'attachment; filename="patient-record-{patient["id"]}.json"'})


@router.post("/{patient_id}/conditions")
def add_condition(patient_id: str, payload: ConditionIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    row = {"patient_id": patient_id, **payload.model_dump()}
    result = client.table("conditions").insert(row).execute()
    if not result.data:
        raise HTTPException(500, "Failed to add condition")
    return result.data[0]


@router.post("/{patient_id}/allergies")
def add_allergy(patient_id: str, payload: AllergyIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    row = {"patient_id": patient_id, **payload.model_dump()}
    result = client.table("allergies").insert(row).execute()
    if not result.data:
        raise HTTPException(500, "Failed to add allergy")
    return result.data[0]


@router.post("/{patient_id}/longitudinal-metrics")
def add_longitudinal_metric(patient_id: str, payload: LongitudinalMetricIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    row = {"patient_id": patient_id, **payload.model_dump()}
    result = client.table("longitudinal_metrics").insert(row).execute()
    if not result.data:
        raise HTTPException(500, "Failed to add longitudinal metric")
    return result.data[0]


@router.post("/{patient_id}/metric-readings")
def add_metric_reading(patient_id: str, payload: MetricReadingIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    row = {"patient_id": patient_id, "metric": payload.metric, "value": payload.value}
    if payload.recorded_at:
        row["recorded_at"] = payload.recorded_at
    result = client.table("metric_readings").insert(row).execute()
    if not result.data:
        raise HTTPException(500, "Failed to add metric reading")
    return result.data[0]


@router.post("/{patient_id}/observations")
def add_observations(patient_id: str, payload: ObservationBatchIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")

    rows = []
    for s in payload.symptoms:
        rows.append({"patient_id": patient_id, "modality": "symptom", "payload": s.model_dump()})
    for med in payload.medication_logs:
        rows.append({"patient_id": patient_id, "modality": "medication_log", "payload": med.model_dump()})
    if payload.wearable:
        rows.append({"patient_id": patient_id, "modality": "wearable", "payload": payload.wearable})
    if payload.vitals:
        rows.append({"patient_id": patient_id, "modality": "vital", "payload": payload.vitals})
    if payload.caregiver_notes:
        rows.append({"patient_id": patient_id, "modality": "caregiver_report", "payload": {"note": payload.caregiver_notes}})
    if rows:
        client.table("observations").insert(rows).execute()
    return {"stored": len(rows)}


@router.post("/{patient_id}/medications")
def add_medication(patient_id: str, payload: MedicationIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient_result = client.table("patients").select("id").eq("id", patient_id).execute()
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    _check_dates(payload.started_on, payload.stopped_on)
    row = {"patient_id": patient_id, **payload.model_dump(mode="json", exclude={"started_on", "stopped_on"})}
    # Only sent when given, so the route keeps working before the history migration is applied.
    row.update(payload.model_dump(mode="json", include={"started_on", "stopped_on"}, exclude_none=True))
    if payload.stopped_on:
        row["active"] = False
    try:
        result = client.table("medications").insert(row).execute()
    except Exception as exc:
        if payload.started_on or payload.stopped_on:
            raise HTTPException(503, MIGRATION_NEEDED) from exc
        raise
    if not result.data:
        raise HTTPException(500, "Failed to add medication")
    return {"id": result.data[0]["id"]}


@router.get("/{patient_id}/medications")
def list_medications(patient_id: str, user: dict = Depends(get_current_user)):
    """Medication history: current and stopped medicines."""
    client = get_authed_client(user["_access_token"])
    if not client.table("patients").select("id").eq("id", patient_id).execute().data:
        raise HTTPException(404, "patient not found")
    rows = client.table("medications").select("*").eq("patient_id", patient_id).execute().data
    keep = ("id", "name", "active", "schedule", "started_on", "stopped_on")
    return sorted(({k: r.get(k) for k in keep} for r in rows),
                  key=lambda r: (not r["active"], str(r["name"]).lower()))


@router.patch("/{patient_id}/medications/{medication_id}")
def change_medication(patient_id: str, medication_id: str, payload: MedicationChangeIn,
                      user: dict = Depends(get_current_user)):
    """Record when a medicine was started or stopped. A record of what happened, never an instruction."""
    client = get_authed_client(user["_access_token"])
    rows = (client.table("medications").select("*").eq("id", medication_id).eq("patient_id", patient_id)
            .execute().data)
    if not rows:
        raise HTTPException(404, "medication not found")
    started = payload.started_on or _as_date(rows[0].get("started_on"))
    _check_dates(started, payload.stopped_on)
    change = payload.model_dump(mode="json", exclude_none=True)
    if payload.stopped_on:
        change["active"] = False
    if not change:
        raise HTTPException(422, "give started_on or stopped_on")
    try:
        done = client.table("medications").update(change).eq("id", medication_id).execute()
    except Exception as exc:
        raise HTTPException(503, MIGRATION_NEEDED) from exc
    if not done.data:
        raise HTTPException(403, "the medication could not be changed. " + MIGRATION_NEEDED)
    return {"id": medication_id, **change}


@router.get("/{patient_id}/timeline")
def get_timeline(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    events = client.table("audit_events").select("*").eq("patient_id", patient_id).order("timestamp").execute().data
    return [{"timestamp": e["timestamp"], "event": e["event"], "detail": e["detail_json"]} for e in events]


@router.get("/{patient_id}/risk")
def get_risk(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    result = (
        client.table("agent_event_log")
        .select("*")
        .eq("patient_id", patient_id)
        .eq("agent_name", "risk_stratification_agent")
        .order("timestamp", desc=True)
        .limit(1)
        .execute()
    )
    if not result.data:
        return {"message": "no risk assessment yet for this patient"}
    row = result.data[0]
    wf = client.table("workflows").select("*").eq("id", row["workflow_id"]).execute().data if row.get("workflow_id") else []
    raw = row["result_json"].get("raw_payload", {})
    return {**raw, "risk": risk_of(wf, client)[wf[0]["id"]] if wf else None}


@router.get("/{patient_id}/agent-events")
def get_agent_events(patient_id: str, workflow_id: str | None = None, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    query = client.table("agent_event_log").select("*").eq("patient_id", patient_id)
    if workflow_id:
        query = query.eq("workflow_id", workflow_id)
    events = query.order("timestamp").execute().data
    # Model-written text is returned only for runs whose AI review completed, however old the run is.
    ids, checks = sorted({e["workflow_id"] for e in events if e.get("workflow_id")}), {}
    for i in range(0, len(ids), 100):
        for w in client.table("workflows").select("id,result_json").in_("id", ids[i:i + 100]).execute().data:
            checks[w["id"]] = (w.get("result_json") or {}).get("verification")
    return [{
        "workflow_id": e["workflow_id"], "agent_name": e["agent_name"], "status": e["status"],
        "confidence": e["confidence"], "timestamp": e["timestamp"],
        "result": safe_presentation.withhold(e["result_json"], checks.get(e["workflow_id"])),
    } for e in events]


@router.get("/{patient_id}/explanations")
def get_explanations(patient_id: str, workflow_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    wf_result = client.table("workflows").select("*").eq("id", workflow_id).execute()
    if not wf_result.data or wf_result.data[0]["patient_id"] != patient_id:
        raise HTTPException(404, "workflow not found")
    wf = wf_result.data[0]
    events = client.table("agent_event_log").select("*").eq("workflow_id", workflow_id).execute().data
    actions = client.table("actions").select("*").eq("workflow_id", workflow_id).execute().data
    return {
        "what_happened": wf["trigger_reason"],
        "consensus": wf["result_json"].get("consensus"),
        "which_agents_participated": [e["agent_name"] for e in events],
        "what_each_agent_found": {
            e["agent_name"]: {
                "confidence": e["confidence"],
                "reasoning_summary": safe_presentation.withhold(
                    e["result_json"], wf["result_json"].get("verification")).get("reasoning_summary"),
                "findings": e["result_json"].get("findings"),
            } for e in events
        },
        "safety_and_actions": [
            {
                "action_type": a["action_type"], "status": shown_status(a), "risk_level": a["risk_level"],
                "autonomy_level": a["autonomy_level"], "requires_human_approval": a["requires_human_approval"],
                "safety_reasons": a["safety_reasons_json"],
            } for a in actions
        ],
    }


@router.get("/{patient_id}/alerts")
def get_patient_alerts(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    alerts = client.table("alerts").select("*").eq("patient_id", patient_id).order("created_at", desc=True).execute().data
    return [{
        "id": a["id"], "severity": a["severity"], "reason": a["reason"], "evidence": a["evidence_json"],
        "status": a["status"], "created_at": a["created_at"],
    } for a in alerts]