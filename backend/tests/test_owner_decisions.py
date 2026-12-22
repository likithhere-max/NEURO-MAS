"""Owner decisions of 22 Dec 2026.
1. Every patient-data AI call needs the patient's own explicit consent, re-read immediately before each request.
2. When AI verification does not complete, for any reason, fixed templates replace model-written text.
The provider's SDK functions are replaced; nothing leaves the machine. All people are fictional."""
import asyncio
import importlib
import json
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

import app.api.routes.patients as patient_routes
from app.ai import gemini_service as gs
from app.core import consent, privacy
from app.core.config import Settings, get_settings
from app.main import app
from app.orchestrator import orchestrator
from app.orchestrator.orchestrator import run_workflow
from app.schemas.patient_state import PatientState
from app.services import ai_output_verification as av, chat_assistant, gap_recognition, output_verification as ov, safe_presentation as sp
from app.services.auth import get_current_user
from app.services.repository import build_persist_payload

REAL_CALL = gs._call_gemini            # before the shared fixture replaces it
GIVEN = {"user_id": "u", "external_ai_consent": True, "external_ai_consent_by": "u", "external_ai_consent_at": "2026-12-22T10:00:00+00:00"}
MARK = "MODELTEXT"


# ================================================================================ decision 1: what counts as consent
@pytest.mark.parametrize("change,counts,reason", [
    ({}, True, "granted"),
    ({"external_ai_consent": False}, False, "not_given"),
    ({"external_ai_consent": None}, False, "not_given"),
    ({"external_ai_consent": "true"}, False, "not_given"),
    ({"external_ai_consent": 1}, False, "not_given"),
    ({"external_ai_consent_by": None}, False, "record_incomplete"),
    ({"external_ai_consent_at": None}, False, "record_incomplete"),
    ({"external_ai_consent_at": "yesterday"}, False, "record_incomplete"),
    ({"external_ai_consent_by": "clinician"}, False, "not_recorded_by_the_patient"),
    ({"user_id": None, "external_ai_consent_by": "clinician"}, True, "granted")])
def test_which_records_count(change, counts, reason):
    assert consent.evaluate({**GIVEN, **change}) == (counts, reason)


def test_missing_row_or_columns_is_no():
    assert not consent.granted(None) and not consent.granted({}) and not consent.granted({"id": "p", "full_name": "x"})


