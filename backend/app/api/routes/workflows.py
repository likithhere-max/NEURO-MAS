from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from app.core import consent, privacy, progress
from app.services.clinical_rules import detect_emergency_detailed
from app.core.supabase_client import get_authed_client
from app.orchestrator.orchestrator import run_workflow
from app.schemas.api import WorkflowTriggerIn
from app.schemas.api import SymptomIn
from app.schemas.symptom_assessment import SymptomAssessmentIn, ExtractedSymptomProfile
from app.services.auth import get_current_user
from app.services import notification_service, safe_presentation
from app.services.repository import (
    assessment_history,
    consent_probe,
    local_day,
    previous_assessments,
    risk_of,
    build_patient_state,
    consensus_to_dict,
    persist_workflow,
    record_emergency_checkpoint,
)
from app.services.gap_recognition import recognize_gaps
from app.services.symptom_extraction import (
    SymptomExtractionError,
    extract_symptom_profile,
    extract_with_built_in_reader,
    extracted_profile_to_symptom_ins,
    narrative_context,
    patient_text,
)

from app.core.actions import shown_status
from app.core.config import get_settings
from app.core.server_writes import server_writer
from app.core.ratelimit import rate_limit_user  # noqa: E402

router = APIRouter(prefix="/workflows", tags=["workflows"])
logger = logging.getLogger("neuromas.workflows")


_IDEM_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def _workflow_id_for(patient_id: str, idempotency_key: str | None) -> str | None:
    """Deterministic workflow id from (patient, Idempotency-Key): a retried request maps to the SAME row, and the
    primary key makes a second concurrent insert fail instead of duplicating the run."""
    if idempotency_key is None:
        return None
    if not _IDEM_RE.match(idempotency_key):
        raise HTTPException(422, "Idempotency-Key must be 8-128 characters from [A-Za-z0-9._:-]")
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neuromas:{patient_id}:{idempotency_key}"))


def _stored_complete_workflow(client, workflow_id: str | None):
    if not workflow_id:
        return None
    rows = client.table("workflows").select("*").eq("id", workflow_id).execute().data
    if rows and (rows[0].get("result_json") or {}).get("persist_state", "complete") == "complete":
        return rows[0]
    return None


async def _deliver_notifications(client, workflow_state, patient: dict) -> None:
    """After the workflow is stored, hand permitted actions to the configured channel (if any). A failure here is
    logged and escalated by the dispatcher; it never changes the already-stored assessment or the HTTP result."""
    try:
        # Admin credentials are requested only when a delivery channel is configured (default: none).
        admin = None
        if (get_settings().notification_channel or "none").lower() != "none":
            from app.core.supabase_client import get_supabase_admin_client
            admin = await asyncio.to_thread(get_supabase_admin_client)
        dispatcher = notification_service.build_dispatcher(
            admin, escalate=notification_service.make_alert_escalation(client),
            audit=lambda event: logger.info("notification_audit %s", event))
        if dispatcher is None:
            return
        await notification_service.dispatch_workflow_notifications(workflow_state, patient, dispatcher, client)
    except Exception as exc:
        logger.error("notification_stage_failed error_class=%s", type(exc).__name__)


class _UnavailableWriter:
    """Stands in when the server-only database client cannot be built at request time. Every use raises, which the
    existing paths already handle: an emergency result is still returned (persisted=False), anything else fails visibly."""
    def __getattr__(self, name):
        raise RuntimeError("the server-only database client is not available")


def _writer(client, patient_id: str):
    """Client for the protected tables (results, agent log, audit, actions, alerts, symptom assessments)."""
    try:
        return server_writer(client, patient_id)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        logger.error("server_writer_unavailable patient_id=%s", patient_id)
        return _UnavailableWriter()


def _emergency_checkpoint(client):
    async def cb(state, name):
        # blocking Supabase call off the event loop; failure is logged by the orchestrator, never fatal
        await asyncio.to_thread(record_emergency_checkpoint, client, state)
    return cb


