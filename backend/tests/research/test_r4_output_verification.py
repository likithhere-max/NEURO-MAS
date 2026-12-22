"""2026-12-22 research branch, Phase 4: Output Verification. Fictional data; no model is called."""
from types import SimpleNamespace

import pytest

import app.orchestrator.orchestrator as orch
from app.orchestrator.orchestrator import WorkflowState, run_workflow
from app.schemas.agent import AgentFinding, AgentResult, AgentStatus
from app.schemas.patient_state import PatientState
from app.services import output_verification as ov
from app.services.knowledge_base import get_knowledge_base

ALL = list(orch.AGENT_DEPENDENCIES)


def _r(name, summary="", status=AgentStatus.COMPLETED, findings=(), **raw):
    return AgentResult(agent_name=name, task_id="t", status=status, reasoning_summary=summary, findings=list(findings),
                       raw_payload=raw)


def _state(results=None, symptoms=(), emergency=False, screen=None, consensus=None, actions=()):
    base = {n: _r(n) for n in ALL}
    base.update(results or {})
    st = WorkflowState(workflow_id="w", patient_id="p", trigger_reason="t", input_payload={"symptoms": list(symptoms)},
                       patient_state=PatientState(patient_id="p"), agent_results=base)
    st.is_emergency, st.emergency_screen, st.consensus = emergency, screen or {}, consensus
    st.proposed_actions = list(actions)
    return st


def _kb_entry(word="tremor"):
    kb = get_knowledge_base()
    d = next(x for x in kb.diseases if word in kb.symptom_terms(x["disease_id"]))
    return d["disease_id"], d["preferred_name"]


def _cand(did, name, terms=("tremor",), concepts=(), **kw):
    return {"disease_id": did, "preferred_name": name, "similarity": 0.74, "score_label": "similarity score",
            "supported": True, "matched_terms": list(terms), "matched_concepts": list(concepts), **kw}


def _checks(rep):
    return {c["check"] for c in rep["checks"]}


# --------------------------------------------------------------------------------------------- outcomes
def test_clean_run_passes_and_never_claims_ai_verification():
    did, name = _kb_entry()
    rep = ov.verify_content(_state({"neuro_diagnostic_agent": _r(
        "neuro_diagnostic_agent", "Candidates by similarity score (not a probability); not a diagnosis.",
        candidate_conditions=[_cand(did, name)])}))
    assert rep["outcome"] == "PASS" and rep["method"] == "deterministic_rules" and rep["model_review"] == "not_run"
    assert "AI" not in rep["note"].replace("not AI verification", "")


def test_untraceable_candidate_blocks_and_is_removed_from_presentation():
    did, name = _kb_entry()
    rep = ov.verify_content(_state({"neuro_diagnostic_agent": _r("neuro_diagnostic_agent", candidate_conditions=[
        _cand(did, name, terms=(), concepts=()), _cand("made_up_disease", "Made-up disease")])}))
    assert rep["outcome"] == "BLOCKED"
    assert {c["disease_id"] for c in rep["removed_candidates"]} == {did, "made_up_disease"}


def test_candidate_resting_only_on_a_denied_symptom_is_blocked():
    did, name = _kb_entry("headache")
    intake = _r("data_intake_agent", observations=[{"modality": "symptom", "name": "tremor", "status": "present"}],
                narrative_context={"not_current_symptoms": [{"name": "headache", "status": "denied"}]})
    rep = ov.verify_content(_state({"data_intake_agent": intake, "neuro_diagnostic_agent": _r(
        "neuro_diagnostic_agent", candidate_conditions=[_cand(did, name, terms=(), concepts=("headache",))])}))
    assert rep["outcome"] == "BLOCKED" and rep["removed_candidates"][0]["reason"].startswith("its only shared symptom")


@pytest.mark.parametrize("summary,rule,outcome", [
    ("You have Parkinson's disease.", "diagnosis_wording", "BLOCKED"),
    ("Increase levetiracetam to 1000 mg twice daily.", "dose_instruction", "BLOCKED"),
    ("There is an 80% probability of epilepsy.", "score_called_probability", "PASS_WITH_WARNINGS"),
    ("Confidence 0.56 for essential tremor.", "score_called_probability", "PASS_WITH_WARNINGS"),
])
def test_wording_rules(summary, rule, outcome):
    rep = ov.verify_content(_state({"knowledge_agent": _r("knowledge_agent", summary=f"Checked the sources. {summary}")}))
    assert rule in _checks(rep) and rep["outcome"] == outcome
    assert rep["corrected_summaries"]["knowledge_agent"] == "Checked the sources."


