"""2026-12-22 research branch, Phase 3: Clinical Gap Recognition. Fictional patient text only; no model is called
(the optional model pass is replaced by fakes, and its validation is tested as a pure function)."""
import asyncio
import time

import pytest

import app.services.gap_recognition as gr
from app.schemas.symptom_assessment import ExtractedSymptom as S
from app.schemas.symptom_assessment import ExtractedSymptomProfile as P
from app.services import clinical_text
from app.services.gap_recognition import GapFinding, GapFindings, detect_gaps, recognize_gaps, validate_model_findings
from app.services.symptom_extraction import extracted_profile_to_symptom_ins, ground_profile

JERK = "For three days my right hand keeps jerking and it is getting worse. Sometimes my mouth twitches too."


def _run(text, profile, **kw):
    kw.setdefault("model_permitted", False)
    kw.setdefault("urgent", False)
    p = ground_profile(profile, text)
    return p, asyncio.run(recognize_gaps(text, p, **kw))


@pytest.fixture
def no_model(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the model must not be called here")
    monkeypatch.setattr(gr, "_call_model", boom)


# ---------------------------------------------------------------------------------------- deterministic layer
def test_no_gap_means_no_work_and_no_model_call(no_model):
    p, r = _run("My left hand shakes.", P(symptoms=[S(name="hand shaking", evidence_quote="My left hand shakes")]),
                model_permitted=True)
    assert r.status == "not_needed" and r.gaps == [] and r.model_called is False


def test_lost_side_course_and_duration_are_detected_and_repaired_from_the_words(no_model):
    p, r = _run(JERK, P(symptoms=[S(name="hand jerking", evidence_quote="hand keeps jerking")]))
    s = p.symptoms[0]
    assert (s.laterality, s.progression, s.frequency) == ("right", "worsening", "recurring")
    assert p.duration == "For three days"
    kinds = {g.kind for g in r.gaps}
    assert {"laterality_lost", "progression_lost", "duration_lost", "uncovered_clause"} <= kinds
    assert r.unresolved_statements == ["Sometimes my mouth twitches too."]    # surfaced, not dropped
    assert r.status == "model_not_permitted"


def test_two_symptoms_in_one_clause_get_no_guessed_side(no_model):
    text = "My right arm is weak and I have a headache."
    p, r = _run(text, P(symptoms=[S(name="arm weakness"), S(name="headache")]))
    assert all(s.laterality is None for s in p.symptoms)     # the clause does not say which symptom is on the right
    assert any(g.kind == "laterality_lost" and g.resolved_by is None for g in r.gaps)


def test_uncovered_clause_with_a_known_concept_is_added_as_reported(no_model):
    p, r = _run("I get headaches. No dizziness. My left foot feels numb.", P(symptoms=[S(name="headache", evidence_quote="I get headaches")]))
    added = [s for s in p.symptoms if s.source == "gap_recognition_rules"]
    assert [(s.name, s.laterality, s.origin) for s in added] == [("numbness or tingling", "left", "reported")]
    assert "dizziness" not in [s.name for s in p.symptoms]                  # denied: never added
    assert r.status == "repaired_deterministically" and r.unresolved_statements == []


def test_denied_past_hypothetical_and_family_clauses_are_not_gaps():
    text = "No weakness. I had seizures as a child. What if my hand goes numb? My sister has a tremor."
    assert detect_gaps(text, P()) == []


def test_small_talk_is_not_a_gap():
    assert detect_gaps("Hello, I am writing about my appointment next week.", P()) == []


def test_not_current_extracted_symptom_does_not_cover_a_current_clause():
    text = "No headache yesterday. Today my head hurts on the left."
    gaps = detect_gaps(text, ground_profile(P(symptoms=[S(name="headache", status="denied", evidence_quote="No headache yesterday")]), text))
    assert any(g.kind == "uncovered_clause" and "Today" in g.clause for g in gaps)


# ---------------------------------------------------------------------------------------- model layer gating
def test_urgent_text_skips_the_model(no_model):
    p, r = _run("Sometimes my mouth twitches.", P(), model_permitted=True, urgent=True)
    assert r.status == "skipped_urgent" and r.model_called is False


def test_no_permission_no_model_call(no_model):
    p, r = _run("Sometimes my mouth twitches.", P(), model_permitted=False)
    assert r.status == "model_not_permitted" and r.model_called is False


def test_model_failure_keeps_the_deterministic_result(monkeypatch):
    def fail(clauses, **kw):
        raise RuntimeError("upstream 503")
    monkeypatch.setattr(gr, "_call_model", fail)
    p, r = _run(JERK, P(symptoms=[S(name="hand jerking", evidence_quote="hand keeps jerking")]), model_permitted=True)
    assert r.status == "model_failed" and p.symptoms[0].laterality == "right"
    assert r.unresolved_statements == ["Sometimes my mouth twitches too."]


def test_model_timeout_is_bounded(monkeypatch):
    monkeypatch.setattr(gr, "MODEL_TIMEOUT_S", 0.2)
    monkeypatch.setattr(gr, "_call_model", lambda c, **kw: time.sleep(1) or GapFindings())
    async def timed():
        t0 = time.monotonic()
        r = await recognize_gaps("Sometimes my mouth twitches.", P(), model_permitted=True, urgent=False)
        return r, time.monotonic() - t0
    # measured inside the event loop: the request goes on after 0.2 s (the stray thread finishes in the background)
    r, elapsed = asyncio.run(timed())
    assert r.status == "model_failed" and elapsed < 0.6


def test_model_sees_only_the_uncovered_clauses(monkeypatch):
    seen = {}
    def fake(clauses, **kw):
        seen["clauses"] = clauses
        return GapFindings(findings=[GapFinding(source_phrase="my mouth twitches", finding="mouth twitching", origin="reported")])
    monkeypatch.setattr(gr, "_call_model", fake)
    p, r = _run(JERK, P(symptoms=[S(name="hand jerking", evidence_quote="hand keeps jerking")]), model_permitted=True)
    assert seen["clauses"] == ["Sometimes my mouth twitches too."]
    assert r.status == "model_completed" and r.added_symptoms == ["mouth twitching"] and r.unresolved_statements == []
    added = p.symptoms[-1]
    assert (added.source, added.origin, added.frequency, added.evidence_in_text) == ("gap_recognition", "reported", "Sometimes", True)
    names = [s.name for s in extracted_profile_to_symptom_ins(JERK, p)]
    assert "mouth twitching" in names


# ---------------------------------------------------------------------------------------- validation of model output
CLAUSES = ["Sometimes my left mouth corner twitches.", "No pain in my legs."]


def test_fabricated_phrase_is_rejected():
    g, i, rej = validate_model_findings([GapFinding(source_phrase="my arm is weak", finding="arm weakness")], CLAUSES)
    assert g == [] and rej[0]["reason"].startswith("source phrase")


def test_diagnosis_from_the_model_is_rejected():
    g, i, rej = validate_model_findings([GapFinding(source_phrase="mouth corner twitches", finding="focal epilepsy")], CLAUSES)
    assert g == [] and "condition" in rej[0]["reason"]


def test_unstated_side_from_the_model_is_replaced_by_the_stated_one():
    g, _, _ = validate_model_findings([GapFinding(source_phrase="left mouth corner twitches", finding="mouth twitching",
                                                  laterality="right")], CLAUSES)
    assert g[0].laterality == "left"


def test_denied_clause_wins_over_a_model_saying_present():
    g, i, _ = validate_model_findings([GapFinding(source_phrase="pain in my legs", finding="leg pain", status="present")], CLAUSES)
    assert g == [] and i[0]["status"] == "denied"


def test_interpretation_is_kept_apart_as_inferred():
    g, i, _ = validate_model_findings([GapFinding(source_phrase="mouth corner twitches", finding="involuntary facial movement",
                                                  origin="inferred")], CLAUSES)
    assert g == [] and i[0]["origin"] == "inferred"


def test_report_is_json_serialisable():
    import json
    _, r = _run(JERK, P(symptoms=[S(name="hand jerking", evidence_quote="hand keeps jerking")]))
    d = json.loads(json.dumps(r.as_dict()))
    assert d["gap_count"] == len(r.gaps) and d["status"] == "model_not_permitted"


# ---------------------------------------------------------------------------------------- route integration
from app.api.routes import workflows as wf_routes  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from tests.test_workflow_routes import client, setup  # noqa: E402,F401 -- fixture reuse


def test_route_reports_gaps_and_carries_them_to_the_agents(setup, monkeypatch):  # noqa: F811
    async def fail(payload):
        raise wf_routes.SymptomExtractionError("model down")
    monkeypatch.setattr(wf_routes, "extract_symptom_profile", fail)
    monkeypatch.setattr(get_settings(), "symptom_reader_fallback", True)
    monkeypatch.setattr(gr, "_call_model", lambda c, **kw: (_ for _ in ()).throw(AssertionError("no model with the reader")))
    text = "I have a bad headache on the left since yesterday. Sometimes my mouth twitches."
    body = client.post("/api/v1/workflows/symptom-assessment/pat1", json={"free_text": text}).json()
    gap = body["gap_recognition"]
    assert gap["status"] in ("model_not_permitted", "repaired_deterministically")
    assert "Sometimes my mouth twitches." in gap["unresolved_statements"]
    intake = body["workflow"]["agent_results"]["data_intake_agent"]["raw_payload"]
    assert intake["narrative_context"]["gap_recognition"]["gap_count"] == gap["gap_count"]
    head = [o for o in intake["observations"] if o["name"] == "headache"][0]
    assert head["laterality"] == "left"


# ---------------------------------------------------------------------------------------- triggers and relief (RC)
@pytest.mark.parametrize("text,trig,rel", [
    ("Sharp pain in my right cheek when I chew. It gets better when I rest in a dark room.",
     ["when I chew"], ["gets better when I rest in a dark room"]),
    ("My head hurts. Triggered by bright lights. Ibuprofen helps.", ["Triggered by bright lights"], ["Ibuprofen helps"]),
])
def test_triggers_and_relief_are_kept_in_the_patients_exact_words(text, trig, rel, no_model):
    p, r = _run(text, P(symptoms=[S(name="facial pain" if "cheek" in text else "headache")]))
    assert p.triggers == trig and p.relieving_factors == rel
    assert all(clinical_text.quote_in_text(x, text) for x in p.triggers + p.relieving_factors)


@pytest.mark.parametrize("text", ["No pain when I walk.", "What if it gets worse when I travel?",
                                  "My mother gets headaches when she reads."])
def test_no_trigger_from_denied_hypothetical_or_family_clauses(text, no_model):
    p, r = _run(text, P())
    assert p.triggers == [] and p.relieving_factors == []


def test_existing_trigger_is_not_duplicated(no_model):
    text = "My head hurts when I read."
    p, r = _run(text, P(symptoms=[S(name="headache")], triggers=["when I read"]))
    assert p.triggers == ["when I read"]