def _persist_or_degrade(client, workflow_state) -> bool:
    """Persist the workflow. Audit fix (High): persistence is 5+ non-transactional inserts; a failure
    used to turn into a bare 500 and the computed emergency flag never reached the caller.

    Emergency runs: swallow the persistence error (logged), return the result with persisted=False so
    the patient is still told. Non-emergency runs: re-raise (nothing safety-critical to salvage).
    Returns True if persisted."""
    try:
        persist_workflow(client, workflow_state)
        return True
    except Exception as exc:
        logger.error("persist_workflow_failed workflow_id=%s emergency=%s error=%s",
                     workflow_state.workflow_id, workflow_state.is_emergency, type(exc).__name__)
        if workflow_state.is_emergency:
            return False
        raise HTTPException(500, "could not save the assessment; please retry")


def _save_observations(client, rows: list[dict]) -> bool:
    """The raw inputs behind a run that is already stored. A failure here is logged and reported in the response; it
    must not turn a finished (possibly emergency) result into an error that never reaches the person."""
    if not rows:
        return True
    try:
        client.table("observations").insert(rows).execute()
        return True
    except Exception as exc:
        logger.error("observations_save_failed error_class=%s", type(exc).__name__)
        return False


# An emergency wording must never wait on, or be lost with, the language model: extraction gets this long at most.
EMERGENCY_EXTRACTION_BUDGET_S = 8.0
SEEK_CARE = " If this is sudden or severe, seek urgent care now; do not wait for this app."
_FOLLOW_UPS = ("onset_answer", "worsening_answer", "severity_answer", "frequency_answer", "location_answer",
               "triggers_answer", "associated_symptoms_answer")


def _can_read_patient(user: dict, patient_id: str) -> bool:
    try:
        client = get_authed_client(user["_access_token"])
        return bool(client.table("patients").select("id").eq("id", patient_id).execute().data)
    except Exception as exc:  # noqa: BLE001 -- the assessment itself reports the failure
        logger.warning("urgent_precheck_failed error_class=%s", type(exc).__name__)
        return False


def _check_visit(client, payload: SymptomAssessmentIn, user: dict) -> dict:
    """Visit date and origin of an entry. Only a clinician may enter a past visit; never a future one. In this prototype every
    past visit is invented history and has to say so."""
    if payload.visit_date is None:
        return {"record_origin": payload.record_origin} if payload.record_origin else {}
    today = date.fromisoformat(local_day(datetime.now(timezone.utc).isoformat()))
    if payload.visit_date > today or payload.visit_date.year < 2000:
        raise HTTPException(422, "the visit date must not be in the future")
    profile = client.table("profiles").select("role").eq("id", user["sub"]).execute().data
    if not profile or profile[0]["role"] != "clinician":
        raise HTTPException(403, "only a clinician can enter a visit date")
    if payload.visit_date < today and get_settings().prototype_fictional_data_only and payload.record_origin != "synthetic":
        raise HTTPException(422, "this prototype holds invented patients only: mark a past visit as a synthetic record")
    return {"visit_date": payload.visit_date.isoformat(), "record_origin": payload.record_origin,
            "past_visit": payload.visit_date < today}


def _previous(client, patient_id: str, before: str | None = None) -> list[dict]:
    """Earlier reports for the Monitoring Agent. The new report is assessed even if they cannot be read (logged)."""
    try:
        return previous_assessments(client, patient_id, before)
    except Exception as exc:  # noqa: BLE001
        logger.error("previous_assessments_failed error_class=%s", type(exc).__name__)
        return []


def _follow_up_answers(payload: SymptomAssessmentIn) -> list[str]:
    return [a.strip() for a in (getattr(payload, f) for f in _FOLLOW_UPS) if a and a.strip()]


def _sounds_urgent(payload: SymptomAssessmentIn) -> bool:
    """The deterministic rules over everything the person typed, before any model is involved."""
    return detect_emergency_detailed([payload.free_text or "", *_follow_up_answers(payload)])["is_emergency"]


