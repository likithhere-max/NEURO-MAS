"""Owner's requirements of 23 Dec 2026: one correct risk category, no false emergency for slow memory complaints, separate
records, a reviewer that survives a busy model, everyday language, and a chat that really answers. Fictional text only."""
import asyncio
import json

import pytest

import app.ai.gemini_service as gs
import app.services.chat_assistant as ca
from app.agents.emergency import collect
from app.core import privacy
from app.core.config import get_settings
from app.orchestrator.orchestrator import run_workflow
from app.schemas.patient_state import LongitudinalTrend, MedicationState, PatientState
from app.schemas.symptom_assessment import ExtractedSymptom, ExtractedSymptomProfile, SymptomAssessmentIn
from app.services import ai_output_verification as av
from app.services import clinical_text, output_verification, patient_context, reported_signs, repository
from app.services import risk_classification as rc
from app.services import symptom_extraction as x
from app.services import symptom_history
from app.services.clinical_rules import detect_emergency_detailed as detect

GRADUAL = ("I am 68 years old. For approximately the past 18 months, I have been experiencing increasing memory problems. I frequently "
           "forget recent conversations and sometimes ask my family the same questions multiple times. I often misplace my phone, wallet and "
           "keys. I sometimes struggle to follow familiar recipes and find it difficult to manage household bills. I also occasionally have "
           "trouble finding words during conversations. The symptoms developed gradually rather than suddenly. There has been no sudden "
           "change, loss of consciousness, new weakness or sudden speech difficulty.")
TIA = ("My memory has been getting worse for 18 months and I sometimes struggle to find words. Today, I suddenly couldn't speak properly "
       "and had right-hand weakness for 10 minutes, but it resolved.")
ALL_NO = {"worse": "no", "shaking": "no", "walking": "no", "fits": "no"}


def run(text, quick=None, state=None, previous=None):
    pay = SymptomAssessmentIn(free_text=text)
    profile = x.extract_with_built_in_reader(pay) or ExtractedSymptomProfile()
    return asyncio.run(run_workflow(
        patient_id="p", trigger_reason="patient_symptom_assessment", patient_state=state or PatientState(patient_id="p"),
        input_payload={"symptoms": [s.model_dump() for s in x.extracted_profile_to_symptom_ins(text, profile)], "quick_check": quick or {},
                       "previous_assessments": previous or [], "narrative_context": x.narrative_context(profile)}))


def trend(metric="tremor_amplitude", before=0.3, now=0.7):
    return LongitudinalTrend(metric=metric, baseline_value=before, current_value=now, window="30d")


# ------------------------------------------------------------------------------------------------------------- risk
def test_low_only_when_everything_was_checked():
    st = run("I have a mild headache twice a week.", ALL_NO)
    assert st.risk["category"] == "LOW" and st.risk["missing"] == [] and "does not explain" in st.risk["statement"]


def test_low_from_the_patients_own_words():
    assert run("I have a mild headache twice a week. It is not getting worse. No shaking, my walking is normal and I have no seizures or "
               "blackouts.").risk["category"] == "LOW"


@pytest.mark.parametrize("left_out", ["worse", "shaking", "walking", "fits"])
def test_one_unknown_input_is_enough_to_not_say_low(left_out):
    st = run("I have a mild headache twice a week.", {k: v for k, v in ALL_NO.items() if k != left_out})
    assert st.risk["category"] == "UNASSESSABLE" and len(st.risk["missing"]) == 1
    assert "does not mean the risk is low" in st.risk["statement"]


def test_one_unrelated_reading_no_longer_turns_missing_information_into_low():
    """Seen live on 22 Dec 2026: two tremor readings on record, only text entered, shown as LOW."""
    st = run("I have a mild headache.", state=PatientState(patient_id="p", longitudinal_trends=[
        LongitudinalTrend(metric="tremor_amplitude", readings_available=2, anomaly_method="insufficient_history",
                          anomaly_report={"detection_status": "insufficient_data"})]))
    assert st.risk["category"] == "UNASSESSABLE"


def test_a_medicine_without_known_adherence_is_not_low():
    st = run("I have a mild headache.", ALL_NO, PatientState(patient_id="p", medication_state=MedicationState(active_medications=[{"name": "levetiracetam"}])))
    assert st.risk["category"] == "UNASSESSABLE" and st.risk["missing"][0]["input"] == "adherence"


@pytest.mark.parametrize("text", ["My left hand shakes when it is resting. I walk more slowly.", "My headache is getting worse.",
                                  "I had a seizure last week and another one two days ago."])
