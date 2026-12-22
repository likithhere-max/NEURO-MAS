"""Emergency wording must reach the person even when the language model is down, slow or blocked."""
import asyncio

import pytest

import app.api.routes.workflows as wf_routes
from app.core import privacy
from tests.test_workflow_routes import client, setup  # noqa: F401  (fake database fixture)

URL = "/api/v1/workflows/symptom-assessment/pat1"
URGENT = "sudden face drooping and I cannot speak"


def _model(monkeypatch, behaviour):
    async def fake(payload):
        if behaviour == "down":
            raise wf_routes.SymptomExtractionError("the language model call failed.")
        await asyncio.sleep(5)
    monkeypatch.setattr(wf_routes, "extract_symptom_profile", fake)


@pytest.mark.parametrize("behaviour", ["down", "hangs"])
def test_urgent_wording_is_flagged_without_the_model(setup, monkeypatch, behaviour):  # noqa: F811
    _model(monkeypatch, behaviour)
    monkeypatch.setattr(wf_routes, "EMERGENCY_EXTRACTION_BUDGET_S", 0.05)
    r = client.post(URL, json={"free_text": URGENT})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["workflow"]["is_emergency"] is True and r.json()["extraction_available"] is False


def test_urgent_wording_in_a_follow_up_answer_is_not_lost(setup, monkeypatch):  # noqa: F811
    _model(monkeypatch, "down")
    r = client.post(URL, json={"free_text": "I do not feel right", "associated_symptoms_answer": "I cannot breathe"})
    assert r.status_code == 200 and r.json()["workflow"]["is_emergency"] is True


def test_urgent_wording_is_flagged_when_external_ai_is_blocked(setup, monkeypatch):  # noqa: F811
    monkeypatch.setattr(privacy, "decide", lambda kind: privacy.Decision(False, "blocked_for_test", "disabled", True))
    r = client.post(URL, json={"free_text": URGENT})
    assert r.status_code == 200 and r.json()["workflow"]["is_emergency"] is True


def test_other_failures_stay_errors_and_say_to_seek_care(setup, monkeypatch):  # noqa: F811
    _model(monkeypatch, "down")
    monkeypatch.setattr(wf_routes.get_settings(), "symptom_reader_fallback", False)      # no reader at all
    db = setup[0]
    db["patients"] = [{**db["patients"][0], "user_id": "u", "external_ai_consent": True, "external_ai_consent_by": "u",
                       "external_ai_consent_at": "2026-12-22T00:00:00+00:00"}]
    r = client.post(URL, json={"free_text": "my hand shakes a little"})
    assert r.status_code == 502 and "seek urgent care" in r.json()["detail"]


def test_the_stream_warns_before_the_analysis(setup, monkeypatch):  # noqa: F811
    _model(monkeypatch, "down")
    body = client.post(URL + "/stream", json={"free_text": URGENT}).text
    first = [line for line in body.splitlines() if line.startswith("data:")][0]
    assert '"urgent"' in first


def test_a_long_history_does_not_crash_the_assessment(setup, monkeypatch):  # noqa: F811
    from app.schemas.symptom_assessment import ExtractedSymptomProfile

    async def fake(payload):
        return ExtractedSymptomProfile()
    monkeypatch.setattr(wf_routes, "extract_symptom_profile", fake)
    long_text = "My hand shakes when resting. " * 300                      # about 8,700 characters
    r = client.post(URL, json={"free_text": long_text + " Today I cannot breathe."})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["workflow"]["is_emergency"] is True


def test_oversized_text_is_refused_with_a_clear_422(setup):  # noqa: F811
    assert client.post(URL, json={"free_text": "a" * 20_001}).status_code == 422
    assert client.post(URL, json={"free_text": "x", "onset_answer": "a" * 2_001}).status_code == 422
