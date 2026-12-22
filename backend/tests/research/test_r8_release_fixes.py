"""Release-candidate fixes (22 Dec 2026, afternoon): numerical integrity, consent re-check at send time, one-shot
model calls that cannot outlive their deadline. Fictional data; no network."""
import asyncio
import math
import threading
import time
from types import SimpleNamespace

import pytest
from hypothesis import given, settings as hsettings, strategies as st

import app.ai.gemini_service as gs
import app.rag.knowledge_retriever as kr
from app.agents.risk import RiskStratificationAgent
from app.core import privacy
from app.core.config import get_settings
from app.core.consensus import compute_evidence_consensus
from app.core.evidence import Direction, EvidenceType, HypothesisEvidence
from app.schemas.agent import AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import AdherenceState, MedicationState, PatientState
from app.services import ai_output_verification as av

FLOATS = st.floats(allow_nan=True, allow_infinity=True)


# ============================================================================================ similarity / gate
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), None, "x"])
def test_non_finite_similarity_never_reaches_the_gate(bad):
    assert kr.legacy_gate_value(bad) == 0.0


@given(FLOATS)
@hsettings(max_examples=400, deadline=None)
def test_gate_value_is_always_a_finite_number_in_range(x):
    v = kr.legacy_gate_value(x)
    assert math.isfinite(v) and 0.0 <= v <= 0.75


def test_nan_candidate_is_rejected_not_ranked(monkeypatch):
    kb = kr.get_knowledge_base()
    did = next(d["disease_id"] for d in kb.diseases if "tremor" in kb.symptom_terms(d["disease_id"]))
    rows = [{"disease_id": did, "preferred_name": kb.get(did)["preferred_name"], "icd10_codes": [], "red_flags": [],
             "source_urls": [], "retrieval_score": float("nan"), "retrieval_method": "semantic_embedding"}]
    monkeypatch.setattr(kr, "_semantic_search_sync", lambda q, k: rows)
    out = asyncio.run(kr.match_symptom_profile(["tremor"], [], 5))
    assert out["candidates"] == [] and "invalid similarity" in out["unsupported_candidates"][0]["rejected_reason"]


# ============================================================================================ consensus
def _res(agent, s, group):
    return AgentResult(agent_name=agent, task_id="t", status=AgentStatus.COMPLETED, hypothesis_evidence=[
        HypothesisEvidence(source_agent=agent, hypothesis="H", evidence_type=EvidenceType.DIAGNOSTIC,
                           direction=Direction.SUPPORTS, strength=s, independence_group=group)])


@pytest.mark.parametrize("w", [0.0, -1.0, float("nan"), float("inf")])
def test_zero_or_invalid_weight_source_is_not_corroboration(w):
    out = compute_evidence_consensus([_res("a", 0.8, "g1"), _res("b", 0.8, "g2")], {"a": w, "b": 0.8})
    assert out.independent_sources_for_leader == 1 and out.action_permitted is False


@given(st.lists(st.tuples(FLOATS, FLOATS), min_size=1, max_size=6))
@hsettings(max_examples=300, deadline=None)
def test_consensus_outputs_are_finite_and_bounded(items):
    results = [_res(f"a{i}", s, f"g{i}") for i, (s, _) in enumerate(items)]
    weights = {f"a{i}": w for i, (_, w) in enumerate(items)}
    out = compute_evidence_consensus(results, weights)
    assert 0.0 <= out.disagreement <= 1.0 and math.isfinite(out.disagreement)
    for h in out.hypotheses:
        assert 0.0 <= h.consensus_score <= 1.0 and math.isfinite(h.consensus_score)
    if out.action_permitted:
        assert out.independent_sources_for_leader >= 2


# ============================================================================================ risk inputs
def _risk(state):
    async def none(*a, **k):
        return None
    import app.agents.risk as rk
    rk._explain_risk_with_gemini = none
    t = AgentTask(workflow_id="w", patient_id="p", agent_name="risk_stratification_agent", reason="t",
                  input_payload={"upstream_results": {}})
    return asyncio.run(RiskStratificationAgent().execute(t, state))


@pytest.mark.parametrize("adh", [float("nan"), float("inf"), -0.2, 1.7])
def test_out_of_domain_adherence_is_missing_not_a_value(adh):
    r = _risk(PatientState(patient_id="p", medication_state=MedicationState(adherence_pct_30d=adh)))
    assert r.raw_payload["heuristic_scores"]["seizure_risk"] == 0.0
    assert "adherence_pct_30d" in r.raw_payload["invalid_inputs"] and r.confidence == 0.0
    assert r.raw_payload["insufficient_information"] is True


def test_negative_missed_checkins_are_ignored():
    r = _risk(PatientState(patient_id="p", adherence_state=AdherenceState(missed_checkins_7d=-3)))
    assert "missed_checkins_7d" in r.raw_payload["invalid_inputs"]


