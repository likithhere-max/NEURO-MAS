"""
Repository layer: builds the in-memory PatientState (the agents' shared
blackboard) from persisted Supabase rows, and persists workflow outcomes back
to Supabase (agent event logs, audit events, actions, alerts).

Keeping this translation in one place means the agents/orchestrator never
touch the Supabase client directly -- they only ever see the Pydantic
PatientState / AgentResult contracts, which keeps the "core" package
DB-agnostic.
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from supabase import Client

from app.core import consent
from app.core.config import get_settings
from app.core.metric_semantics import classify_change
from app.ml.longitudinal import analyze_series
from app.orchestrator.orchestrator import WorkflowState
from app.services import risk_classification, safe_presentation, symptom_history
from app.schemas.patient_state import (
    AdherenceState,
    BehavioralState,
    ClinicianConstraints,
    CognitiveState,
    Demographics,
    DiseaseState,
    EnvironmentalState,
    LongitudinalTrend,
    MedicationState,
    PatientPreferences,
    PatientState,
    RiskState,
    SymptomState,
)


def build_patient_state(client: Client, patient: dict) -> PatientState:
    patient_id = patient["id"]

    conditions_rows = client.table("conditions").select("*").eq("patient_id", patient_id).execute().data
    medications_rows = client.table("medications").select("*").eq("patient_id", patient_id).execute().data
    allergies_rows = client.table("allergies").select("*").eq("patient_id", patient_id).execute().data
    metrics_rows = client.table("longitudinal_metrics").select("*").eq("patient_id", patient_id).execute().data
    readings_rows = (
        client.table("metric_readings")
        .select("*")
        .eq("patient_id", patient_id)
        .order("recorded_at")
        .execute()
        .data
    )

    conditions = [c["preferred_name"] for c in conditions_rows]

    active_meds = [
        {"name": med["name"], "active": med["active"], "schedule": med.get("schedule")}
        for med in medications_rows if med["active"]
    ]
    # Phase 3 (D08): only ACTIVE medications count -- a stopped drug's old adherence must not drag the current average down.
    adherence_values = [med.get("adherence_pct_30d") for med in medications_rows
                        if med["active"] and med.get("adherence_pct_30d") is not None]
    adherence_avg = round(sum(adherence_values) / len(adherence_values), 3) if adherence_values else None

    # Group individual readings by metric as (timestamp, value) pairs (already ordered oldest-first by the
    # query above). Longitudinal analysis (app/ml/longitudinal.py) uses the real timestamps; it only ever
    # compares a patient with their OWN history, never with a population.
    readings_by_metric: dict[str, tuple[list, list]] = {}
    for r in readings_rows:
        times, vals = readings_by_metric.setdefault(r["metric"], ([], []))
        times.append(r.get("recorded_at"))
        vals.append(r["value"])

    def _anomaly_fields(metric_name: str) -> dict:
        times, values = readings_by_metric.get(metric_name, ([], []))
        if not values:
            return {}
        report = analyze_series(metric_name, times, values)
        point = report.statistics.get("point_t_interval", {}) if report.statistics else {}
        if report.detection_status in ("insufficient_data", "invalid_input"):
            method = "insufficient_history" if report.detection_status == "insufficient_data" else "invalid_input"
        else:
            method = report.method_version
        return {
            "anomaly_method": method,
            "anomaly_z_score": point.get("z_score"),
            "is_personal_anomaly": report.any_signal,
            "readings_available": report.observation_count,
            "anomaly_report": report.as_dict(),
        }

    trends = [
        LongitudinalTrend(
            metric=met["metric"],
            baseline_value=met["baseline_value"],
            current_value=met["current_value"],
            window=met["window"],
            trend=classify_change(met["metric"], met["baseline_value"], met["current_value"])["classification"],
            **_anomaly_fields(met["metric"]),
        )
        for met in metrics_rows
    ]

    # Metrics that have raw readings but no longitudinal_metrics row at all
    # yet still surface their own-history anomaly signal (baseline/current
    # stay at their defaults -- there's genuinely nothing there).
    covered_metrics = {met["metric"] for met in metrics_rows}
    for metric_name in readings_by_metric:
        if metric_name in covered_metrics:
            continue
        trends.append(LongitudinalTrend(metric=metric_name, **_anomaly_fields(metric_name)))

    wearable_baselines = {}
    for met in metrics_rows:
        if met["metric"] == "tremor_amplitude":
            wearable_baselines["tremor_amplitude_baseline"] = met["baseline_value"]
        if met["metric"] == "gait_speed_m_s":
            wearable_baselines["gait_speed_baseline"] = met["baseline_value"]

    state = PatientState(
        patient_id=patient_id,
        demographics=Demographics(age=patient.get("age"), sex=patient.get("sex")),
        disease_state=DiseaseState(conditions=conditions),
        symptom_state=SymptomState(),
        medication_state=MedicationState(
            active_medications=active_meds,
            allergies=[a["substance"] for a in allergies_rows],
            adherence_pct_30d=adherence_avg,
        ),
        risk_state=RiskState(),
        behavioral_state=BehavioralState(),
        cognitive_state=CognitiveState(),
        adherence_state=AdherenceState(),
        environmental_state=EnvironmentalState(),
        longitudinal_trends=trends,
        wearable_metrics=wearable_baselines,
        metric_series=readings_by_metric,
        patient_preferences=PatientPreferences(
            preferred_language=patient.get("preferred_language"),
            notification_opt_in=patient.get("notification_opt_in", True),
        ),
        # NOTE: `clinician_restricted_actions` existed on the old SQLite Patient
        # model but was never added as a column on the real Supabase `patients`
        # table (dropped when patients.py was migrated). Always empty until/
        # unless that column is added back -- flagged here rather than guessed.
        clinician_constraints=ClinicianConstraints(restricted_actions=[]),
    )
    state.external_ai_consent = consent.processing_allowed(patient)
    state.redaction_identifiers = [n for n in [patient.get("full_name")] if n]
    state.data_completeness = state.compute_completeness()
    return state


def consensus_to_dict(c) -> dict | None:
    if c is None:
        return None
    return {
        "top_hypothesis": c.top_hypothesis, "disagreement": c.disagreement,
        "hypotheses": [h.__dict__ for h in c.hypotheses], "margin": c.margin,
        "action_permitted": c.action_permitted, "reason": c.reason,
        # honest labelling of what the numbers are (docs/phase2/CONSENSUS_DESIGN.md)
        "score_kind": c.score_kind, "calibrated": c.calibrated, "probability": c.probability,
        "ties": c.ties, "caveats": c.caveats, "non_voting_agents": c.non_voting_agents,
        "disagreement_meaning": getattr(c, "disagreement_meaning", None),
        "source_spread": getattr(c, "source_spread", None),
        "independent_sources_for_leader": getattr(c, "independent_sources_for_leader", None),
    }


def build_persist_payload(state: WorkflowState) -> dict:
    """Everything that must be stored for one workflow, as plain JSON-able rows. Pure function (unit-testable
    without a database); consumed by both the RPC path and the sequential fallback."""
    wf_row = {
        "id": state.workflow_id,
        "patient_id": state.patient_id,
        "trigger_reason": state.trigger_reason,
        "status": state.status,
        "is_emergency": state.is_emergency,
        "started_at": state.started_at,
        "completed_at": state.completed_at,
        "result_json": {
            "consensus": consensus_to_dict(state.consensus),
            "degraded": getattr(state, "degraded", False),
            "failed_agents": getattr(state, "failed_agents", []),
            "timed_out_agents": getattr(state, "timed_out_agents", []),
            "deadline_exceeded": getattr(state, "deadline_exceeded", False),
            "emergency_screen": getattr(state, "emergency_screen", {}),
            "verification": getattr(state, "verification", {}),
            "risk": getattr(state, "risk", None) or None,
            **({"visit_date": state.input_payload["visit_date"], "record_origin": state.input_payload.get("record_origin")}
               if (state.input_payload or {}).get("visit_date") else {}),
        },
    }
    events = [
        {"workflow_id": state.workflow_id, "patient_id": state.patient_id, "agent_name": n,
         "status": r.status, "confidence": r.confidence, "result_json": r.model_dump(mode="json")}
        for n, r in state.agent_results.items()
    ]
    audits = [
        {"workflow_id": state.workflow_id, "patient_id": state.patient_id, "event": e["event"],
         "detail_json": e["detail"], "timestamp": e["timestamp"]}
        for e in state.audit_events
    ]
    actions, alerts = [], []
    # A past visit entered now: its proposed steps stay in the agent results, but they are not opened as today's to-dos or
    # alerts. A possible emergency is always recorded in full.
    past_visit = bool((state.input_payload or {}).get("past_visit")) and not state.is_emergency
    if past_visit:
        audits.append({"workflow_id": state.workflow_id, "patient_id": state.patient_id, "event": "past_visit_no_new_tasks",
                       "detail_json": {"visit_date": state.input_payload.get("visit_date"), "steps_kept_in_agent_results": len(state.proposed_actions)},
                       "timestamp": state.completed_at or state.started_at})
    for a in [] if past_visit else state.proposed_actions:
        actions.append({
            "id": a.action_id, "patient_id": a.patient_id, "workflow_id": a.workflow_id, "action_type": a.action_type,
            "reason": a.reason, "evidence_json": a.evidence, "risk_level": a.risk_level,
            "autonomy_level": a.autonomy_level, "requires_human_approval": a.requires_human_approval,
            "approved_by": a.approved_by, "status": a.status, "safety_reasons_json": a.safety_reasons,
        })
        # Medium+ risk / human-review actions surface as Alerts for the UI.
        if a.requires_human_approval or a.risk_level in {"high", "restricted"}:
            alerts.append({
                "patient_id": a.patient_id, "workflow_id": a.workflow_id,
                "severity": "critical" if state.is_emergency and a.action_type == "emergency_escalation" else (
                    "high" if a.risk_level in {"high", "restricted"} else "medium"),
                "reason": a.reason, "evidence_json": a.evidence, "status": "open",
            })
    return {"workflow": wf_row, "agent_events": events, "audit_events": audits, "actions": actions, "alerts": alerts}


def persist_workflow(client: Client, state: WorkflowState) -> dict:
    """
    Store a finished workflow. Two paths:

      * settings.persist_via_rpc  -> one transaction (RPC `persist_workflow_atomic`; all-or-nothing, idempotent on
        the workflow id via ON CONFLICT DO NOTHING).
      * default (sequential)      -> the workflow row is written FIRST with result_json.persist_state="persisting",
        children next, and the marker is flipped to "complete" LAST. A crash in between therefore leaves a row that
        says it is incomplete rather than a silently partial "completed" run, and a retry with the same workflow id
        (idempotency key) detects it and rewrites the children instead of duplicating them.
    """
    payload = build_persist_payload(state)
    wf_row = payload["workflow"]

    if get_settings().persist_via_rpc:
        res = client.rpc("persist_workflow_atomic", {"p_payload": payload}).execute()
        data = res.data
        if isinstance(data, list):
            data = data[0] if data else None
        if not data:
            raise RuntimeError("persist_workflow_atomic returned no result")
        return data if isinstance(data, dict) else {"id": state.workflow_id}

    existing = client.table("workflows").select("*").eq("id", state.workflow_id).execute().data
    if existing:
        if (existing[0].get("result_json") or {}).get("persist_state", "complete") == "complete":
            return existing[0]                       # idempotent replay: already fully stored
        for table in ("agent_event_log", "audit_events", "actions"):   # incomplete earlier attempt: rewrite children
            client.table(table).delete().eq("workflow_id", state.workflow_id).execute()
        wf = existing[0]
    else:
        pending = {**wf_row, "result_json": {**wf_row["result_json"], "persist_state": "persisting"}}
        result = client.table("workflows").insert(pending).execute()
        if not result.data:
            raise RuntimeError("Failed to persist workflow")
        wf = result.data[0]

    try:
        for table, rows in (("agent_event_log", payload["agent_events"]), ("audit_events", payload["audit_events"]),
                            ("actions", payload["actions"]), ("alerts", payload["alerts"])):
            if rows:
                client.table(table).insert(rows).execute()
        final = {**wf_row["result_json"], "persist_state": "complete"}
        client.table("workflows").update({"result_json": final}).eq("id", state.workflow_id).execute()
    except Exception:
        try:   # best-effort: record that the stored run is incomplete (never raises over the original error)
            client.table("workflows").update(
                {"result_json": {**wf_row["result_json"], "persist_state": "incomplete"}}).eq("id", state.workflow_id).execute()
        except Exception:
            pass
        raise
    return wf


def record_emergency_checkpoint(client: Client, state: WorkflowState) -> bool:
    """Durable early record of a pre-scan emergency, written BEFORE the slow agents run so that a later crash,
    timeout, client disconnect or persistence failure cannot lose it. Idempotent per workflow id."""
    if not state.is_emergency:
        return False
    marker = "EMERGENCY PRE-SCAN"
    existing = client.table("alerts").select("id,reason").eq("workflow_id", state.workflow_id).execute().data or []
    if any(str(a.get("reason", "")).startswith(marker) for a in existing):
        return True
    client.table("alerts").insert({
        "patient_id": state.patient_id, "workflow_id": state.workflow_id, "severity": "critical",
        "reason": f"{marker}: possible emergency detected by the deterministic screen (workflow {state.workflow_id}); "
                  "full assessment still running -- clinician review required.",
        "evidence_json": state.emergency_screen.get("matched", []), "status": "open",
    }).execute()
    return True


def build_case_context(client: Client, patient_id: str, patient: dict | None = None, workflow_id: str | None = None) -> dict:
    """
    Compact, structured summary of a patient's most recent assessment --
    NOT a raw dump of workflow/agent-event rows. Built for two consumers:
    the AI Assistant chat (app/services/chat_assistant.py) and, later, any
    "explain this result" UI panel. Kept in one place (repository.py, next
    to build_patient_state) so both stay in sync with the real DB shape
    instead of each re-deriving it independently.

    Returns {"has_assessment": False, ...} rather than raising when the
    patient has no workflow yet -- an empty case is a normal state, not an
    error.
    """
    if patient is None:
        patient_result = client.table("patients").select("*").eq("id", patient_id).execute()
        patient = patient_result.data[0] if patient_result.data else {}

    context: dict = {
        "patient": {
            "full_name": patient.get("full_name"),
            "age": patient.get("age"),
            "sex": patient.get("sex"),
        },
        "has_assessment": False,
    }

    conditions_rows = client.table("conditions").select("preferred_name").eq("patient_id", patient_id).execute().data
    context["patient"]["known_conditions"] = [c["preferred_name"] for c in conditions_rows]

    q = client.table("workflows").select("*").eq("patient_id", patient_id)
    # `workflow_id`: the newest VISIT when the caller knows it (an earlier visit can be entered later)
    wf_result = (q.eq("id", workflow_id) if workflow_id else q.order("started_at", desc=True)).limit(1).execute()
    if not wf_result.data:
        return context
    wf = wf_result.data[0]

    events = (
        client.table("agent_event_log")
        .select("*")
        .eq("workflow_id", wf["id"])
        .execute()
        .data
    )
    verification = (wf.get("result_json") or {}).get("verification")
    by_agent = {e["agent_name"]: safe_presentation.withhold(e["result_json"], verification) for e in events}

    assessment_result = (
        client.table("symptom_assessments")
        .select("*")
        .eq("workflow_id", wf["id"])
        .limit(1)
        .execute()
    )
    assessment = assessment_result.data[0] if assessment_result.data else None

    diagnostic = by_agent.get("neuro_diagnostic_agent", {}).get("raw_payload", {})
    risk = by_agent.get("risk_stratification_agent", {}).get("raw_payload", {})
    knowledge = by_agent.get("knowledge_agent", {}).get("raw_payload", {})
    personalization = by_agent.get("personalization_agent", {}).get("raw_payload", {})
    data_intake = by_agent.get("data_intake_agent", {}).get("raw_payload", {})

    extracted = (assessment or {}).get("extracted_json") or {}

    context.update({
        "has_assessment": True,
        # model-written answers about this assessment only if its AI review completed (safe_presentation)
        "model_text_allowed": safe_presentation.model_text_allowed(verification),
        "ai_review_status": ((verification or {}).get("ai") or {}).get("status"),
        "workflow_id": wf["id"],
        "assessed_at": wf["started_at"],
        "trigger_reason": wf["trigger_reason"],
        "is_emergency": wf["is_emergency"],
        "reported_symptoms": [s.get("name") for s in extracted.get("symptoms", [])] if extracted else None,
        "associated_features": extracted.get("associated_features") if extracted else None,
        "symptom_duration": extracted.get("duration") if extracted else None,
        "symptom_progression": extracted.get("progression") if extracted else None,
        "diagnostic_candidates": [
            {
                "name": c.get("preferred_name"),
                # Similarity score (closeness of wording between the reported symptoms and the knowledge-base entry,
                # 0-1). Not a probability and not a confidence in a diagnosis. Older stored runs have only the legacy
                # scaled value, which is reported under its own name rather than mislabelled.
                "similarity_score": c.get("similarity"),
                "legacy_scaled_score": None if c.get("similarity") is not None else c.get("confidence"),
                "shared_reported_symptoms": c.get("matched_concepts") or c.get("matched_terms"),
                "matched_terms": c.get("matched_terms"),
            }
            for c in diagnostic.get("candidate_conditions", [])[:5]
        ],
        "diagnostic_red_flags": diagnostic.get("red_flags", []),
        "diagnostic_missing_information": diagnostic.get("missing_information", []),
        "risk_scores": risk.get("heuristic_scores", {}),
        "risk": (classified := risk_classification.stored(wf, risk)),
        "risk_overall_bucket": "not assessed (not enough information)" if classified["category"] == "UNASSESSABLE"
                               else classified["category"].lower(),
        "evidence_citations": [
            {"condition": c.get("disease"), "source_url": c.get("source_url")}
            for c in knowledge.get("citations", [])
        ],
        "monitoring_plan": personalization.get("monitoring_plan", []),
        "personalization_reasons": personalization.get("personalization_reasons", []),
        "urgency": data_intake.get("urgency"),
        "data_quality": data_intake.get("data_quality"),
        "reasoning_summaries": {
            agent_name: result.get("reasoning_summary")
            for agent_name, result in by_agent.items()
            if result.get("reasoning_summary")
        },
    })
    return context


def consent_probe(client, patient_id: str):
    """Re-reads the patient's consent flag from the record. Used immediately before any consent-requiring external
    request, so a revocation made while an assessment is running stops later sends. Errors propagate (the privacy layer
    treats an unreadable consent as no consent)."""
    def probe() -> bool:
        rows = client.table("patients").select(consent.CONSENT_COLUMNS).eq("id", patient_id).limit(1).execute().data or []
        return bool(rows) and consent.processing_allowed(rows[0])
    return probe



def risk_of(workflows: list[dict], client: Client) -> dict[str, dict]:
    """workflow id -> the one risk category (stored with the run, or worked out from what an older run stored)."""
    out = {w["id"]: risk_classification.stored(w, None) for w in workflows if ((w.get("result_json") or {}).get("risk") or {}).get("category")}
    old = [w for w in workflows if w["id"] not in out]
    if old:
        rows = client.table("agent_event_log").select("workflow_id,status,result_json").eq(
            "agent_name", "risk_stratification_agent").in_("workflow_id", [w["id"] for w in old]).execute().data or []
        by_id = {r["workflow_id"]: r for r in rows}
        for w in old:
            r = by_id.get(w["id"]) or {}
            out[w["id"]] = risk_classification.stored(w, (r.get("result_json") or {}).get("raw_payload"), r.get("status") or "completed")
    return out


_JOIN = "\n\nUpdate: "


def reported_text(row: dict, older: list[dict]) -> str:
    """Only what was typed in that entry. Until 23 Dec 2026 the screen sent every earlier description again in front of the new
    one; the stored text is left exactly as it is, and the repeated part is only left out when shown."""
    text = str(row.get("free_text") or "")
    for prev in older:                               # newest first
        before = str(prev.get("free_text") or "")
        if before and text.startswith(before + _JOIN):
            return text[len(before) + len(_JOIN):].strip()
    return text


def assessment_history(client: Client, patient_id: str, limit: int | None = None) -> list[dict]:
    """Every saved assessment as its own record, newest first, with its own time, text, symptoms, risk and check result."""
    q = client.table("symptom_assessments").select("*").eq("patient_id", patient_id).order("created_at", desc=True)
    rows = q.execute().data or []
    rows.sort(key=visit_key, reverse=True)           # by the date of the visit; the time of saving decides within a day
    ids = [r["workflow_id"] for r in rows if r.get("workflow_id")]
    workflows = client.table("workflows").select("*").in_("id", ids).execute().data or [] if ids else []
    by_id = {w["id"]: w for w in workflows}
    risk = risk_of(workflows, client) if workflows else {}
    out = []
    for i, r in enumerate(rows):
        w = by_id.get(r.get("workflow_id")) or {}
        check = (w.get("result_json") or {}).get("verification") or {}
        extra = r.get("extracted_json") or {}
        out.append({**r, "number": len(rows) - i, "visit_date": extra.get("visit_date"), "record_origin": extra.get("record_origin"), "follow_up": i < len(rows) - 1,
                    "reported_text": reported_text(r, rows[i + 1:]),
                    "is_emergency": w.get("is_emergency"), "risk": risk.get(r.get("workflow_id")),
                    "verification_outcome": check.get("outcome") or "NOT_RUN",
                    "ai_review_status": (check.get("ai") or {}).get("status")})
    return out[:limit] if limit else out


def visit_key(row: dict) -> tuple[str, str]:
    """(date of the visit, time of saving). Without a visit date, the visit is the day it was saved (display time zone)."""
    saved = str(row.get("created_at") or "")
    return str((row.get("extracted_json") or {}).get("visit_date") or local_day(saved)), saved


def local_day(stamp: str) -> str:
    try:
        d = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo(get_settings().display_timezone)).date().isoformat()
    except Exception:  # noqa: BLE001 - an unreadable stamp sorts by its own text
        return stamp[:10]


def previous_assessments(client: Client, patient_id: str, before: str | None = None, limit: int = 60) -> list[dict]:
    """What the Monitoring Agent compares a new report with, newest first: only visits up to `before` (a visit date), so an
    earlier visit entered late is not compared with later ones. The text itself is only read here, by fixed rules, and only
    what they found is passed on."""
    out = []
    for r in assessment_history(client, patient_id):
        day = visit_key(r)[0]
        if before and day > before:
            continue
        out.append({"assessed_at": r.get("visit_date") or r.get("created_at"), "is_emergency": r.get("is_emergency"),
                    "category": (r.get("risk") or {}).get("category"), "said": symptom_history.said(r["reported_text"], (r.get("extracted_json") or {}).get("quick_check")),
                    "symptoms": [{k: s.get(k) for k in ("name", "status", "frequency", "progression", "severity")}
                                 for s in ((r.get("extracted_json") or {}).get("symptoms") or [])]})
    return out[:limit]
