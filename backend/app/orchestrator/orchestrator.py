"""
Orchestrator / Conductor Agent (spec section 6.1 / 34).

Runs the closed loop described in the spec:

    DATA INTAKE -> ROUTE TASKS -> PARALLEL AGENTS -> COLLECT RESULTS
    -> CONFLICT DETECTION -> CONSENSUS -> SAFETY ENGINE -> PERSONALIZATION
    -> ACTION -> AUDIT

Implemented as an explicit async state machine over WORKFLOW_STAGES rather
than a LangGraph graph: for a project this size, an explicit function with a
typed WorkflowState produces the same auditable, inspectable state trail
LangGraph would give us, without adding a framework dependency the project
doesn't otherwise need (see docs/ARCHITECTURE.md, "why not LangGraph").
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.agents.registry import AGENT_DEPENDENCIES, ancestors, get_agent, all_agents
from app.core import progress
from app.core import privacy
from app.core.actions import ProposedAction, build_action
from app.core.config import get_settings
from app.core.consensus import ConsensusOutcome, compute_evidence_consensus
from app.services import ai_output_verification, ai_recovery, ai_synthesis, output_verification, risk_classification, safe_presentation
from app.core.messaging import AgentMessage, MessageType, Priority
from app.schemas.agent import CONFIDENCE_KIND, AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import PatientState
from app.services.clinical_rules import detect_emergency_detailed


@dataclass
class WorkflowState:
    workflow_id: str
    patient_id: str
    trigger_reason: str
    input_payload: dict[str, Any]
    patient_state: PatientState
    agent_results: dict[str, AgentResult] = field(default_factory=dict)
    messages: list[AgentMessage] = field(default_factory=list)
    audit_events: list[dict[str, Any]] = field(default_factory=list)
    consensus: ConsensusOutcome | None = None
    is_emergency: bool = False
    proposed_actions: list[ProposedAction] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: str | None = None
    status: str = "running"
    # Audit fix: a run in which agents failed is no longer indistinguishable from a clean run.
    failed_agents: list[str] = field(default_factory=list)       # FAILED or TIMED_OUT (run is degraded)
    timed_out_agents: list[str] = field(default_factory=list)
    degraded: bool = False
    deadline_exceeded: bool = False
    emergency_screen: dict[str, Any] = field(default_factory=dict)
    risk: dict[str, Any] = field(default_factory=dict)             # the one category every screen shows (risk_classification)
    verification: dict[str, Any] = field(default_factory=dict)     # output_verification (research 2026-12-22)


def _log(state: WorkflowState, event: str, detail: dict[str, Any]) -> None:
    state.audit_events.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "detail": detail,
    })
    progress.emit(event, detail)


async def _checkpoint(state: WorkflowState, cb, name: str) -> None:
    if cb is None:
        return
    try:
        await cb(state, name)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # durability hook failure must not stop the safety workflow
        _log(state, "checkpoint_failed", {"checkpoint": name, "error": type(exc).__name__})


def _upstream_view(state: WorkflowState, agent_name: str) -> dict[str, Any]:
    """Results of this agent's (transitive) dependencies ONLY -- a deterministic view that does not depend on
    which unrelated agents happen to have finished first."""
    return {
        name: {
            "status": r.status, "confidence": r.confidence,
            "findings": [f.model_dump() for f in r.findings], "raw_payload": r.raw_payload,
        }
        for name, r in state.agent_results.items() if name in ancestors(agent_name)
    }


async def _run_agents(state: WorkflowState, per_agent_timeout: float, deadline_s: float, max_concurrency: int) -> None:
    """Run every registered workflow agent respecting AGENT_DEPENDENCIES, with bounded concurrency, per-agent
    timeouts and one global deadline. Every agent ends with exactly one AgentResult (completed / failed /
    timed_out / abstained / ...): nothing is dropped, and nothing is left running when this returns."""
    loop = asyncio.get_running_loop()
    deadline_at = loop.time() + deadline_s
    sem = asyncio.Semaphore(max_concurrency)
    done = {n: asyncio.Event() for n in AGENT_DEPENDENCIES}
    input_payload = state.input_payload

    def _terminal(agent_name: str, task: AgentTask, status: AgentStatus, warning: str, summary: str) -> AgentResult:
        return AgentResult(agent_name=agent_name, task_id=task.task_id, status=status, warnings=[warning],
                           requires_human_review=True, reasoning_summary=summary)

    async def run_one(agent_name: str) -> None:
        try:
            for dep in AGENT_DEPENDENCIES[agent_name]:
                await done[dep].wait()
            agent = get_agent(agent_name)
            intake = state.agent_results.get("data_intake_agent")
            payload = dict(input_payload)
            payload["observations"] = (intake.raw_payload.get("observations", [])
                                       if intake is not None else input_payload.get("symptoms", []))
            payload["upstream_results"] = _upstream_view(state, agent_name)
            payload["is_emergency"] = state.is_emergency         # from the pre-scan: optional AI help is skipped then
            task = AgentTask(workflow_id=state.workflow_id, patient_id=state.patient_id, agent_name=agent_name,
                             reason=f"stage participant for trigger '{state.trigger_reason}'", input_payload=payload)
            state.messages.append(AgentMessage(
                workflow_id=state.workflow_id, patient_id=state.patient_id, sender_agent="orchestrator",
                receiver_agent=agent_name, message_type=MessageType.TASK, priority=Priority.MEDIUM,
                payload={"reason": task.reason}))

            started = loop.time()
            async with sem:
                progress.emit("agent_started", {"agent": agent_name})
                remaining = deadline_at - loop.time()
                if remaining <= 0:
                    state.deadline_exceeded = True
                    result = _terminal(agent_name, task, AgentStatus.TIMED_OUT, "global_deadline_exceeded_before_start",
                                       "Workflow deadline reached before this agent could start.")
                else:
                    limit = min(per_agent_timeout, remaining)
                    try:
                        result = await asyncio.wait_for(agent.execute(task, state.patient_state), timeout=limit)
                        if not isinstance(result, AgentResult):
                            raise TypeError("agent did not return an AgentResult")
                    except asyncio.TimeoutError:
                        global_hit = remaining <= per_agent_timeout
                        state.deadline_exceeded = state.deadline_exceeded or global_hit
                        result = _terminal(agent_name, task, AgentStatus.TIMED_OUT,
                                           "global_deadline_exceeded" if global_hit else f"agent_timeout:{per_agent_timeout}s",
                                           "Agent exceeded its time budget; workflow continues without its input.")
                        _log(state, "agent_timed_out", {"agent": agent_name, "limit_s": round(limit, 3), "global": global_hit})
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # one agent must never crash the workflow
                        result = _terminal(agent_name, task, AgentStatus.FAILED, f"agent_exception:{type(exc).__name__}",
                                           "Agent raised an exception; degraded mode -- workflow continues without this agent's input.")
                        # the text of an exception can quote the patient's words, so only its type is recorded
                        _log(state, "agent_failed", {"agent": agent_name, "error": type(exc).__name__})
            result.duration_ms = round((loop.time() - started) * 1000, 1)
            if result.confidence_kind is None:
                result.confidence_kind = CONFIDENCE_KIND.get(agent_name, "unspecified_not_a_probability")

            if estimates := (result.raw_payload or {}).get("ml_estimates"):
                # Audit record of every model inference: which model version saw which inputs (not streamed).
                state.audit_events.append({
                    "timestamp": datetime.now(timezone.utc).isoformat(), "event": "ml_inference",
                    "detail": {"agent": agent_name, "models": {
                        k: {"status": e["status"], "reason": e.get("reason"), "model": e.get("model"),
                            "inputs": e.get("inputs")} for k, e in estimates.items()}}})

            status = str(result.status)
            if status == "timed_out":
                state.timed_out_agents.append(agent_name)
            if status in ("failed", "timed_out") and agent_name not in state.failed_agents:
                state.failed_agents.append(agent_name)
            state.agent_results[agent_name] = result
            state.messages.append(AgentMessage(
                workflow_id=state.workflow_id, patient_id=state.patient_id, sender_agent=agent_name,
                receiver_agent="orchestrator", message_type=MessageType.ANALYSIS, priority=Priority.MEDIUM,
                payload={"status": result.status, "reasoning_summary": result.reasoning_summary},
                confidence=result.confidence, evidence=result.evidence))
            _log(state, "agent_completed", {"agent": agent_name, "status": result.status,
                                            "confidence": result.confidence, "duration_ms": result.duration_ms})
        finally:
            done[agent_name].set()   # release dependents even on cancellation/crash so nothing waits forever

    tasks = [asyncio.create_task(run_one(n), name=f"agent:{n}") for n in AGENT_DEPENDENCIES]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)   # reap: no orphan tasks after cancellation
        raise
    # deterministic ordering of the results mapping (completion order is not)
    state.agent_results = {n: state.agent_results[n] for n in AGENT_DEPENDENCIES if n in state.agent_results}


async def _run_workflow(
    *,
    patient_id: str,
    trigger_reason: str,
    input_payload: dict[str, Any],
    patient_state: PatientState,
    workflow_id: str | None = None,
    on_checkpoint: Callable[[WorkflowState, str], Awaitable[None]] | None = None,
) -> WorkflowState:
    """`workflow_id` lets a caller make the run idempotent (same id -> same persisted row).
    `on_checkpoint(state, name)` is awaited after the emergency pre-scan so the caller can durably record an
    emergency BEFORE the slow agents run; a failing checkpoint is logged and never blocks the workflow."""
    workflow_id = workflow_id or str(uuid.uuid4())
    state = WorkflowState(
        workflow_id=workflow_id,
        patient_id=patient_id,
        trigger_reason=trigger_reason,
        input_payload=input_payload,
        patient_state=patient_state,
    )
    _log(state, "workflow_started", {"trigger_reason": trigger_reason})

    # Independent deterministic emergency pre-scan on the RAW input. It runs
    # before any agent/LLM call and does not depend on data_intake or the
    # emergency agent succeeding. Fail-CLOSED: if the scan itself errors we
    # treat the case as a possible emergency (over-triage beats a missed stroke).
    from app.agents.emergency import collect
    try:
        prescan = detect_emergency_detailed(*collect(input_payload or {}))
        state.emergency_screen = {"source": "prescan", **prescan}
        if prescan["is_emergency"]:
            state.is_emergency = True
    except Exception as exc:
        state.emergency_screen = {"source": "prescan", "is_emergency": True, "matched": [], "error": type(exc).__name__,
                                  "note": "emergency screen crashed -> fail-closed"}
        state.is_emergency = True
    _log(state, "emergency_prescan", {k: v for k, v in state.emergency_screen.items() if k != "negated"})
    await _checkpoint(state, on_checkpoint, "prescan")

    settings = get_settings()
    await _run_agents(state, settings.agent_timeout_seconds, settings.workflow_deadline_seconds,
                      max(1, int(settings.max_agent_concurrency)))

    emergency_result = state.agent_results.get("emergency_escalation_agent")
    if emergency_result is not None:
        # OR with the independent pre-scan; an emergency agent that did not COMPLETE (failed, timed out, abstained)
        # can never clear the flag: fail closed.
        state.is_emergency = state.is_emergency or bool(emergency_result.raw_payload.get("is_emergency"))
        if str(emergency_result.status) != "completed":
            state.is_emergency = True
            emergency_result.raw_payload.setdefault("is_emergency", True)
            emergency_result.raw_payload["failed_closed"] = True
            _log(state, "emergency_agent_failed_closed", {"agent": emergency_result.agent_name,
                                                          "status": str(emergency_result.status)})
        if state.is_emergency:
            state.messages.append(AgentMessage(
                workflow_id=workflow_id, patient_id=patient_id,
                sender_agent=emergency_result.agent_name, receiver_agent="orchestrator",
                message_type=MessageType.ESCALATION, priority=Priority.CRITICAL,
                payload=emergency_result.raw_payload, confidence=1.0,
                requires_response=True,
            ))
            _log(state, "emergency_detected", emergency_result.raw_payload)

    # --- One risk category for every screen: the emergency first, then the rules. No score is changed here. ---------------
    risk_result = state.agent_results.get("risk_stratification_agent")
    state.risk = risk_classification.classify(state.is_emergency, risk_result.raw_payload if risk_result else None,
                                              bool(risk_result) and str(getattr(risk_result.status, "value", risk_result.status)) == "completed")
    _log(state, "risk_classified", {"category": state.risk["category"], "rule_category": state.risk["rule_category"]})

    # --- Consensus over TYPED, hypothesis-specific evidence ---------------------------------------
    # Only agents that attach HypothesisEvidence take part; patient-level agents (signal, longitudinal, risk,
    # medication) abstain from naming a disease, and the knowledge agent's lookups are context only. The result is
    # an UNCALIBRATED ordering, never a probability (docs/phase2/CONSENSUS_DESIGN.md).
    diagnostic = state.agent_results.get("neuro_diagnostic_agent")
    intake = state.agent_results.get("data_intake_agent")
    data_quality_q = intake.raw_payload.get("data_quality") if intake is not None and str(intake.status) == "completed" else None
    if any(r.hypothesis_evidence for r in state.agent_results.values()):
        reliability_weights = {name: a.reliability_weight for name, a in all_agents().items()}
        state.consensus = compute_evidence_consensus(
            results=list(state.agent_results.values()),
            reliability_weights=reliability_weights,
            data_quality=data_quality_q,
        )
        _log(state, "consensus_computed", {
            "top_hypothesis": state.consensus.top_hypothesis,
            "disagreement": state.consensus.disagreement,
            "action_permitted": state.consensus.action_permitted,
            "score_kind": state.consensus.score_kind, "ties": state.consensus.ties,
        })
        state.messages.append(AgentMessage(
            workflow_id=workflow_id, patient_id=patient_id,
            sender_agent="orchestrator", receiver_agent="orchestrator",
            message_type=MessageType.CONSENSUS_RESULT, priority=Priority.MEDIUM,
            payload={
                "top_hypothesis": state.consensus.top_hypothesis,
                "disagreement": state.consensus.disagreement,
                "score_kind": state.consensus.score_kind, "calibrated": False,
                "hypotheses": [h.__dict__ for h in state.consensus.hypotheses],
            },
            confidence=1 - state.consensus.disagreement,
        ))

    # --- Personalization -> Action proposals ---------------------------
    personalization = state.agent_results.get("personalization_agent")
    # Phase 3 (D12): UNKNOWN data quality (intake agent failed / abstained / returned no number) used to be replaced by 0.5, which
    # clears the 0.3 safety gate, so low-risk actions still ran autonomously on data nobody had assessed. Unknown is not
    # "adequate": fail closed (0.0 -> the gate requires human approval) and leave an audit event saying why.
    if data_quality_q is None or isinstance(data_quality_q, bool) or not isinstance(data_quality_q, (int, float)):
        data_quality = 0.0
        _log(state, "data_quality_unknown_fail_closed", {"intake_status": str(intake.status) if intake is not None else "missing"})
    else:
        data_quality = data_quality_q
    # No unique supported leader (tie / contradicted / unsupported / no evidence) -> zero confidence, so the safety
    # gate blocks autonomy rather than inheriting a number from an unrelated hypothesis.
    top_confidence = (next((h.consensus_score for h in state.consensus.hypotheses
                            if h.hypothesis == state.consensus.top_hypothesis), 0.0)
                      if state.consensus else (diagnostic.confidence if diagnostic and str(diagnostic.status) == "completed" else 0.0))
    disagreement = state.consensus.disagreement if state.consensus else 0.0

    # --- Verification, layer 1: deterministic rules (always). ---------------------------------------------------------
    progress.stage("rule_checks", "started")
    try:
        deterministic = output_verification.verify_content(state)
    except Exception as exc:  # noqa: BLE001 - a verifier crash must never pass as "verified"
        deterministic = output_verification.not_completed(type(exc).__name__)

    progress.stage("rule_checks", "completed" if deterministic.get("completed") else "failed")

    # --- Emergency escalation is built and checkpointed BEFORE the (slow, optional) model review, so it never waits
    # for it and does not depend on it. Its safety rule ignores consensus/verification inputs.
    if state.is_emergency:
        emergency_action = build_action(
            patient_id=patient_id,
            workflow_id=workflow_id,
            plan_item="emergency escalation",
            action_type="emergency_escalation",
            reason="Deterministic emergency detector matched a known red-flag phrase.",
            evidence=(state.agent_results["emergency_escalation_agent"].raw_payload.get("matched_phrases", [])
                      if "emergency_escalation_agent" in state.agent_results else state.emergency_screen.get("matched", [])),
            is_emergency=True,
            disagreement=disagreement,
            top_confidence=top_confidence,
            data_quality=data_quality,
            clinician_restricted_actions=patient_state.clinician_constraints.restricted_actions,
        )
        state.proposed_actions.insert(0, emergency_action)
        _log(state, "emergency_action_proposed", {"action_id": emergency_action.action_id})
        await _checkpoint(state, on_checkpoint, "emergency_action")

    # --- Verification, layer 2: independent AI review (consent-gated, bounded, validated; never lowers anything). ----
    progress.stage("ai_review", "started")
    ai_layer = await ai_output_verification.run(state, deterministic)
    progress.stage("ai_review", ai_layer["status"])
    state.verification = ai_output_verification.combine(deterministic, ai_layer)
    _log(state, "ai_output_verification", {"status": ai_layer["status"], "outcome": ai_layer.get("layer_outcome"),
                                           "findings": len(ai_layer["findings"]), "rejected": len(ai_layer["rejected"]),
                                           "duration_ms": ai_layer.get("duration_ms")})
    # Final gate: BLOCKED or NOT_COMPLETED (either layer, when required) -> every non-emergency action needs a human.
    if state.verification["outcome"] in ("BLOCKED", "NOT_COMPLETED"):
        top_confidence = 0.0
        _log(state, "verification_failed_closed", {"outcome": state.verification["outcome"],
                                                   "blocking": [c["check"] for c in state.verification.get("blocking", [])],
                                                   "model_review": ai_layer["status"]})

    if personalization:
        plan_items = personalization.raw_payload.get("monitoring_plan", [])
        reasons = personalization.raw_payload.get("personalization_reasons", [])
        for item in plan_items:
            action = build_action(
                patient_id=patient_id,
                workflow_id=workflow_id,
                plan_item=item,
                reason=f"{item} (basis: {'; '.join(reasons) if reasons else 'routine personalized monitoring'})",
                evidence=[m.description for r in state.agent_results.values() for m in r.evidence][:5],
                is_emergency=state.is_emergency,
                disagreement=disagreement,
                top_confidence=top_confidence,
                data_quality=data_quality,
                clinician_restricted_actions=patient_state.clinician_constraints.restricted_actions,
            )
            state.proposed_actions.append(action)
            _log(state, "action_proposed", {"action_type": action.action_type, "status": action.status})


    if deterministic.get("completed"):
        try:
            deterministic = output_verification.verify_emergency(state, deterministic)
        except Exception as exc:  # noqa: BLE001
            deterministic = output_verification.not_completed(type(exc).__name__)
    state.verification = ai_output_verification.combine(deterministic, ai_layer)
    _log(state, "output_verification", {"outcome": state.verification.get("outcome"),
                                        "method": state.verification.get("method"),
                                        "checks": [c["check"] for c in state.verification.get("checks", [])]})

    # --- Fixed templates when the AI review did not complete (owner decision 2, 22 Dec 2026). After the escalation has been
    # recorded, before anything is stored or returned. The gate decisions above are not touched.
    # Final AI explanation: only over a review that completed without blocking; every sentence is checked by rules.
    state.verification["recovery"] = ai_recovery.collect(state, state.verification)
    synthesis = None
    if safe_presentation.model_text_allowed(state.verification):
        progress.stage("explanation", "started")
        synthesis = await ai_synthesis.run(state, state.verification)
        progress.stage("explanation", synthesis["status"])
        _log(state, "ai_synthesis", {"status": synthesis["status"], "removed": [x["fault"] for x in synthesis["removed"]],
                                     "duration_ms": synthesis["duration_ms"]})
    else:
        progress.stage("explanation", "fixed_text")
    state.verification["synthesis"] = {k: v for k, v in (synthesis or {"status": "not_run"}).items() if k not in ("sections", "sources")}
    presentation, withheld = safe_presentation.apply(state, state.verification, synthesis)
    if withheld:
        try:                                    # wording corrections must refer to the text that is now shown
            fresh = output_verification.verify_content(state)["corrected_summaries"]
        except Exception:  # noqa: BLE001
            fresh = {}
        state.verification["corrected_summaries"] = fresh
        for key in ("checks", "blocking"):      # keep every finding, but not the withheld sentence itself
            state.verification[key] = [{**{k: v for k, v in c.items() if k != "sentence"}, "text_withheld": True}
                                       if c.get("agent") in withheld and "sentence" in c else c
                                       for c in state.verification.get(key, [])]
    state.verification["presentation"] = presentation
    state.verification["model_text_withheld"] = withheld
    _log(state, "presentation", {"kind": presentation["kind"] if presentation else "reviewed_text",
                                 "reason": ai_layer["status"], "model_text_withheld": withheld})

    state.degraded = bool(state.failed_agents) or state.deadline_exceeded
    state.status = "completed"  # kept for DB/API compatibility; use `degraded` / `failed_agents` for run health
    state.completed_at = datetime.now(timezone.utc).isoformat()
    _log(state, "workflow_completed", {"num_actions": len(state.proposed_actions),
                                      "degraded": state.degraded, "failed_agents": state.failed_agents,
                                      "timed_out_agents": state.timed_out_agents,
                                      "deadline_exceeded": state.deadline_exceeded})
    return state


def _external_summary(events: list[dict]) -> dict[str, Any]:
    red: dict[str, int] = {}
    reasons: dict[str, int] = {}
    for e in events:
        for k, v in e.get("redactions", {}).items():
            red[k] = red.get(k, 0) + v
        if not e["allowed"]:
            reasons[e["reason"]] = reasons.get(e["reason"], 0) + 1
    return {"calls_attempted": len(events), "calls_allowed": sum(1 for e in events if e["allowed"]),
            "calls_blocked": sum(1 for e in events if not e["allowed"]), "blocked_reasons": reasons,
            "redactions": red, "mode": privacy.decide("generate").mode}


async def run_workflow(
    *,
    patient_id: str,
    trigger_reason: str,
    input_payload: dict[str, Any],
    patient_state: PatientState,
    workflow_id: str | None = None,
    on_checkpoint: Callable[[WorkflowState, str], Awaitable[None]] | None = None,
    consent_probe: Callable[[], bool] | None = None,
) -> WorkflowState:
    """Runs the workflow inside a privacy scope derived from the patient's recorded consent; every external model
    call made by any agent is authorised/redacted by app/core/privacy.py and summarised (counts only) in the audit trail.
    `consent_probe` re-reads the consent from the record immediately before consent-requiring external calls."""
    with privacy.processing_scope(purpose="workflow", consent=patient_state.external_ai_consent,
                                  identifiers=patient_state.redaction_identifiers, consent_probe=consent_probe) as pctx:
        state = await _run_workflow(patient_id=patient_id, trigger_reason=trigger_reason, input_payload=input_payload,
                                    patient_state=patient_state, workflow_id=workflow_id, on_checkpoint=on_checkpoint)
        _log(state, "external_processing_summary", _external_summary(pctx.events))
        return state


# ---------------------------------------------------------------- research review (SYNTHETIC models) -------------
# Not part of a workflow. A clinician asks for it, it is computed, shown and dropped. It reads what the rules
# recorded and never writes: no finding, consensus, risk, action or notification can come from here.
_URGENT_BUCKETS = ("high", "critical", "emergency")


def research_review(patient_state: PatientState, observations: list[dict] | None,
                    recorded: dict | None = None) -> dict:
    """Asks the diagnosis and monitoring agents for their research views and puts them beside the recorded risk.
    `recorded` is {"is_emergency": bool|None, "risk_bucket": str|None} from the latest real assessment."""
    diagnosis = get_agent("neuro_diagnostic_agent").research_view(patient_state, observations)
    series = get_agent("longitudinal_agent").research_view(patient_state)
    raised, silent = [], 0
    for metric, entry in ((series or {}).get("metrics") or {}).items():
        if entry.get("status") == "abstained":
            silent += 1
            continue
        for task, result in entry.items():
            if result.get("status") != "predicted":
                silent += 1
            elif result.get("flagged") or result.get("course") == "worsening":
                raised.append({"metric": metric, "model": result["model"]["task"],
                               "what": "getting worse" if result.get("course") == "worsening" else task})
    if (diagnosis or {}).get("status") != "predicted":
        silent += 1

    recorded = recorded or {}
    urgent = bool(recorded.get("is_emergency")) or str(recorded.get("risk_bucket") or "").lower() in _URGENT_BUCKETS
    if raised:
        statement = "Research models point at something to look at. That is a reason to check, not a finding."
    else:
        statement = "Research models raised nothing. This is not reassurance: it does not mean nothing is wrong."
    if urgent:
        statement += " The recorded urgent or high risk stands."
    return {"agent": "orchestrator", "authority": "none: cannot set, lower or clear any risk, alert or action",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "recorded_assessment": {"is_emergency": recorded.get("is_emergency"),
                                    "risk_bucket": recorded.get("risk_bucket")},
            "research_review_suggested": bool(raised), "raised": raised, "no_answer_count": silent,
            "statement": statement, "diagnosis": diagnosis, "series": series}