@pytest.mark.parametrize("adh,expected", [(0.79, 0.35), (0.8, 0.0), (0.0, 0.35), (1.0, 0.0)])
def test_valid_adherence_boundaries_unchanged(adh, expected):
    r = _risk(PatientState(patient_id="p", medication_state=MedicationState(adherence_pct_30d=adh)))
    assert r.raw_payload["heuristic_scores"]["seizure_risk"] == expected and r.raw_payload["invalid_inputs"] == []


# ============================================================================================ consent re-check at send time
@pytest.fixture
def policy(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "external_processing_mode", "redacted")
    monkeypatch.setattr(s, "require_patient_consent", False)        # production setting
    monkeypatch.setattr(s, "gemini_api_key", "test-key-not-real")
    return s


def _net(monkeypatch, sent, text='{"suggested_status": "PASS", "findings": [], "proposed_corrections": [], "limitations": []}'):
    def fake(model, contents, config):
        sent.append({"t": time.monotonic(), "config": config})
        return SimpleNamespace(text=text, model_version="fake", usage_metadata=None)
    monkeypatch.setattr(gs, "_call_gemini_once", fake)


def test_consent_is_reread_immediately_before_sending(policy, monkeypatch):
    sent, reads = [], []

    def probe():
        reads.append(time.monotonic())
        return True
    _net(monkeypatch, sent)
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=probe):
        gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True)
    assert len(reads) == 1 and len(sent) == 1 and reads[0] <= sent[0]["t"]


def test_revoked_consent_stops_the_send(policy, monkeypatch):
    sent = []
    _net(monkeypatch, sent)
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=lambda: False) as ctx:
        with pytest.raises(gs.ExternalProcessingBlockedError, match="consent_revoked"):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True)
        assert ctx.consent is False
    assert sent == []


def test_unreadable_consent_stops_the_send(policy, monkeypatch):
    sent = []
    _net(monkeypatch, sent)

    def broken():
        raise RuntimeError("db down")
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=broken):
        with pytest.raises(gs.ExternalProcessingBlockedError, match="recheck_failed"):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True)
    assert sent == []


def test_consent_required_call_refused_without_patient_consent_even_if_global_policy_allows(policy, monkeypatch):
    sent = []
    _net(monkeypatch, sent)
    with privacy.processing_scope(purpose="t", consent=False):
        with pytest.raises(gs.ExternalProcessingBlockedError, match="patient_consent_not_recorded"):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True)
    assert sent == []


def test_revocation_during_a_workflow_stops_the_ai_verifier(policy, monkeypatch):
    from app.orchestrator.orchestrator import run_workflow
    sent = []
    _net(monkeypatch, sent)
    for mod, fn in (("app.agents.diagnostic", "_explain_diagnosis_with_gemini"), ("app.agents.risk", "_explain_risk_with_gemini"),
                    ("app.agents.medication", "_explain_medication_safety_with_gemini"),
                    ("app.agents.data_intake", "_explain_intake_with_gemini"), ("app.agents.knowledge", "_explain_evidence_with_gemini"),
                    ("app.agents.longitudinal", "_explain_trends_with_gemini"),
                    ("app.agents.signal_analysis", "_explain_signal_findings_with_gemini"),
                    ("app.agents.personalization", "_explain_personalization_with_gemini")):
        async def none(*a, **k):
            return None
        monkeypatch.setattr(f"{mod}.{fn}", none)
    monkeypatch.setattr(kr, "_semantic_search_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("off")))
    record = {"consent": True}
    st_ = asyncio.run(_revoke_then_run(run_workflow, record))
    assert sent == [] and st_.verification["ai"]["status"] == "skipped_consent_revoked"
    assert st_.verification["method"] == "deterministic_only" and st_.verification["model_required"] is False


def _revoke_then_run(run_workflow, record):
    async def go():
        # consent was true when the run started; the patient revokes it while the agents are running
        record["consent"] = False
        return await run_workflow(
            patient_id="p", trigger_reason="t", consent_probe=lambda: record["consent"],
            patient_state=PatientState(patient_id="p", external_ai_consent=True),
            input_payload={"symptoms": [{"name": "patient-reported symptoms (verbatim)", "free_text": "My left hand shakes."}]})
    return go()


# ============================================================================================ one-shot, cancellable calls
def test_a_transient_error_is_retried_at_most_once_and_only_when_allowed(policy, monkeypatch):
    """Default: one request. transient_retries=1 (verifier, recovery, explanation): one more, only with time left, only while
    the call is still wanted, and only if permission is still there. The live service answers 503 often enough to need it."""
    calls = []

    def flaky(model, contents, config):
        calls.append(1)
        raise ConnectionError("reset")
    monkeypatch.setattr(gs, "_call_gemini_once", flaky)
    with privacy.processing_scope(purpose="t", consent=True):
        with pytest.raises(gs.GeminiServiceError):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True, timeout_s=5)
        assert calls == [1]
        with pytest.raises(gs.GeminiServiceError):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True, timeout_s=8, transient_retries=1)
        assert len(calls) == 3
    calls.clear()
    allowed = iter([True, True, False, False, False])
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=lambda: next(allowed) if not calls else False):
        with pytest.raises(gs.ExternalProcessingBlockedError):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True, timeout_s=8, transient_retries=1)
    assert calls == [1]                          # permission withdrawn after the first request: no retry