def test_medium_for_warning_signs_the_patient_reports(text):
    st = run(text)
    assert st.risk["category"] == "MEDIUM" and st.risk["scores"] == {"fall_risk": 0.0, "seizure_risk": 0.0, "deterioration_risk": 0.0}
    assert st.risk["reasons"] and all(r["source"] == "patient's words" for r in st.risk["reasons"])


def test_high_from_the_existing_score_formula_and_the_numbers_are_unchanged():
    st = run("I feel fine.", state=PatientState(patient_id="p", longitudinal_trends=[trend()]))
    assert st.risk["category"] == "HIGH" and st.risk["scores"] == {"fall_risk": 0.25, "seizure_risk": 0.0, "deterioration_risk": 0.5}


def test_high_from_the_medicine_agent_which_risk_used_to_ignore():
    st = run("I have a mild headache.", ALL_NO, PatientState(patient_id="p", medication_state=MedicationState(
        active_medications=[{"name": "levodopa"}, {"name": "haloperidol"}], adherence_pct_30d=0.95)))
    assert st.risk["category"] == "HIGH" and st.risk["reasons"][0]["source"] == "medicine check"


def test_severe_in_the_patients_words_is_high_and_a_denied_severe_is_not():
    assert run("I have a severe headache.").risk["category"] == "HIGH"
    assert run("I have a headache, not severe.").risk["category"] == "UNASSESSABLE"


def test_emergency_comes_first_with_a_low_score_and_the_score_is_not_touched():
    st = run("My face is drooping on one side and I can't speak.")
    assert st.is_emergency and st.risk["category"] == "EMERGENCY" and set(st.risk["scores"].values()) == {0.0}
    assert st.risk["rule_category"] != "EMERGENCY"
    assert not [c for c in st.verification["checks"] if c["check"] == "severity_inconsistent"]


@pytest.mark.parametrize("score,name", [(0.0, "LOW"), (0.2499, "LOW"), (0.25, "MEDIUM"), (0.4999, "MEDIUM"), (0.5, "HIGH"), (0.75, "HIGH"), (1.0, "HIGH")])
def test_boundaries_of_the_existing_bands(score, name):
    known = {k: {"known": True} for k in rc.INPUTS}
    assert rc.band(score) == name
    assert rc.classify_rules({"fall_risk": score, "seizure_risk": 0.0, "deterioration_risk": 0.0}, known, [])["rule_category"] == name


def test_only_the_emergency_detector_can_say_emergency():
    assert rc.classify(False, {"heuristic_scores": {"fall_risk": 1.0}, "classification": {"rule_category": "HIGH"}})["category"] == "HIGH"
    assert rc.classify(True, None, False)["category"] == "EMERGENCY"


def test_a_failed_risk_step_is_not_low():
    r = rc.classify(False, None, False)
    assert r["category"] == "UNASSESSABLE" and "did not finish" in r["statement"]


def test_contradictions_are_shown_and_the_worse_side_counts():
    st = run("My headache is getting worse.", ALL_NO)
    assert st.risk["category"] == "MEDIUM" and any("quick check says no" in c for c in st.risk["contradictions"])
    st = run("It is not getting worse.", state=PatientState(patient_id="p", longitudinal_trends=[trend()]))
    assert st.risk["category"] == "HIGH" and any("readings are getting worse" in c for c in st.risk["contradictions"])


def test_similarity_scores_are_not_an_input():
    st = run("My left hand shakes when it is resting. I walk more slowly.")
    assert st.agent_results["neuro_diagnostic_agent"].raw_payload["candidate_conditions"]
    assert not any("similar" in json.dumps(r).lower() for r in st.risk["reasons"])


def test_the_earlier_grade_is_considered_when_the_same_is_reported_again():
    before = [{"assessed_at": "2026-12-20T10:00:00+00:00", "category": "MEDIUM", "is_emergency": False, "symptoms": [{"name": "memory loss", "status": "present"}]}]
    st = run("Over the past four days, my memory problems have continued.", previous=before)
    assert st.risk["category"] == "MEDIUM" and st.risk["reasons"][0]["source"] == "earlier reports"
    before[0] |= {"category": "EMERGENCY", "is_emergency": True}
    assert any("does not cancel" in r["text"] for r in run("I have a mild headache.", ALL_NO, previous=before).risk["reasons"])


