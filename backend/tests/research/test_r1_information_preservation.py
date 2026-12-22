"""2026-12-22 research branch, Phase 1 (defects E and F): information the patient gave must reach the agents.

Audit findings covered: F1 (laterality / progression / evidence / status dropped between extraction and agents),
F2 (duration, triggers, history and medication mentions dropped), plus a medication-name parsing defect found while
fixing F2. All patient text below is fictional."""
import asyncio

import pytest

import app.agents.medication as medication_mod
from app.agents.data_intake import DataIntakeAgent
from app.agents.medication import MedicationSafetyAgent, reconcile_mentions
from app.schemas.agent import AgentTask
from app.schemas.patient_state import MedicationState, PatientState
from app.schemas.symptom_assessment import ExtractedSymptom, ExtractedSymptomProfile, SymptomAssessmentIn
from app.services import clinical_text
from app.services.clinical_rules import canonical_drug_names, check_interactions
from app.services.symptom_extraction import (extract_with_built_in_reader, extracted_profile_to_symptom_ins,
                                             ground_profile, narrative_context)


@pytest.fixture(autouse=True)
def _no_llm(monkeypatch):
    async def none(*a, **k):
        return None
    monkeypatch.setattr(medication_mod, "_explain_medication_safety_with_gemini", none)


def _task(agent, payload):
    return AgentTask(workflow_id="w", patient_id="p", agent_name=agent, reason="t", input_payload=payload)


# ------------------------------------------------------------------------------------------- clause reading
def test_clause_statuses_separate_current_from_denied_past_hypothetical_and_others():
    text = "No headache. I used to faint as a child. What if I get dizzy? My father has a tremor."
    statuses = [c.status for c in clinical_text.clauses(text)]
    assert statuses == ["denied", "past", "hypothetical", "other"]
    assert clinical_text.current_text(text) == ""


def test_laterality_and_progression_are_read_from_the_words():
    t = "For three days my right hand keeps jerking and it is getting worse."
    assert clinical_text.laterality(t) == "right" and clinical_text.progression(t) == "worsening"
    assert clinical_text.laterality("both hands shake") == "bilateral"
    assert clinical_text.laterality("my hand shakes") is None          # nothing stated -> nothing invented


# ------------------------------------------------------------------------------------------- grounding (F1)
def _profile(*syms, **kw):
    return ExtractedSymptomProfile(symptoms=list(syms), **kw)


def test_grounding_rejects_a_side_the_patient_never_stated():
    text = "My hand has been shaking for a month."
    p = ground_profile(_profile(ExtractedSymptom(name="tremor", laterality="left", evidence_quote="hand has been shaking")), text)
    assert p.symptoms[0].laterality is None and p.symptoms[0].evidence_in_text is True


def test_grounding_keeps_a_stated_side_and_marks_reported():
    text = "My left hand has been shaking for a month."
    p = ground_profile(_profile(ExtractedSymptom(name="tremor", evidence_quote="left hand has been shaking")), text)
    s = p.symptoms[0]
    assert (s.laterality, s.origin, s.status, s.evidence_in_text) == ("left", "reported", "present", True)


def test_grounding_flags_a_quote_that_is_not_in_the_text():
    p = ground_profile(_profile(ExtractedSymptom(name="ataxia", evidence_quote="unsteady gait noted")), "I feel tired.")
    assert p.symptoms[0].evidence_in_text is False and p.symptoms[0].origin == "inferred"


def test_grounding_corrects_present_to_denied_when_the_quote_sits_in_a_denial():
    text = "I have a tremor. No headache at all."
    p = ground_profile(_profile(ExtractedSymptom(name="headache", status="present", evidence_quote="headache at all")), text)
    assert p.symptoms[0].status == "denied"


def test_someone_elses_symptom_is_not_the_patients():
    text = "My father has a tremor. I get headaches."
    p = ground_profile(_profile(ExtractedSymptom(name="tremor", evidence_quote="father has a tremor")), text)
    assert p.symptoms[0].status == "denied"