_running: set = set()   # keeps streaming tasks referenced until they finish


@router.post("/neurological-assessment/{patient_id}",
             dependencies=[Depends(rate_limit_user("workflow", "workflow_rate_limit_per_minute"))])
async def trigger_neurological_assessment(
    patient_id: str,
    payload: WorkflowTriggerIn,
    user: dict = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    client = await asyncio.to_thread(get_authed_client, user["_access_token"])
    workflow_id = _workflow_id_for(patient_id, idempotency_key)

    patient_result = await asyncio.to_thread(lambda: client.table("patients").select("*").eq("id", patient_id).execute())
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    patient = patient_result.data[0]

    if await asyncio.to_thread(_stored_complete_workflow, client, workflow_id):
        return {"idempotent_replay": True, **await asyncio.to_thread(_load_workflow, client, workflow_id)}

    writer = await asyncio.to_thread(_writer, client, patient_id)
    patient_state = await asyncio.to_thread(build_patient_state, client, patient)
    input_payload = {
        "symptoms": [s.model_dump() for s in payload.observations.symptoms],
        "medication_logs": [ml.model_dump() for ml in payload.observations.medication_logs],
        "wearable": payload.observations.wearable,
        "vitals": payload.observations.vitals,
        "caregiver_notes": payload.observations.caregiver_notes,
    }
    workflow_state = await run_workflow(
        patient_id=patient_id,
        trigger_reason=payload.trigger_reason,
        input_payload=input_payload,
        patient_state=patient_state,
        workflow_id=workflow_id,
        on_checkpoint=_emergency_checkpoint(writer),
        consent_probe=consent_probe(client, patient_id),
    )

    # persist_workflow() must run BEFORE the observations insert below: unlike
    # the old SQLAlchemy session (which auto-ordered inserts by foreign-key
    # dependency within one flush/commit), each Supabase REST call is its own
    # immediate insert -- and observations.workflow_id has a foreign key to
    # workflows.id, so the workflows row has to exist first.
    persisted = await asyncio.to_thread(_persist_or_degrade, writer, workflow_state)
    if not persisted:
        return _serialize_workflow(workflow_state, persisted=False)

    # Persist raw observations too, tagged with this workflow id.
    observation_rows = [
        {
            "patient_id": patient_id,
            "workflow_id": workflow_state.workflow_id,
            "modality": "symptom",
            "payload": s.model_dump(),
        }
        for s in payload.observations.symptoms
    ]
    if payload.observations.caregiver_notes:
        observation_rows.append({
            "patient_id": patient_id,
            "workflow_id": workflow_state.workflow_id,
            "modality": "caregiver_report",
            "payload": {"note": payload.observations.caregiver_notes},
        })
    observations_saved = await asyncio.to_thread(_save_observations, client, observation_rows)

    await _deliver_notifications(writer, workflow_state, patient)
    return {**_serialize_workflow(workflow_state), "observations_saved": observations_saved}


@router.post("/symptom-assessment/{patient_id}",
             dependencies=[Depends(rate_limit_user("workflow", "workflow_rate_limit_per_minute"))])
async def trigger_symptom_assessment(
    patient_id: str,
    payload: SymptomAssessmentIn,
    user: dict = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """
    Real natural-language symptom entry point (2-day review sprint feature).

    Extracts structured clinical features from the patient's own free-text
    description, converts them into the same SymptomIn contract the manual
    /workflows/neurological-assessment/{id} endpoint already uses, and runs
    the UNMODIFIED existing multi-agent pipeline (run_workflow) over them.
    This endpoint adds a real input layer -- it does not add a second
    diagnostic pipeline.
    """
    client = await asyncio.to_thread(get_authed_client, user["_access_token"])
    workflow_id = _workflow_id_for(patient_id, idempotency_key)

    # Blocking database calls run in a worker thread (performance audit 2026-12-22): on the event loop they serialised
    # every concurrent request, emergency streams included.
    patient_result = await asyncio.to_thread(lambda: client.table("patients").select("*").eq("id", patient_id).execute())
    if not patient_result.data:
        raise HTTPException(404, "patient not found")
    patient = patient_result.data[0]

    if not payload.free_text or not payload.free_text.strip():
        raise HTTPException(422, "free_text is required")

    visit = await asyncio.to_thread(_check_visit, client, payload, user)

    if await asyncio.to_thread(_stored_complete_workflow, client, workflow_id):   # replay BEFORE another LLM extraction
        stored = await asyncio.to_thread(lambda: client.table("symptom_assessments").select("*").eq(
            "workflow_id", workflow_id).limit(1).execute().data)
        return {"idempotent_replay": True, "assessment": stored[0] if stored else None,
                "extracted": stored[0]["extracted_json"] if stored else None,
                "workflow": await asyncio.to_thread(_load_workflow, client, workflow_id)}

    urgent = _sounds_urgent(payload)
    progress.stage("reading", "started")
    extracted = None
    method = "language_model"
    failure: HTTPException | None = None
    with privacy.processing_scope(purpose="symptom_extraction", consent=consent.processing_allowed(patient),
                                  identifiers=[patient.get("full_name")],
                                  consent_probe=consent_probe(client, patient_id)):   # only read when consent is required
        gate = await asyncio.to_thread(privacy.decide, "generate")
        if not gate.allowed:
            failure = HTTPException(403, f"external AI processing is not permitted for this patient ({gate.reason}).{SEEK_CARE}")
        else:
            try:
                extracted = await asyncio.wait_for(extract_symptom_profile(payload),
                                                   EMERGENCY_EXTRACTION_BUDGET_S if urgent else None)
            except (SymptomExtractionError, asyncio.TimeoutError) as exc:
                failure = HTTPException(502, f"{exc}{SEEK_CARE}")
    if extracted is None and get_settings().symptom_reader_fallback:
        extracted, method = extract_with_built_in_reader(payload), "built_in_reader"
        if extracted is None:          # the reader did run: say that, not that AI is not permitted
            failure = HTTPException(502, "The built-in reader did not recognise a symptom in this description. That does not "
                                         f"mean nothing is wrong. Try describing what happens, where and how often.{SEEK_CARE}")
    # Without any reader there is nothing to run, so say why instead of returning a misleading result.
    if extracted is None and not urgent:
        raise failure or HTTPException(502, f"The description could not be read.{SEEK_CARE}")
    extraction_available = extracted is not None
    if extracted is None:            # only reachable for urgent wording: run the rules on the patient's own words
        method = "safety_rules_only"
        extracted = ExtractedSymptomProfile(missing_information=["symptom details could not be read automatically"])

    progress.stage("reading", "completed" if extraction_available else "failed")
    # Gap recognition (research 2026-12-22): what the patient said that the profile does not carry. Deterministic first;
    # an optional model pass only for still-uncovered clauses, only with permission, never for urgent text.
    # The gap model pass needs the PATIENT's own consent (not only the global policy), re-read right before sending.
    patient_consents = consent.processing_allowed(patient)
    with privacy.processing_scope(purpose="gap_recognition", consent=patient_consents,
                                  identifiers=[patient.get("full_name")],
                                  consent_probe=consent_probe(client, patient_id)):
        gap_report = await recognize_gaps(
            patient_text(payload), extracted,
            model_permitted=patient_consents,       # also after the built-in reader: that is when help is needed most
            urgent=urgent, model_configured=bool(get_settings().gemini_api_key))
    symptom_ins = extracted_profile_to_symptom_ins(payload.free_text, extracted)
    answers = _follow_up_answers(payload)
    if answers:                      # the emergency rules must see these even if extraction drops them
        symptom_ins.insert(1, SymptomIn.model_construct(name="patient answers to guided questions", free_text=". ".join(answers)))

    writer = await asyncio.to_thread(_writer, client, patient_id)
    patient_state = await asyncio.to_thread(build_patient_state, client, patient)
    quick_check = payload.quick_check.model_dump(exclude_none=True) if payload.quick_check else {}
    input_payload = {
        "previous_assessments": await asyncio.to_thread(_previous, client, patient_id, visit.get("visit_date")),
        **visit,
        "quick_check": quick_check,
        "symptoms": [s.model_dump() for s in symptom_ins],
        "medication_logs": [],
        "wearable": {},
        "vitals": {},
        "caregiver_notes": None,
        "narrative_context": {**narrative_context(extracted), "gap_recognition": gap_report.as_dict(),
                              "extraction": {"method": method, "primary_failed": failure is not None}},
    }
    workflow_state = await run_workflow(
        patient_id=patient_id,
        trigger_reason="patient_symptom_assessment",
        input_payload=input_payload,
        patient_state=patient_state,
        workflow_id=workflow_id,
        on_checkpoint=_emergency_checkpoint(writer),
        consent_probe=consent_probe(client, patient_id),
    )

    # Same ordering requirement as trigger_neurological_assessment above:
    # persist_workflow() must run before the observations insert, since
    # observations.workflow_id has a foreign key to workflows.id.
    persisted = await asyncio.to_thread(_persist_or_degrade, writer, workflow_state)
    if not persisted:
        return {"assessment": None, "extracted": extracted.model_dump(), "workflow": _serialize_workflow(workflow_state, persisted=False)}

    observation_rows = [
        {
            "patient_id": patient_id,
            "workflow_id": workflow_state.workflow_id,
            "modality": "symptom",
            "payload": s.model_dump(),
        }
        for s in symptom_ins
    ]
    observations_saved = await asyncio.to_thread(_save_observations, client, observation_rows)

    assessment_row = {
        "patient_id": patient_id,
        "workflow_id": workflow_state.workflow_id,
        "free_text": payload.free_text,
        "extracted_json": {**extracted.model_dump(), **({"quick_check": quick_check} if quick_check else {}),
                           **{k: v for k, v in visit.items() if k != "past_visit" and v}},
    }
    try:
        assessment_result = await asyncio.to_thread(lambda: writer.table("symptom_assessments").insert(assessment_row).execute())
        assessment = assessment_result.data[0] if assessment_result.data else None
    except Exception as exc:
        logger.error("symptom_assessment_save_failed emergency=%s error_class=%s",
                     workflow_state.is_emergency, type(exc).__name__)
        if not workflow_state.is_emergency:
            raise HTTPException(500, "could not save the assessment; please retry")
        assessment = None

    await _deliver_notifications(writer, workflow_state, patient)
    return {
        "assessment": assessment,
        "extracted": extracted.model_dump(),
        "workflow": _serialize_workflow(workflow_state),
        "observations_saved": observations_saved,
        "extraction_available": extraction_available,
        "extraction_method": method,
        "gap_recognition": gap_report.as_dict(),
    }


@router.post("/symptom-assessment/{patient_id}/stream",
             dependencies=[Depends(rate_limit_user("workflow", "workflow_rate_limit_per_minute"))])
async def stream_symptom_assessment(
    patient_id: str,
    payload: SymptomAssessmentIn,
    user: dict = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Same pipeline as above, as Server-Sent Events: real agent start/finish events, then one `result` or `error`."""
    queue: asyncio.Queue = asyncio.Queue()

    async def work():
        try:
            if _sounds_urgent(payload) and await asyncio.to_thread(_can_read_patient, user, patient_id):
                queue.put_nowait({"event": "urgent"})          # shown at once, not after the whole analysis
            with progress.listen(queue.put_nowait):
                body = await trigger_symptom_assessment(patient_id, payload, user, idempotency_key)
            queue.put_nowait({"event": "result", "data": jsonable_encoder(body)})
        except HTTPException as exc:
            queue.put_nowait({"event": "error", "status": exc.status_code, "detail": exc.detail})
        except Exception as exc:  # noqa: BLE001
            logger.error("stream_assessment_failed error_class=%s", type(exc).__name__)
            queue.put_nowait({"event": "error", "status": 500, "detail": "The assessment failed."})

    async def events():
        # Not cancelled if the browser disconnects: a started assessment must still be persisted.
        task = asyncio.create_task(work())
        _running.add(task)
        task.add_done_callback(_running.discard)
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield f"data: {json.dumps(item)}\n\n"
            if item["event"] in ("result", "error"):
                return

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/symptom-assessment/{patient_id}/history")
def list_symptom_assessments(patient_id: str, user: dict = Depends(get_current_user)):
    return assessment_history(get_authed_client(user["_access_token"]), patient_id)


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    return _load_workflow(client, workflow_id)


def _load_workflow(client, workflow_id: str) -> dict:
    wf_result = client.table("workflows").select("*").eq("id", workflow_id).execute()
    if not wf_result.data:
        raise HTTPException(404, "workflow not found")
    wf = wf_result.data[0]

    events = client.table("agent_event_log").select("*").eq("workflow_id", workflow_id).order("timestamp").execute().data
    actions = client.table("actions").select("*").eq("workflow_id", workflow_id).execute().data
    audit = client.table("audit_events").select("*").eq("workflow_id", workflow_id).order("timestamp").execute().data

    return {
        "workflow_id": wf["id"],
        "patient_id": wf["patient_id"],
        "status": wf["status"],
        "is_emergency": wf["is_emergency"],
        "risk": risk_of([wf], client)[wf["id"]],
        "trigger_reason": wf["trigger_reason"],
        "started_at": wf["started_at"],
        "completed_at": wf["completed_at"],
        "consensus": wf["result_json"].get("consensus"),
        "degraded": wf["result_json"].get("degraded", False),
        "failed_agents": wf["result_json"].get("failed_agents", []),
        "timed_out_agents": wf["result_json"].get("timed_out_agents", []),
        "deadline_exceeded": wf["result_json"].get("deadline_exceeded", False),
        # stored runs from before 22 Dec 2026 have no verification: shown as "not run", never as passed
        "verification": wf["result_json"].get("verification") or {"outcome": "NOT_RUN", "completed": False},
        "agent_events": [
            {"agent_name": e["agent_name"], "status": e["status"], "confidence": e["confidence"], "result": safe_presentation.withhold(e["result_json"], wf["result_json"].get("verification"))}
            for e in events
        ],
        "actions": [{
            "action_id": a["id"], "action_type": a["action_type"], "status": shown_status(a), "risk_level": a["risk_level"],
            "autonomy_level": a["autonomy_level"], "requires_human_approval": a["requires_human_approval"], "reason": a["reason"],
        } for a in actions],
        "audit_trail": [{"timestamp": e["timestamp"], "event": e["event"], "detail": e["detail_json"]} for e in audit],
    }


def _serialize_workflow(state, persisted: bool = True) -> dict:
    return {
        "persisted": persisted,
        "degraded": getattr(state, "degraded", False),
        "failed_agents": getattr(state, "failed_agents", []),
        "timed_out_agents": getattr(state, "timed_out_agents", []),
        "deadline_exceeded": getattr(state, "deadline_exceeded", False),
        "emergency_screen": getattr(state, "emergency_screen", {}),
        "verification": getattr(state, "verification", {}),
        "workflow_id": state.workflow_id,
        "patient_id": state.patient_id,
        "status": state.status,
        "is_emergency": state.is_emergency,
        "risk": getattr(state, "risk", None) or None,
        "trigger_reason": state.trigger_reason,
        "started_at": state.started_at,
        "completed_at": state.completed_at,
        "consensus": consensus_to_dict(state.consensus),
        "agent_results": {name: r.model_dump() for name, r in state.agent_results.items()},
        "proposed_actions": [a.__dict__ for a in state.proposed_actions],
        "audit_trail": state.audit_events,
        "messages": [msg.model_dump() for msg in state.messages],
    }