def test_consent_under_an_earlier_wording_is_asked_again(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_consent_valid_from", "2026-12-23T00:00:00+05:30")
    assert consent.evaluate(GIVEN) == (False, "given_under_earlier_wording")
    assert consent.granted({**GIVEN, "external_ai_consent_at": "2026-12-23T10:00:00+05:30"})
    monkeypatch.setattr(s, "ai_consent_valid_from", "not a date")
    assert not consent.granted(GIVEN)


def test_settings_refuse_unsafe_combinations():
    s = Settings(_env_file=None)
    assert s.require_patient_consent and s.symptom_reader_fallback
    with pytest.raises(ValidationError, match="SYMPTOM_READER_FALLBACK"):
        Settings(_env_file=None, require_patient_consent=True, symptom_reader_fallback=False)
    with pytest.raises(ValidationError, match="AI_CONSENT_VALID_FROM"):
        Settings(_env_file=None, ai_consent_valid_from="tomorrow")
    prod = dict(environment="production", supabase_url="https://x.supabase.co", supabase_publishable_key="p", supabase_secret_key="s",
                cors_origins=["https://site.netlify.app"], frontend_url="https://site.netlify.app")
    assert Settings(_env_file=None, **prod).require_patient_consent
    with pytest.raises(ValidationError, match="PROTOTYPE_FICTIONAL_DATA_ONLY"):
        Settings(_env_file=None, **prod, require_patient_consent=False)
    # the later owner decision: a college prototype with invented patients may run AI by default, and has to say so
    assert not Settings(_env_file=None, **prod, require_patient_consent=False, prototype_fictional_data_only=True).require_patient_consent


# ================================================================================ decision 1: the six calls
def _agent_narratives():
    one = [{"preferred_name": "Migraine", "similarity": 0.5, "matched_terms": ["headache"]}]
    return {
        "data_intake": ("_explain_intake_with_gemini", dict(observation_count=1, present_count=1, expected_total=5, missing=[], urgency="low", data_quality=0.2)),
        "diagnostic": ("_explain_diagnosis_with_gemini", dict(candidates=one, red_flags=[])),
        "risk": ("_explain_risk_with_gemini", None), "knowledge": ("_explain_evidence_with_gemini", None),
        "medication": ("_explain_medication_safety_with_gemini", None), "longitudinal": ("_explain_trends_with_gemini", None),
        "signal_analysis": ("_explain_signal_findings_with_gemini", None), "personalization": ("_explain_personalization_with_gemini", None)}


POSITIONAL = {"risk": ({"fall_risk": 0.1}, "low"), "medication": (1, [], [], None, []), "signal_analysis": ([], []),
              "knowledge": ([{"condition": "Migraine", "definition": "d", "source_count": 1, "last_verified": None}],),
              "longitudinal": ([],), "personalization": (["plan"], [], [])}


def _narrative(mod):
    fn, kw = _agent_narratives()[mod]
    f = getattr(importlib.import_module(f"app.agents.{mod}"), fn)
    return lambda: f(**kw) if kw is not None else f(*POSITIONAL[mod])


async def _extract():
    from app.schemas.symptom_assessment import SymptomAssessmentIn
    from app.services.symptom_extraction import extract_symptom_profile
    return await extract_symptom_profile(SymptomAssessmentIn(free_text="my hand shakes"))


async def _embed():
    from app.rag.knowledge_retriever import _semantic_search_sync
    return await asyncio.to_thread(_semantic_search_sync, "my hand shakes", 5)


CHAT = {"has_assessment": True, "model_text_allowed": True, "ai_review_status": "completed", "patient": {}, "is_emergency": False,
        "reported_symptoms": ["tremor"], "risk_overall_bucket": "medium",
        "diagnostic_candidates": [{"name": "Essential tremor", "similarity_score": 0.5, "matched_terms": ["tremor"]}]}


async def _chat():
    return await chat_assistant.answer_patient_question(question="What does it show?", context=CHAT, history=[])


SIX = {"1 symptom extraction": _extract, "2 search embedding": _embed, "4 chat": _chat,
       "5 gap recognition": lambda: asyncio.to_thread(gap_recognition._call_model, ["my hand shakes"], cancel_event=None, timeout_s=1),
       "6 output verification": lambda: asyncio.to_thread(av._call_model, "text"),
       **{f"3 agent summary: {m}": _narrative(m) for m in _agent_narratives()}}


@pytest.fixture
def network(monkeypatch):
    sent = []

    def record(*a, **k):
        sent.append(a)
        raise RuntimeError("test: network replaced")
    for f in ("_call_gemini", "_call_gemini_once", "_call_embed"):
        monkeypatch.setattr(gs, f, record)
    return sent


def _unreadable():
    raise RuntimeError("database down")


@pytest.mark.parametrize("name", SIX)
@pytest.mark.parametrize("consented,probe,sends", [
    (True, lambda: True, True), (True, lambda: False, False), (True, _unreadable, False), (False, lambda: False, False),
    (False, lambda: True, False)], ids=["given", "withdrawn", "unreadable", "never_given", "given_only_after_start"])
def test_all_six_kinds_of_call_follow_the_patients_choice(network, name, consented, probe, sends):
    async def go():
        with privacy.processing_scope(purpose="t", consent=consented, consent_probe=probe):
            try:
                await SIX[name]()
            except Exception:  # noqa: BLE001 - callers differ in how they fail; what was SENT is what matters here
                pass
    asyncio.run(go())
    assert bool(network) is sends


def test_consent_is_read_again_before_a_retry(monkeypatch):
    """A retry is another external request. Withdrawn during the back-off -> the second request is not sent."""
    class Busy(Exception):
        code = 503
    sent, answers = [], iter([True, False, False])

    class Client:
        class models:
            @staticmethod
            def generate_content(**k):
                sent.append(1)
                raise Busy()
    monkeypatch.setattr(gs, "_call_gemini", REAL_CALL)
    monkeypatch.setattr(REAL_CALL.retry, "sleep", lambda s: None)
    monkeypatch.setattr(gs, "_get_client", lambda: Client)

    class Out(BaseModel):
        x: str = ""
    with privacy.processing_scope(purpose="t", consent=True, consent_probe=lambda: next(answers)):
        with pytest.raises(gs.ExternalProcessingBlockedError, match="before a retry"):
            gs.generate_structured("p", Out)
    assert sent == [1]


def test_knowledge_base_ingestion_is_separate_and_needs_no_patient_consent(network):
    with privacy.system_scope("kb_ingestion"), pytest.raises(gs.GeminiServiceError):
        gs.embed_text("Essential tremor: symptoms ...")
    assert len(network) == 1


# ================================================================================ decision 1: who can record it
PID = "00000000-0000-4000-8000-000000000001"


class Q:
    def __init__(self, db, table): self.db, self.t, self.new = db, table, None
    def __getattr__(self, n):
        return lambda *a, **k: self
    def update(self, row): self.new = row; return self
    def insert(self, row): self.new = {"id": PID, **(row if isinstance(row, dict) else row[0])}; self.db.setdefault("inserted", []).append((self.t, self.new)); return self
    def execute(self):
        rows = self.db.get(self.t, [])
        if self.new is not None and self.t == "patients" and rows:
            rows[0].update(self.new)
        return type("R", (), {"data": [self.new] if self.new is not None and not rows else rows})


def _put(monkeypatch, patient, caller, role, body):
    db = {"patients": [patient], "profiles": [{"role": role}]}
    c = type("C", (), {"table": lambda self, t: Q(db, t)})()
    monkeypatch.setattr(patient_routes, "get_authed_client", lambda t: c)
    monkeypatch.setattr(patient_routes, "server_writer", lambda cl, p: c)
    app.dependency_overrides[get_current_user] = lambda: {"sub": caller, "_access_token": "t"}
    try:
        return TestClient(app).put(f"/api/v1/patients/{PID}/ai-consent", json=body), db
    finally:
        app.dependency_overrides.clear()


YES = {"granted": True, "text_version": consent.CONSENT_TEXT_VERSION}
OWN, NO_LOGIN = {"id": PID, "user_id": "u"}, {"id": PID, "user_id": None}


@pytest.mark.parametrize("patient,caller,role,body,code", [
    (OWN, "u", "patient", YES, 200),
    (OWN, "doc", "clinician", YES, 403),                                             # a clinician cannot consent for them
    (OWN, "doc", "clinician", {**YES, "patient_agreed_in_person": True}, 403),
    (OWN, "u", "patient", {"granted": True}, 409),                                   # the text was not shown
    (OWN, "u", "patient", {**YES, "text_version": "old"}, 409),
    (NO_LOGIN, "doc", "clinician", YES, 422),                                        # needs the in-person confirmation
    (NO_LOGIN, "doc", "clinician", {**YES, "patient_agreed_in_person": True}, 200),
    (NO_LOGIN, "x", "caregiver", {**YES, "patient_agreed_in_person": True}, 403)])
def test_only_the_patient_or_an_attesting_clinician_can_record_consent(monkeypatch, patient, caller, role, body, code):
    r, db = _put(monkeypatch, dict(patient), caller, role, body)
    assert r.status_code == code, r.text
    assert consent.granted(db["patients"][0]) is (code == 200)


def test_anyone_who_may_edit_the_record_can_withdraw_without_conditions(monkeypatch):
    r, db = _put(monkeypatch, {**OWN, **GIVEN}, "doc", "clinician", {"granted": False})
    assert r.status_code == 200 and not consent.granted(db["patients"][0])


def test_creating_an_account_or_patient_never_records_consent(monkeypatch):
    db = {"profiles": [{"role": "patient"}]}
    c = type("C", (), {"table": lambda self, t: Q(db, t)})()
    monkeypatch.setattr(patient_routes, "get_authed_client", lambda t: c)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        TestClient(app).post("/api/v1/patients", json={"full_name": "Fictional Person", "age": 40, "external_ai_consent": True})
    finally:
        app.dependency_overrides.clear()
    rows = [r for t, r in db.get("inserted", []) if t == "patients"]
    assert rows and not any("consent" in k for k in rows[0])


# ================================================================================ decision 2: fixed templates
INPUT = {"symptoms": [{"name": "patient-reported symptoms (verbatim)", "free_text": "My left hand shakes when it is resting."},
                      {"name": "hand tremor", "status": "present", "laterality": "left", "evidence": "My left hand shakes",
                       "evidence_in_text": True}]}
URGENT = {"symptoms": [{"name": "patient-reported symptoms (verbatim)", "free_text": "My face is drooping and I can't speak."}]}
GOOD = '{"suggested_status":"PASS","findings":[],"proposed_corrections":[],"limitations":[]}'


@pytest.fixture
def model(monkeypatch):
    """A model that writes a recognisable summary for every agent, and a verifier whose behaviour each test sets."""
    s = get_settings()
    monkeypatch.setattr(s, "gemini_api_key", "test")

    def narrate(name, contents, config):
        schema = config["response_schema"]
        field = next(iter(schema.model_fields))
        return type("R", (), {"parsed": schema(**{field: f"{MARK} candidates for a clinician, not a diagnosis."}), "usage_metadata": None})()
    monkeypatch.setattr(gs, "_call_gemini", narrate)
    box = {"verify": lambda p, **k: (GOOD, {"model_name": "t"})}
    monkeypatch.setattr(av, "_call_model", lambda p, **k: box["verify"](p, **k))
    box["settings"] = s
    return box


def _run(payload, consented=True, probe=None, on_checkpoint=None):
    return asyncio.run(run_workflow(patient_id="p", trigger_reason="t", input_payload=json.loads(json.dumps(payload)),
                                    patient_state=PatientState(patient_id="p", external_ai_consent=consented),
                                    consent_probe=probe, on_checkpoint=on_checkpoint))


def _everything(state) -> str:
    from app.api.routes.workflows import _serialize_workflow
    return json.dumps([_serialize_workflow(state), build_persist_payload(state)], default=str)


def _raise(exc):
    def f(p, **k):
        raise exc
    return f


FAILURES = {
    "timeout": ("failed_timeout", lambda b, m: (m.setattr(b["settings"], "ai_verifier_timeout_s", 0.05),
                                                b.update(verify=lambda p, **k: time.sleep(0.4) or (GOOD, {})))),
    "model error": ("failed_model_error", lambda b, m: b.update(verify=_raise(gs.GeminiServiceError("down")))),
    "invalid answer": ("failed_malformed", lambda b, m: b.update(verify=lambda p, **k: ('{"suggested_status":"PASS","x":1}', {}))),
    "privacy failure": ("failed_privacy", lambda b, m: b.update(verify=_raise(gs.RedactionFailedError("x")))),
    "authorisation": ("blocked_by_policy", lambda b, m: b.update(verify=_raise(gs.ExternalProcessingBlockedError("patient_consent_recheck_failed")))),
    "revoked": ("skipped_consent_revoked", lambda b, m: b.update(verify=_raise(gs.ExternalProcessingBlockedError("patient_consent_revoked")))),
    "disabled": ("skipped_disabled", lambda b, m: m.setattr(b["settings"], "ai_output_verification_enabled", False)),
    "not configured": ("unavailable_not_configured", lambda b, m: m.setattr(b["settings"], "gemini_api_key", "")),
}


def test_reviewed_model_text_is_shown_only_after_a_completed_review(model):
    st = _run(INPUT)                       # the final explanation cannot be written here (no network): the review still counts
    p = st.verification["presentation"]
    assert st.verification["ai"]["status"] == "completed" and p["reason"] == "synthesis_failed_model_error"
    assert "AI verification was completed, but" in p["ai_verification"]
    assert MARK in _everything(st)


@pytest.mark.parametrize("why", FAILURES)
def test_every_incomplete_state_withholds_model_text_everywhere(model, monkeypatch, why):
    status, arrange = FAILURES[why]
    arrange(model, monkeypatch)
    st = _run(INPUT)
    p = st.verification["presentation"]
    assert st.verification["ai"]["status"] == status and p["kind"] == "fixed_template" and p["reason"] == status
    assert st.verification["model_text_withheld"]                      # the model HAD written summaries ...
    assert MARK not in _everything(st)                                 # ... and none is returned, stored or in a message
    assert "AI verification was not completed" in p["ai_verification"] and "fixed rule checks" in p["rule_checks"].lower()


def test_without_consent_nothing_was_written_and_the_template_says_why(model):
    st = _run(INPUT, consented=False)
    p = st.verification["presentation"]
    assert p["reason"] == "skipped_no_consent" and "no consent" in p["ai_verification"] and st.verification["model_text_withheld"] == []
    assert MARK not in _everything(st)


def test_consent_withdrawn_between_the_summaries_and_the_review(model, monkeypatch):
    """The summaries were written with consent; it is withdrawn before the review. The review is not sent, so they are not shown."""
    now = {"ok": True}
    orig = ov.verify_content

    def then_withdraw(state):
        now["ok"] = False
        return orig(state)
    monkeypatch.setattr(orchestrator.output_verification, "verify_content", then_withdraw)
    sent = []

    def through_privacy(p, **k):
        d, _ = privacy.authorize_external_call("generate", [p], require_consent=True)
        if not d.allowed:
            raise gs.ExternalProcessingBlockedError(d.reason)
        sent.append(1)
        return GOOD, {}
    model["verify"] = through_privacy
    st = _run(INPUT, probe=lambda: now["ok"])
    assert sent == [] and st.verification["ai"]["status"] == "skipped_consent_revoked"
    assert MARK not in _everything(st) and st.verification["presentation"]["reason"] == "skipped_consent_revoked"


def test_a_blocked_result_also_uses_the_template(model):
    model["verify"] = lambda p, **k: (json.dumps({"suggested_status": "BLOCKED", "proposed_corrections": [], "limitations": [], "findings": [
        {"category": "unsupported_diagnosis", "severity": "blocking", "explanation": "states a diagnosis",
         "output_ref": "A:neuro_diagnostic_agent:S", "evidence_refs": ["P1"], "evidence_quote": None, "uncertain": False}]}), {})
    st = _run(INPUT)
    if st.verification["outcome"] == "BLOCKED":            # the finding survived evidence validation
        assert MARK not in _everything(st) and "held back" in st.verification["presentation"]["ai_verification"]
    else:
        pytest.fail(f"finding was rejected: {st.verification['ai']['rejected']}")


def test_template_shows_supported_facts_with_their_evidence(model):
    p = _run(INPUT, consented=False).verification["presentation"]
    assert {"name": "hand tremor", "your_words": "My left hand shakes", "uncertain": False} in p["reported_symptoms"]
    assert p["conditions_to_consider"] and all(c["shared_with_your_description"] for c in p["conditions_to_consider"])
    # 23 Dec 2026 (owner): shaking the patient reports is considered, so this is MEDIUM with its reason, no longer "could not be assessed"
    assert '"medium"' in p["risk"] and "Reported, not measured" in p["risk"] and "clinician" in " ".join(p["next_steps"])


def test_template_leaves_out_ungrounded_symptoms_and_removed_conditions(model):
    bad = {"symptoms": INPUT["symptoms"] + [{"name": "seizures", "status": "present", "evidence": "I have fits", "evidence_in_text": True}]}
    st = _run(bad, consented=False)                       # the quote is not in the patient's words -> BLOCKED by the rules
    assert st.verification["deterministic_outcome"] == "BLOCKED"
    assert "found a serious problem" in st.verification["presentation"]["rule_checks"]


def test_template_wording_never_diagnoses_reassures_or_doses(model):
    texts = []
    for payload in (INPUT, URGENT, {"symptoms": [{"name": "x", "free_text": "hello"}]}):
        p = _run(payload, consented=False).verification["presentation"]
        texts += [v for v in p.values() if isinstance(v, str)] + p["next_steps"]
    for t in texts + list(sp.REASONS.values()):
        for x in ov._SENT.split(t):
            neg = ov._NEGATED.search(x)
            assert not (ov.DIAGNOSIS_WORDING.search(x) and not neg) and not (ov.DOSE_INSTRUCTION.search(x) and not neg), x
            assert not ov.plays_down(x) and not (ov.FALSE_CERTAINTY.search(x) and not neg), x
            assert not (ov.PROBABILITY_WORDING.search(x)), x
    assert any("does not mean the result is right, complete or safe" in t.replace("\n", " ") for t in texts)


# ------------------------------------------------------------------ emergencies
@pytest.mark.parametrize("why", [*FAILURES, "no consent"])
def test_emergency_is_escalated_before_the_review_and_shown_first(model, monkeypatch, why):
    if why != "no consent":
        FAILURES[why][1](model, monkeypatch)
    order, inner = [], model["verify"]
    model["verify"] = lambda p, **k: (order.append("review"), inner(p, **k))[1]

    async def cp(state, name):
        order.append(name)
    st = _run(URGENT, consented=why != "no consent", on_checkpoint=cp)
    assert order[:2] == ["prescan", "emergency_action"]
    assert st.is_emergency and st.proposed_actions[0].action_type == "emergency_escalation" and not st.proposed_actions[0].requires_human_approval
    p = st.verification["presentation"]
    assert p["is_emergency"] and "emergency" in p["emergency_message"] and p["next_steps"][0] == sp.EMERGENCY
    assert MARK not in _everything(st)


def test_no_risk_level_is_shown_beside_an_emergency(model, monkeypatch):
    from app.agents.risk import RiskStratificationAgent
    inner = RiskStratificationAgent.execute

    async def medium(self, task, state):
        r = await inner(self, task, state)
        r.raw_payload.update(overall_bucket="medium", insufficient_information=False)
        return r
    monkeypatch.setattr(RiskStratificationAgent, "execute", medium)
    assert '"medium"' in _run(INPUT, consented=False).verification["presentation"]["risk"]
    risk = _run(URGENT, consented=False).verification["presentation"]["risk"]
    assert "medium" not in risk and "possible emergency" in risk


@pytest.mark.parametrize("text", ["The patient is here with many other patients", "It feels like a small thing", "I usually like this place"])
def test_filler_words_of_the_knowledge_base_do_not_support_a_condition(text, monkeypatch):
    import asyncio
    from app.rag import knowledge_retriever as kr
    monkeypatch.setattr(kr, "_semantic_search_sync", _raise(RuntimeError("offline")))
    out = asyncio.run(kr.match_symptom_profile([text], []))
    assert out["no_match"] and out["candidates"] == []


def test_a_crash_while_building_the_template_keeps_the_emergency_and_the_withholding(model, monkeypatch):
    model["verify"] = _raise(gs.GeminiServiceError("down"))
    monkeypatch.setattr(sp, "build", lambda *a: 1 / 0)
    st = _run(URGENT)
    p = st.verification["presentation"]
    assert st.is_emergency and any(a.action_type == "emergency_escalation" for a in st.proposed_actions)
    assert p["emergency_message"] == sp.EMERGENCY and "could not be assessed" in p["risk"] and MARK not in _everything(st)


def test_incomplete_review_still_needs_a_human_for_other_actions(model):
    model["verify"] = _raise(gs.GeminiServiceError("down"))
    st = _run(INPUT)
    assert st.verification["outcome"] == "NOT_COMPLETED"
    assert all(a.requires_human_approval for a in st.proposed_actions if a.action_type not in ("emergency_escalation", "clinician_notification",
                                                                                               "follow_up_scheduling_suggestion"))


# ------------------------------------------------------------------ older stored results, chat
@pytest.mark.parametrize("verification,shown", [
    (None, False), ({"outcome": "PASS"}, False), ({"outcome": "PASS", "ai": {"status": "skipped_no_consent"}}, False),
    ({"outcome": "NOT_COMPLETED", "ai": {"status": "failed_timeout"}}, False), ({"outcome": "BLOCKED", "ai": {"status": "completed"}}, False),
    ({"outcome": "PASS_WITH_WARNINGS", "ai": {"status": "completed"}}, True)])
def test_stored_model_text_is_returned_only_if_it_was_reviewed(verification, shown):
    old = {"reasoning_summary": MARK, "findings": [1], "raw_payload": {"narrative_source": "gemini", "candidate_conditions": [1]}}
    out = sp.withhold(old, verification)
    assert (out["reasoning_summary"] == MARK) is shown and out["findings"] == [1] and out["raw_payload"]["candidate_conditions"] == [1]
    assert old["reasoning_summary"] == MARK                                 # the stored row is not modified
    fixed = {"reasoning_summary": "rule text", "raw_payload": {"narrative_source": "template_fallback"}}
    assert sp.withhold(fixed, verification) is fixed


def _ask(monkeypatch, ctx, answer="The tremor was compared with essential tremor.", consented=True):
    asked = []

    def gen(prompt, schema, system_instruction=None):
        privacy.authorize_external_call("generate", [prompt])[0].allowed or (_ for _ in ()).throw(gs.ExternalProcessingBlockedError("consent"))
        asked.append(prompt)
        return schema(answer=answer)
    monkeypatch.setattr(chat_assistant, "generate_structured", gen)

    async def go():
        with privacy.processing_scope(purpose="patient_chat", consent=consented):
            return await chat_assistant.answer_patient_question(question="What does it show?", context=ctx, history=[])
    return asyncio.run(go()), asked


def test_chat_uses_the_model_only_with_permission(monkeypatch):
    """Owner instruction of 23 Dec 2026: a review that did not finish no longer turns the chat into fixed text; the model is told
    about it and the answer is checked. Without permission nothing is sent."""
    out, asked = _ask(monkeypatch, CHAT)
    assert asked and out["answer_source"] == "ai_unverified" and "not been checked by a second AI step or by a clinician" in out["answer"]
    out, asked = _ask(monkeypatch, {**CHAT, "model_text_allowed": False, "ai_review_status": "failed_timeout"})
    assert "review of the newest assessment did not complete" in asked[0] and "ai_review_of_assessment_not_completed" in out["warnings"]
    for ctx, ok in (({**CHAT, "model_text_allowed": False, "ai_review_status": "skipped_no_consent"}, True), (CHAT, False)):
        out, asked = _ask(monkeypatch, ctx, consented=ok)
        assert not asked and out["answer_source"] == "fixed_template"
        assert "Essential tremor" in out["answer"] and "not a diagnosis" in out["answer"] and "tremor" in out["answer"]


@pytest.mark.parametrize("bad", ["You are suffering from epilepsy.", "This is not urgent and can wait.", "It is definitely harmless.",
                                 "It is safe to take together.", "Stop taking your tablets."])
def test_chat_answer_that_breaks_the_wording_rules_is_replaced(monkeypatch, bad):
    out, asked = _ask(monkeypatch, CHAT, answer=bad)
    assert asked and bad not in out["answer"]


def test_record_based_chat_never_calls_unknown_risk_low(monkeypatch):
    ctx = {**CHAT, "model_text_allowed": False, "ai_review_status": "skipped_no_consent", "risk_overall_bucket": "not assessed (not enough information)", "diagnostic_candidates": []}
    out, _ = _ask(monkeypatch, ctx)
    assert "does not mean the risk is low" in out["answer"] and "does not mean nothing is wrong" in out["answer"]


def test_live_emergency_in_chat_needs_no_consent_and_no_model(monkeypatch):
    async def go():
        return await chat_assistant.answer_patient_question(question="my face is drooping and I cannot speak", context={**CHAT, "model_text_allowed": False}, history=[])
    assert asyncio.run(go())["is_emergency"] is True


def test_trend_text_shown_without_consent_has_no_code_notation(model):
    """This fixed sentence is what every patient without consent reads (it used to show ['gait_speed_m_s'])."""
    import asyncio
    from app.agents.longitudinal import LongitudinalAgent
    from app.schemas.agent import AgentTask
    from app.schemas.patient_state import LongitudinalTrend, PatientState
    st = PatientState(patient_id="p", longitudinal_trends=[LongitudinalTrend(metric="gait_speed_m_s", baseline_value=1.1, current_value=0.8)])
    r = asyncio.run(LongitudinalAgent().execute(AgentTask(workflow_id="w", patient_id="p", agent_name="longitudinal_agent", reason="t"), st))
    text = r.raw_payload["template_summary"]
    assert "Deteriorating: gait_speed_m_s." in text and "[" not in text