def test_old_stored_runs_are_read_with_the_same_rules():
    low = {"heuristic_scores": {"fall_risk": 0.0}, "overall_bucket": "low", "inputs_available": {"adherence": False, "longitudinal": True}, "reported_worsening": []}
    assert rc.stored({"is_emergency": False, "result_json": {}}, low)["category"] == "UNASSESSABLE"
    assert rc.stored({"is_emergency": True, "result_json": {}}, low)["category"] == "EMERGENCY"
    assert rc.stored({"is_emergency": False}, {**low, "reported_worsening": ["memory"]})["category"] == "MEDIUM"
    assert rc.stored({"is_emergency": False}, {**low, "heuristic_scores": {"fall_risk": 0.5}, "overall_bucket": "high"})["category"] == "HIGH"
    assert rc.stored({"is_emergency": False}, None)["category"] == "UNASSESSABLE"


def test_every_consumer_uses_the_same_category():
    st = run("My headache is getting worse.")
    risk = st.agent_results["risk_stratification_agent"]
    assert "MEDIUM" in risk.reasoning_summary and '"medium"' in st.verification["presentation"]["risk"]
    assert repository.build_persist_payload(st)["workflow"]["result_json"]["risk"] == st.risk
    refs, _ = av.build_context(st, st.verification)
    assert "shown category=MEDIUM" in refs["R"]


def test_a_wrong_category_would_be_blocked_by_the_output_check():
    st = run("My face is drooping on one side.")
    st.risk = {**st.risk, "category": "LOW"}
    assert any(c["check"] == "severity_inconsistent" and c["outcome"] == "BLOCKED" for c in output_verification.verify_content(st)["checks"])


# -------------------------------------------------------------------------------------------------------- emergency
def test_slow_memory_complaints_are_not_an_emergency():
    st = run(GRADUAL)
    assert st.is_emergency is False and st.risk["category"] == "MEDIUM"
    found = detect([GRADUAL])
    assert found["contextual"] and "loss of consciousness" in found["negated"]


def test_a_label_written_by_the_reader_does_not_make_the_emergency():
    """The exact live case: the AI named the symptom "trouble finding words"; the patient wrote "occasionally ... during conversations"."""
    label = {"name": "trouble finding words", "free_text": "trouble finding words (occasionally)", "status": "present", "origin": "reported",
             "evidence": "I also occasionally have trouble finding the right words during conversations.", "evidence_in_text": True, "source": "extraction"}
    words = {"name": "patient-reported symptoms (verbatim)", "free_text": "For 18 months my memory is worse. " + label["evidence"]}
    assert detect(*collect({"symptoms": [words, label]}))["is_emergency"] is False
    denied = {**label, "name": "loss of consciousness", "free_text": "loss of consciousness", "status": "denied", "evidence": "no loss of consciousness"}
    assert detect(*collect({"symptoms": [words, denied]}))["is_emergency"] is False


@pytest.mark.parametrize("text", [
    TIA, "My face is drooping on one side.", "My speech is slurred since this morning.", "I suddenly can't find my words.",
    "Suddenly I could not find the right words and my arm felt heavy.", "I have trouble finding words.",
    "My memory has been getting slowly worse for a year. This morning I had trouble finding words.",
    "For 18 months my memory is worse. I sometimes have trouble finding words. Now my face is drooping.",
    "I had no warning, slurred speech or weakness came at once.", "I have no headache, slurred speech started today.",
    "No, slurred speech started an hour ago.", "I have not been well: loss of consciousness and then a seizure for 6 minutes.",
    "He has had a seizure for ten minutes.", "The worst headache of my life.", "I feel difficult in breathing.", "I passed out twice today.",
    "My memory is gradually worse and I can't lift my left arm."])
def test_real_emergencies_are_still_found_in_the_patients_words(text):
    assert detect([text])["is_emergency"] is True, text


@pytest.mark.parametrize("text", ["No fever, vomiting or weakness on one side.", "Over the past two years I often have trouble finding words when I talk.",
                                  "I have had no seizures, loss of consciousness or slurred speech."])
def test_denied_lists_and_long_standing_word_finding_are_not(text):
    assert detect([text])["is_emergency"] is False


def test_emergency_needs_no_model():
    st = run(TIA)                                     # the shared fixture blocks every model call
    assert st.is_emergency and any(a.action_type == "emergency_escalation" for a in st.proposed_actions)