def test_per_request_timeout_matches_the_deadline(policy, monkeypatch):
    sent = []
    _net(monkeypatch, sent)
    with privacy.processing_scope(purpose="t", consent=True):
        gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True, timeout_s=7.5)
    assert sent[0]["config"]["http_options"].timeout == 11_000      # the service refuses deadlines under 10 s; the caller stops waiting at 7.5 s itself


def test_cancelled_call_sends_nothing(policy, monkeypatch):
    sent = []
    _net(monkeypatch, sent)
    ev = threading.Event()
    ev.set()
    with privacy.processing_scope(purpose="t", consent=True):
        with pytest.raises(gs.CallCancelledError):
            gs.generate_json_with_meta("hello", av.ModelVerification, require_consent=True, cancel_event=ev)
    assert sent == []


def test_timed_out_verifier_worker_cannot_send_later_or_change_the_result(policy, monkeypatch):
    """A worker that only gets to the send after the deadline (e.g. the thread pool was busy) sends nothing."""
    sent = []
    _net(monkeypatch, sent)
    monkeypatch.setattr(policy, "ai_verifier_timeout_s", 0.2)
    real = av._call_model

    def slow_start(prompt, **kw):
        time.sleep(0.6)                        # starts sending only after the caller has given up
        return real(prompt, **kw)
    monkeypatch.setattr(av, "_call_model", slow_start)
    st_ = PatientState(patient_id="p", external_ai_consent=True)
    state = SimpleNamespace(patient_state=st_, agent_results={}, consensus=None, input_payload={"symptoms": []},
                            is_emergency=False, emergency_screen={}, proposed_actions=[], failed_agents=[])

    async def go():
        with privacy.processing_scope(purpose="workflow", consent=True):
            out = await av.run(state, {"checks": []})
        await asyncio.sleep(0.8)               # give the abandoned worker time to reach the send
        return out
    out = asyncio.run(go())
    assert out["status"] == "failed_timeout" and sent == []


# ============================================================================================ holdout-found defects
from app.services import clinical_rules  # noqa: E402
from app.services import clinical_text  # noqa: E402


@pytest.mark.parametrize("text", [
    "ive got a fever of 40, my neck is too stiff to bend and the light hurts my eyes",
    "temperature of 39.5 and I can't bend my neck", "fever and stiff neck",
])
def test_meningitis_wording_found_by_the_independent_holdout_escalates(text):
    assert clinical_rules.detect_emergency([text])[0] is True


@pytest.mark.parametrize("text", ["No fever. My neck is a bit stiff from sleeping badly.", "temperature of 37 and stiff neck",
                                  "neck is stiff, no fever at all"])
def test_meningitis_rule_does_not_fire_without_a_fever(text):
    assert clinical_rules.detect_emergency([text])[0] is False


@pytest.mark.parametrize("text,status", [("My sister has jerky movements she can't control.", "other"),
                                         ("My mother had seizures.", "other"), ("I have jerky movements.", "unknown")])
def test_someone_elses_symptom_clause(text, status):
    assert clinical_text.clauses(text)[0].status == status


# ============================================================================================ medicine mentions (reader path)
from app.services.symptom_extraction import mentioned_medicines  # noqa: E402


@pytest.mark.parametrize("text,found", [
    ("My hands shake and I take levetiracetam and ibuprofen.", ["levetiracetam", "ibuprofen"]),
    ("I don't take aspirin. My head hurts.", []), ("My mum takes donepezil.", []),
    ("What if I need sumatriptan?", []), ("I stopped taking topiramate last year.", ["topiramate"]),
    ("My hands shake and I take Sinemet.", ["sinemet"]),
])
def test_built_in_reader_notices_medicine_names_for_reconciliation(text, found):
    assert mentioned_medicines(text) == found


# ============================================================================================ redaction (privacy audit)
from app.core.privacy import redact_text  # noqa: E402


@pytest.mark.parametrize("text,leak", [
    ("call +44 7700 900123.", "7700"), ("Aadhaar 1234 5678 9012", "5678"),
    ("I live at 14 Baker Street, London NW1 6XE.", "Baker Street"), ("Bangalore 560037.", "560037"),
])
def test_spaced_numbers_addresses_and_postcodes_are_masked(text, leak):
    out, counts = redact_text(text)
    assert leak not in out and counts


@pytest.mark.parametrize("text", ["temperature 39.5 and 200 mg twice a day for 3 weeks", "BP 120/80, pulse 72",
                                  "seizures 3 times a day, 10 minutes each", "born 1990 and diagnosed 2015"])
def test_clinical_numbers_are_not_masked(text):
    assert redact_text(text) == (text, {})


def test_known_limit_other_peoples_names_are_not_masked():
    # Pattern redaction cannot recognise arbitrary names: documented in PRIVACY_AND_CONSENT_AUDIT.md.
    assert "John Smith" in redact_text("My neighbour John Smith noticed my hand shakes.")[0]
