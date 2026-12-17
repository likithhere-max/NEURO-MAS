"""Monitoring counts outcomes, warns on drift, and keeps nothing that could identify a person."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import model_monitor, symptom_features, synthetic_research
from app.services.auth import get_current_user
from tests.test_seven_agents_e2e import system   # noqa: F401  (pytest fixture)
from tests.test_synthetic_research import _as_role, channel   # noqa: F401  (pytest fixture)


@pytest.fixture(autouse=True)
def fresh():
    model_monitor.reset()
    yield
    model_monitor.reset()


def test_counts_outcomes_without_keeping_what_was_said(channel):
    words = "My hand trembles at rest and I feel stiff, Mrs Zylberberg wrote."
    synthetic_research.symptom_pattern(symptom_features.extract(words))
    seen = model_monitor.snapshot()
    (model,) = seen["models"]
    assert model["model"] == "symptom_pattern" and model["requests"] == 1 and model["version"]
    text = json.dumps(seen).lower()
    assert "zylberberg" not in text and "trembl" not in text and "tremor" not in text


def test_reason_codes_are_from_a_fixed_list():
    codes = {code for _, code in model_monitor.REASON_CODES} | {"other"}
    for reason in ("inputs unlike anything the model was trained on: slope", "not confident enough",
                   "fewer than 2 recognised symptoms", "needs sleep_hours as well", "a new sentence about p1"):
        assert model_monitor.reason_code(reason) in codes
    assert model_monitor.reason_code("model_unreadable") == "model_unreadable"
    assert model_monitor.reason_code(None) is None


def test_drift_warning_needs_enough_calls_and_a_high_share():
    for _ in range(20):
        model_monitor.record("anomaly", "1", "abstained", "inputs unlike anything the model was trained on: slope")
    assert not model_monitor.snapshot()["models"][0]["drift_warning"]      # too few calls to say
    for _ in range(20):
        model_monitor.record("anomaly", "1", "predicted")
    assert model_monitor.snapshot()["models"][0]["drift_warning"]
    model_monitor.reset()
    for i in range(100):
        model_monitor.record("anomaly", "1", "abstained" if i < 5 else "predicted",
                             "inputs unlike anything the model was trained on: slope" if i < 5 else None)
    assert not model_monitor.snapshot()["models"][0]["drift_warning"]


def test_endpoint_is_for_clinicians_and_ignores_the_sandbox(system, monkeypatch, channel):
    client, db, _ = system
    _as_role(monkeypatch, db, "clinician")
    client.post("/api/v1/research-sandbox/anomaly", json={"example": 1})
    body = client.get("/api/v1/model-monitoring").json()
    assert body["use"]["models"] == []
    assert body["health"] and all(m["usable"] for m in body["health"]), body["health"]
    assert "/" not in json.dumps(body["health"])      # nothing about where the server keeps them
    for role in ("patient", "caregiver"):
        _as_role(monkeypatch, db, role)
        assert client.get("/api/v1/model-monitoring").status_code == 403
    app.dependency_overrides.clear()
    assert TestClient(app).get("/api/v1/model-monitoring").status_code in (401, 403)