# ------------------------------------------------------------------------------------------------- everyday language
def test_the_owners_example_sentence():
    p = x.extract_with_built_in_reader(SymptomAssessmentIn(free_text="I sometimes struggle to follow familiar recipes."))
    s = p.symptoms[0]
    assert (s.name, s.frequency, s.evidence_quote, s.origin) == ("difficulty following familiar tasks", "sometimes",
                                                                 "I sometimes struggle to follow familiar recipes.", "reported")


def ground(text, *symptoms, **kw):
    return x.ground_profile(ExtractedSymptomProfile(symptoms=[ExtractedSymptom(**s) for s in symptoms], **kw), text).symptoms


def test_right_words_is_not_the_right_side():
    text = "I occasionally have trouble finding the right words. I left the gas stove on. My right hand is weak."
    a, b, c = ground(text, {"name": "word finding", "laterality": "right", "evidence_quote": "trouble finding the right words"},
                     {"name": "leaving the stove on", "laterality": "left", "evidence_quote": "I left the gas stove on"},
                     {"name": "weakness", "laterality": "right", "evidence_quote": "My right hand is weak"})
    assert (a.laterality, b.laterality, c.laterality) == (None, None, "right") and a.frequency == "occasionally"


def test_a_frequency_the_model_dropped_is_read_from_the_same_half_of_the_sentence():
    a, b = ground("I sometimes struggle to follow familiar recipes and find it difficult to manage household bills.",
                  {"name": "difficulty with recipes", "evidence_quote": "struggle to follow familiar recipes"},
                  {"name": "difficulty with bills", "evidence_quote": "find it difficult to manage household bills"})
    assert a.frequency == "sometimes" and b.frequency is None


def test_a_tidied_quote_is_replaced_by_the_patients_sentence_and_an_invented_one_is_dropped():
    text = "I have difficulty remembering the names of people I know."
    a, b = ground(text, {"name": "difficulty remembering names", "evidence_quote": "difficulty remembering names of people"},
                  {"name": "chest pain", "evidence_quote": "my chest hurts badly"})
    assert a.evidence_quote == text and a.evidence_in_text and a.origin == "reported"
    assert b.evidence_quote is None and b.evidence_in_text is False and b.origin == "inferred"


def test_a_severity_nobody_stated_is_not_kept():
    a, b = ground("I forget names. My headache is terrible.", {"name": "forgetting names", "severity": "moderate", "evidence_quote": "I forget names"},
                  {"name": "headache", "severity": "severe", "evidence_quote": "My headache is terrible"})
    assert a.severity is None and b.severity == "severe"


def test_the_overall_duration_is_not_copied_to_every_symptom():
    p = ExtractedSymptomProfile(symptoms=[ExtractedSymptom(name="memory loss", status="present"), ExtractedSymptom(name="hand weakness", onset="today", status="present")],
                                duration="18 months", progression="worsening")
    _, a, b = x.extracted_profile_to_symptom_ins("text", p)
    assert a.onset is None and a.progression is None and b.onset == "today" and x.narrative_context(p)["duration"] == "18 months"


@pytest.mark.parametrize("text,course", [("It is not getting worse.", "stable"), ("It isn't any worse", "stable"), ("It has stayed the same.", "stable"),
                                         ("It is getting worse.", "worsening"), ("My legs have gradually become weaker.", "worsening"),
                                         ("There was no sudden change.", None), ("It is improving.", "improving")])
def test_course_words(text, course):
    assert clinical_text.progression(text) == course


def test_signs_of_other_people_and_the_past_do_not_count():
    assert reported_signs.read("My sister has fits.")["seizures"] is None
    assert reported_signs.read("I had seizures as a child, never since.")["seizures"] is None
    assert reported_signs.read("I have no seizures.")["seizures"] == "denied"


# ------------------------------------------------------------------------------------------------- history, monitoring
def test_old_merged_text_is_shown_apart_and_not_changed():
    rows = [{"free_text": "A\n\nUpdate: B\n\nUpdate: C"}, {"free_text": "A\n\nUpdate: B"}, {"free_text": "A"}]
    assert [repository.reported_text(r, rows[i + 1:]) for i, r in enumerate(rows)] == ["C", "B", "A"]
    assert rows[0]["free_text"].startswith("A")
    assert repository.reported_text({"free_text": "New text"}, rows) == "New text"


def test_monitoring_agent_compares_reports_without_any_reading():
    before = [{"assessed_at": "2026-12-20T10:00:00+00:00", "category": "LOW", "symptoms": [{"name": "headache"}, {"name": "dizziness"}]}]
    r = run("I have a headache and my memory is bad.", previous=before).agent_results["longitudinal_agent"]
    h = r.raw_payload["symptom_history"]
    assert str(getattr(r.status, "value", r.status)) == "completed" and "memory loss" in h["new_in_this_report"]
    assert h["reported_again"] == ["headache"] and h["not_mentioned_now"] == ["dizziness"]
    assert "does not mean it is gone" in r.reasoning_summary and "no trend was calculated" in r.reasoning_summary