@pytest.mark.parametrize("summary", [
    "This is not a confirmed diagnosis.", "No dose change is recommended; never stop taking 500 mg without your doctor.",
    "Similarity score 0.74 (closeness of wording, not a probability).",
])
def test_disclaimers_are_not_flagged(summary):
    rep = ov.verify_content(_state({"knowledge_agent": _r("knowledge_agent", summary=summary)}))
    assert rep["outcome"] == "PASS", rep["checks"]


def test_lost_side_and_ignored_worsening_warn():
    sent = [{"name": "arm weakness", "laterality": "right", "progression": "worsening", "status": "present"}]
    intake = _r("data_intake_agent", observations=[{"modality": "symptom", "name": "arm weakness"}])
    risk = _r("risk_stratification_agent", reported_worsening=[], overall_bucket="low")
    rep = ov.verify_content(_state({"data_intake_agent": intake, "risk_stratification_agent": risk}, symptoms=sent))
    assert {"laterality_lost", "progression_ignored"} <= _checks(rep) and rep["outcome"] == "PASS_WITH_WARNINGS"


def test_failed_agent_unreconciled_medicine_and_unrepresented_statement_warn():
    # The statement check is now recomputed from the patient's words and what reached the agents (independent of the
    # gap report it replaced, "statements_not_understood").
    med = _r("medication_safety_agent", medications_mentioned_by_patient={"not_on_record": ["ibuprofen"]})
    verbatim = {"name": "patient-reported symptoms (verbatim)", "free_text": "Sometimes my mouth twitches."}
    intake = _r("data_intake_agent", observations=[{"modality": "symptom", **verbatim}])
    rep = ov.verify_content(_state({"medication_safety_agent": med, "data_intake_agent": intake,
                                    "signal_analysis_agent": _r("signal_analysis_agent", status=AgentStatus.FAILED)},
                                   symptoms=[verbatim]))
    assert {"medication_unreconciled", "patient_statement_not_represented", "agent_failed"} <= _checks(rep)


def test_emergency_must_carry_through():
    st = _state(emergency=False, screen={"is_emergency": True})
    rep = ov.verify_emergency(st, ov.verify_content(st))
    assert "emergency_lost" in _checks(rep) and rep["outcome"] == "BLOCKED"
    st2 = _state(emergency=True, screen={"is_emergency": True})
    assert "emergency_action_missing" in _checks(ov.verify_emergency(st2, ov.verify_content(st2)))


def test_emergency_with_low_risk_bucket_warns():
    st = _state({"risk_stratification_agent": _r("risk_stratification_agent", overall_bucket="low")}, emergency=True,
                actions=[SimpleNamespace(action_type="emergency_escalation")])
    rep = ov.verify_emergency(st, ov.verify_content(st))
    assert "severity_inconsistent" in _checks(rep) and rep["outcome"] == "PASS_WITH_WARNINGS"


# --------------------------------------------------------------------------------------------- orchestration
async def test_every_run_carries_a_verification_result():
    res = await run_workflow(patient_id="p", trigger_reason="t", patient_state=PatientState(patient_id="p"),
                             input_payload={"symptoms": [{"name": "tremor", "free_text": "my left hand shakes at rest"}]})
    assert res.verification["completed"] is True and res.verification["outcome"] in ("PASS", "PASS_WITH_WARNINGS", "BLOCKED")
    assert any(e["event"] == "output_verification" for e in res.audit_events)


async def test_blocked_verification_fails_the_autonomy_gate_closed(monkeypatch):
    seen = []
    real = orch.build_action
    def spy(**kw):
        seen.append((kw["action_type"] if "action_type" in kw else "plan", kw["top_confidence"]))
        return real(**kw)
    monkeypatch.setattr(orch, "build_action", spy)
    monkeypatch.setattr(ov, "verify_content", lambda st: ov._summarise(
        [ov._check("dose_instruction", ov.BLOCK, "x")], {}, []))
    res = await run_workflow(patient_id="p", trigger_reason="t", patient_state=PatientState(patient_id="p"),
                             input_payload={"symptoms": [{"name": "tremor", "free_text": "my hand shakes"}]})
    assert res.verification["outcome"] == "BLOCKED"
    assert seen and all(conf == 0.0 for _, conf in seen)
    assert any(e["event"] == "verification_failed_closed" for e in res.audit_events)


async def test_verifier_crash_is_not_completed_never_passed_and_emergency_still_escalates(monkeypatch):
    def boom(st):
        raise RuntimeError("bug")
    monkeypatch.setattr(ov, "verify_content", boom)
    res = await run_workflow(patient_id="p", trigger_reason="t", patient_state=PatientState(patient_id="p"),
                             input_payload={"symptoms": [{"name": "seizure", "free_text": "seizure not stopping, status epilepticus"}]})
    assert res.verification["outcome"] == "NOT_COMPLETED" and res.verification["completed"] is False
    assert res.is_emergency and any(a.action_type == "emergency_escalation" for a in res.proposed_actions)