def test_not_current_symptoms_are_not_sent_to_agents_but_are_kept_in_context():
    text = "No headache. Now my left leg is numb."
    p = ground_profile(_profile(ExtractedSymptom(name="headache", status="denied", evidence_quote="headache"),
                                ExtractedSymptom(name="numbness", evidence_quote="left leg is numb")), text)
    ins = extracted_profile_to_symptom_ins(text, p)
    names = [s.name for s in ins]
    assert "headache" not in names and "numbness" in names
    ctx = narrative_context(p)
    assert ctx["not_current_symptoms"][0]["name"] == "headache"
    numb = next(s for s in ins if s.name == "numbness")
    assert numb.laterality == "left" and numb.status == "present" and numb.evidence_in_text is True


def test_built_in_reader_keeps_side_and_skips_family_history():
    p = extract_with_built_in_reader(SymptomAssessmentIn(free_text="My father has a tremor. I have bad headaches since last week, left side."))
    assert [s.name for s in p.symptoms] == ["headache"]
    assert p.symptoms[0].laterality == "left" and p.symptoms[0].origin == "reported"


def test_profile_fields_reach_data_intake_observations_and_context():
    text = "Right arm weakness, getting worse over 2 days. I take levetiracetam."
    p = ground_profile(_profile(ExtractedSymptom(name="arm weakness", evidence_quote="Right arm weakness"),
                                duration="2 days", progression="worsening", medications_mentioned=["levetiracetam"]), text)
    payload = {"symptoms": [s.model_dump() for s in extracted_profile_to_symptom_ins(text, p)],
               "narrative_context": narrative_context(p)}
    r = asyncio.run(DataIntakeAgent().execute(_task("data_intake_agent", payload), PatientState(patient_id="p")))
    obs = [o for o in r.raw_payload["observations"] if o["name"] == "arm weakness"][0]
    assert obs["laterality"] == "right" and obs["progression"] == "worsening" and obs["status"] == "present"
    ctx = r.raw_payload["narrative_context"]
    assert ctx["duration"] == "2 days" and ctx["medications_mentioned"] == ["levetiracetam"]


def test_structured_api_callers_are_unchanged():
    payload = {"symptoms": [{"name": "tremor", "severity": "mild"}]}
    r = asyncio.run(DataIntakeAgent().execute(_task("data_intake_agent", payload), PatientState(patient_id="p")))
    obs = r.raw_payload["observations"][0]
    assert set(obs) == {"modality", "name", "severity", "onset", "free_text"} and r.raw_payload["narrative_context"] == {}


# ------------------------------------------------------------------------------------------- medication mentions (F2)
def test_reconcile_mentions_by_name_words():
    out = reconcile_mentions(["levetiracetam 500mg", "ibuprofen"], ["Levetiracetam"])
    assert out["not_on_record"] == ["ibuprofen"] and out["status"] == "patient_reported_unverified"


def _med(active, mentioned):
    st = PatientState(patient_id="p", medication_state=MedicationState(active_medications=[{"name": a} for a in active]))
    up = {"upstream_results": {"data_intake_agent": {"raw_payload": {"narrative_context": {"medications_mentioned": mentioned}}}}}
    return asyncio.run(MedicationSafetyAgent().execute(_task("medication_safety_agent", up), st))


def test_mentioned_medicine_not_on_record_is_flagged_for_reconciliation_and_never_added():
    r = _med(["Depakote"], ["lamotrigine 100 mg"])
    labels = [f.label for f in r.findings]
    assert "medication_mentioned_not_on_record:lamotrigine 100 mg" in labels
    assert any(l.startswith("possible_interaction_with_mentioned_medication:") for l in labels)
    assert r.raw_payload["interactions"] == []          # the RECORDED list alone has no interaction
    assert r.requires_human_review is True


def test_mention_that_matches_the_record_raises_nothing():
    r = _med(["Levetiracetam"], ["levetiracetam"])
    assert not [f for f in r.findings if f.label.startswith(("medication_mentioned", "possible_interaction"))]


def test_brand_with_generic_in_parentheses_is_now_checked():
    # Defect found while fixing F2: "Depakote (valproate)" mapped to nothing, so its interactions were never checked.
    assert "valproate" in canonical_drug_names("Depakote (valproate)")
    assert check_interactions(["Depakote (valproate)", "lamotrigine"]) != []


@pytest.mark.parametrize("text", ["I have never had one.", "I've never fainted.", "Never again."])
def test_never_clauses_are_denials(text):
    assert clinical_text.clauses(text)[0].status == "denied"