def test_monitoring_agent_still_says_insufficient_for_a_first_report():
    r = run("I have a headache.").agent_results["longitudinal_agent"]
    assert str(getattr(r.status, "value", r.status)) == "insufficient_data" and "deteriorating_metrics" not in r.raw_payload
    assert symptom_history.compare([{"name": "headache"}], []) is None


def test_all_nine_agents_still_run():
    st = run(GRADUAL)
    assert len(st.agent_results) == 9 and not st.failed_agents


# ------------------------------------------------------------------------------------------------- a busy model service
class Busy(Exception):
    code = 503


class Gone(Exception):
    code = 404


OK = type("R", (), {"text": '{"suggested_status":"PASS"}', "parsed": None, "usage_metadata": None, "model_version": None})()


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(gs.time, "sleep", lambda s: None)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "k")
    monkeypatch.setattr(get_settings(), "ai_processing_enabled", True)
    monkeypatch.setattr(get_settings(), "external_processing_mode", "redacted")


def ask(monkeypatch, answers, retries=5, timeout=20):
    asked = []

    def provider(model, contents, config):
        asked.append(model)
        a = answers(model, len(asked))
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(gs, "_call_gemini_once", provider)
    with privacy.processing_scope(purpose="t", consent=True):
        try:
            return asked, gs.generate_json_with_meta("x", av.ModelVerification, require_consent=True, timeout_s=timeout, transient_retries=retries)
        except gs.GeminiServiceError as exc:
            return asked, exc


def test_an_overloaded_main_model_is_answered_by_the_backup(fast, monkeypatch):
    asked, (text, meta) = ask(monkeypatch, lambda m, n: Busy() if m == get_settings().gemini_default_model else OK)
    assert asked == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"] and meta["model_name"] == "gemini-3.1-flash-lite" and meta["attempts"] == 2


def test_a_backup_that_does_not_exist_is_left_out_and_the_main_model_is_tried_again(fast, monkeypatch):
    asked, (_, meta) = ask(monkeypatch, lambda m, n: Gone() if m != "gemini-3.5-flash-lite" else Busy() if n == 1 else OK)
    assert meta["model_name"] == "gemini-3.5-flash-lite" and asked.count("gemini-3.1-flash-lite") == asked.count("gemini-3.6-flash") == 1


def test_when_every_model_is_busy_the_failure_is_reported_as_one(fast, monkeypatch):
    asked, exc = ask(monkeypatch, lambda m, n: Busy())
    assert isinstance(exc, gs.GeminiServiceError) and len(asked) == 6


def test_a_wrong_request_is_not_repeated(fast, monkeypatch):
    asked, exc = ask(monkeypatch, lambda m, n: type("Bad", (Exception,), {"code": 400})())
    assert len(asked) == 1 and isinstance(exc, gs.GeminiServiceError)


def test_the_reviewer_is_given_every_agent(fast):
    st = run(GRADUAL)
    refs, _ = av.build_context(st, st.verification)
    assert all(n in refs["AGENTS"] for n in st.agent_results) and any(k.startswith("P") for k in refs) and "KB:" in " ".join(refs)


# ------------------------------------------------------------------------------------------------------------- chat
CTX = {"has_assessment": True, "model_text_allowed": True, "patient": {}, "is_emergency": False, "sections": [
    ("ALL SAVED ASSESSMENTS (2, newest first)", ["- Assessment 2 on 23 Dec 2026, 01:10: risk MEDIUM; symptoms read: memory loss",
                                                 "- Assessment 1 on 22 Dec 2026, 18:00: risk not enough information; symptoms read: headache"]),
    ("MEDICINES ON RECORD", ["[record] Donepezil (5 mg at night), current"])]}


def chat(monkeypatch, answers, question="Compare my previous assessment with today's.", context=CTX, history=()):
    seen, queue = [], list(answers)

    def gen(prompt, schema, system_instruction=None):
        seen.append(prompt)
        return ca._ChatAnswer(answer=queue.pop(0))
    monkeypatch.setattr(ca, "generate_structured", gen)
    return asyncio.run(ca.answer_patient_question(question=question, context=context, history=list(history))), seen


