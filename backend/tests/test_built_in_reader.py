"""The no-network symptom reader used when the language model is unavailable."""
import asyncio

import pytest

import app.api.routes.workflows as wf_routes
from app.ai.gemini_service import ExternalProcessingBlockedError, GeminiServiceError
from app.core.config import get_settings
from app.schemas.symptom_assessment import SymptomAssessmentIn
from app.services import chat_assistant
from app.services.symptom_extraction import extract_with_built_in_reader
from tests.test_workflow_routes import client, setup  # noqa: F401 -- fixture reuse

TEXT = "My right hand shakes when I am resting, I feel stiff and my walking has become slower for 6 months."
URL = "/api/v1/workflows/symptom-assessment/pat1"


def _no_model(monkeypatch, fallback: bool):
    async def fail(payload):
        raise wf_routes.SymptomExtractionError("the language model call failed.")

    monkeypatch.setattr(wf_routes, "extract_symptom_profile", fail)
    monkeypatch.setattr(get_settings(), "symptom_reader_fallback", fallback)


def test_reader_reports_only_what_was_said():
    profile = extract_with_built_in_reader(SymptomAssessmentIn(free_text=TEXT))
    assert {s.name for s in profile.symptoms} == {"resting tremor", "stiffness (rigidity)", "walking or gait changes"}
    assert profile.duration == "for 6 months"
    assert "not a language model" in profile.missing_information[0]


def test_reader_skips_denied_symptoms():
    profile = extract_with_built_in_reader(SymptomAssessmentIn(free_text="I have a headache but no nausea."))
    assert [s.name for s in profile.symptoms] == ["headache"]


def test_reader_returns_none_when_nothing_is_recognised():
    assert extract_with_built_in_reader(SymptomAssessmentIn(free_text="Just checking in today.")) is None


def test_fallback_is_on_by_default_because_consent_is_required(setup, monkeypatch):  # noqa: F811
    """Owner decision 22 Dec 2026: consent for every AI call, so patients without it need the built-in reader."""
    assert type(get_settings()).model_fields["symptom_reader_fallback"].default is True
    assert type(get_settings()).model_fields["require_patient_consent"].default is True
    r = client.post(URL, json={"free_text": TEXT})
    assert r.status_code == 200 and r.json()["extraction_method"] == "built_in_reader"


def test_fallback_runs_the_agents_and_says_how_the_text_was_read(setup, monkeypatch):  # noqa: F811
    _no_model(monkeypatch, fallback=True)
    body = client.post(URL, json={"free_text": TEXT}).json()
    assert body["extraction_method"] == "built_in_reader" and body["extraction_available"] is True
    assert body["workflow"]["agent_results"]["neuro_diagnostic_agent"]["status"] == "completed"


def test_fallback_with_nothing_recognised_still_fails_clearly(setup, monkeypatch):  # noqa: F811
    _no_model(monkeypatch, fallback=True)
    r = client.post(URL, json={"free_text": "Just checking in today."})
    assert r.status_code == 502 and "urgent care" in r.json()["detail"] and "did not recognise" in r.json()["detail"]


def test_emergency_wording_is_flagged_even_if_the_reader_recognises_nothing(setup, monkeypatch):  # noqa: F811
    _no_model(monkeypatch, fallback=True)
    body = client.post(URL, json={"free_text": "My face is drooping and I can't speak"}).json()
    assert body["workflow"]["is_emergency"] is True


@pytest.mark.parametrize("error,expected", [(ExternalProcessingBlockedError("disabled"), "switched off"),
                                            (GeminiServiceError("outage"), "couldn't reach")])
def test_chat_says_whether_the_model_is_switched_off_or_unreachable(monkeypatch, error, expected):
    def fail(*a, **k):
        raise error

    monkeypatch.setattr(chat_assistant, "generate_structured", fail)
    context = {"has_assessment": True, "model_text_allowed": True, "patient": {}, "risk_overall_bucket": "high",
               "diagnostic_candidates": [{"name": "Migraine", "confidence": 0.2}]}
    out = asyncio.run(chat_assistant.answer_patient_question(question="What does it mean?", context=context, history=[]))
    assert expected in out["answer"] and "Migraine" in out["answer"] and "not a diagnosis" in out["answer"]
    assert out["warnings"] == ["gemini_unavailable_used_raw_context_fallback"]