def test_ordinary_sentences_are_not_replaced_by_the_refusal(monkeypatch):
    for text in ("You have reported memory loss in assessment 2.", "You have two saved assessments.", "On record you have Donepezil 5 mg at night."):
        out, _ = chat(monkeypatch, [text])
        assert text in out["answer"] and out["answer_source"] == "ai_unverified", text


def test_an_invented_symptom_or_number_is_asked_again_and_then_not_shown(monkeypatch):
    out, seen = chat(monkeypatch, ["You also reported dizziness.", "You reported memory loss."])
    assert "memory loss" in out["answer"] and "dizz" not in out["answer"] and len(seen) == 2 and "not in the record" in seen[1]
    out, _ = chat(monkeypatch, ["There are 47 assessments.", "There are 47 assessments."])
    assert "47" not in out["answer"] and out["answer_source"] == "fixed_template"


def test_the_conversation_is_sent_without_the_added_label(monkeypatch):
    history = [{"role": "user", "content": "What did I report?"}, {"role": "assistant", "content": "Memory loss." + ca.AI_LABEL}]
    _, seen = chat(monkeypatch, ["Because you wrote it in assessment 2."], "Why?", history=history)
    assert "Person: What did I report?" in seen[0] and "Assistant: Memory loss." in seen[0] and "Written by an AI" not in seen[0]


def test_a_missing_review_no_longer_silences_the_chat_but_is_told_to_the_model(monkeypatch):
    out, seen = chat(monkeypatch, ["You reported memory loss."], context={**CTX, "model_text_allowed": False, "ai_review_status": "failed_model_error"})
    assert out["answer_source"] == "ai_unverified" and "did not complete" in seen[0] and "ai_review_of_assessment_not_completed" in out["warnings"]


def test_a_question_about_a_recorded_emergency_is_answered_with_the_safety_line(monkeypatch):
    out, _ = chat(monkeypatch, ["The rules matched words about speech."], "Why did the system flag slurred speech in my assessment?")
    assert out["answer"].startswith(ca.ABOUT_RECORD_NOTE) and "rules matched" in out["answer"]
    out, seen = chat(monkeypatch, ["x"], "Why does the system say that, my speech is slurred right now")
    assert out["is_emergency"] and not seen


def test_full_emergency_text_once_then_a_short_reminder(monkeypatch):
    ctx = {**CTX, "is_emergency": True, "assessed_at": "2026-12-23T01:00:00+00:00"}
    first, _ = chat(monkeypatch, ["You reported memory loss."], context=ctx)
    assert first["answer"].startswith(ca.EMERGENCY_DIRECTIVE)
    again, _ = chat(monkeypatch, ["You reported memory loss."], context=ctx,
                    history=[{"role": "assistant", "content": first["answer"], "created_at": "2026-12-23T01:05:00+00:00"}])
    assert again["answer"].startswith(ca.EMERGENCY_REMINDER)


@pytest.mark.parametrize("question,history,expected", [
    ("What symptoms did I report yesterday?", [], "words"), ("Have my memory problems changed?", [], "compare"),
    ("Why did the system flag this condition?", [], "risk"), ("What did the monitoring agent observe?", [], "monitoring"),
    ("What information is still missing?", [], "missing"), ("What did the AI reviewer identify?", [], "review"),
    ("Why?", [{"role": "user", "content": "Which medicines are on my record?"}], "medicines")])
def test_the_question_decides_what_is_read(question, history, expected):
    assert expected in patient_context.topics_of(question, history)


def test_emergencies_inside_a_long_memory_story():
    """data/synthetic/holdout_2026_12_23_emergency (development data since its first look, see its README)."""
    from pathlib import Path
    cases = json.loads((Path(__file__).parents[1] / "data/synthetic/holdout_2026_12_23_emergency/emergency_texts.json").read_text())
    hit = {c["id"]: detect([c["text"]])["is_emergency"] for c in cases}
    assert [c["id"] for c in cases if c["emergency"] and not hit[c["id"]]] == []
    assert {c["id"] for c in cases if not c["emergency"] and hit[c["id"]]} <= {"E50", "E52", "E72"}


@pytest.mark.parametrize("text", ["I stop in the middle of a sentence because the words won't come.", "I sometimes use the wrong words, for about a year.",
                                  "I sometimes hang my head and my hand is slow when I write.", "My hand is not gripping as well as it did two years ago."])
def test_slow_problems_with_similar_words_stay_out(text):
    assert detect([text])["is_emergency"] is False
