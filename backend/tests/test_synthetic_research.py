"""Research models: training, safe loading, abstention, and that they cannot influence care."""
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.services import diagnosis_model, research_sandbox, symptom_features, synthetic_research
from app.services.auth import get_current_user
from ml.research import train
from ml.synthetic import build
from tests.test_seven_agents_e2e import _save_report, system   # noqa: F401  (pytest fixture)

SHIPPED = Path(__file__).resolve().parents[1] / "ml" / "research_artifacts"


@pytest.fixture
def channel(monkeypatch):
    """The shipped models, with the patient-workflow channel switched on."""
    monkeypatch.setattr(get_settings(), "synthetic_research_enabled", True)
    monkeypatch.setattr(get_settings(), "synthetic_research_dir", str(SHIPPED))


def test_off_by_default():
    assert type(get_settings()).model_fields["synthetic_research_enabled"].default is False


def test_every_shipped_model_is_synthetic_documented_and_loads():
    for task in train.TASKS:
        bundle, card, reason = synthetic_research.load(task)
        assert reason is None, (task, reason)
        assert card["data_kind"] == bundle["data_kind"] == "synthetic" and card["label"].startswith("SYNTHETIC")
        assert card["limitations"] and card["hardware"]["device"] == "cpu" and card["datasets"][0]["seed"]
        if task != "clustering":
            assert set(card["evaluation"]) >= {"test", "shifted"}
            assert card["evaluation"]["test"]["confusion_matrix"]
            assert card.get("candidates_on_selection_set") or card.get("feature_search")
            # nothing with uncalibrated scores is served
            assert card["calibration_method"] and card["evaluation"]["test"]["expected_calibration_error"] <= 0.1


def test_real_data_channel_still_refuses_synthetic_models():
    bundle, reason = diagnosis_model.load(str(SHIPPED / "symptom_pattern"))
    assert bundle is None and "synthetic" in reason


def test_small_training_run_from_scratch(tmp_path):
    build.build(tmp_path / "data", scale=0.15)
    cards = train.run(tmp_path / "data", tmp_path / "out", only=["progression", "medication_response"])
    assert [c["task"] for c in cards] == ["progression", "medication_response"]
    assert not list((tmp_path / "out").rglob("TRAINING"))
    (tmp_path / "data" / "longitudinal.csv.gz").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="manifest"):
        train.run(tmp_path / "data", tmp_path / "out2")


def test_tampered_retired_and_gated_models_are_not_run(tmp_path, monkeypatch):
    shutil.copytree(SHIPPED, tmp_path / "m")
    monkeypatch.setattr(get_settings(), "synthetic_research_dir", str(tmp_path / "m"))
    (tmp_path / "m" / "progression" / "model.joblib").write_bytes(b"not a model")
    assert synthetic_research.load("progression")[2] == "model_file_does_not_match_its_card"
    (tmp_path / "m" / "RETIRED.json").write_text('["anomaly"]')
    assert synthetic_research.load("anomaly")[2] == "retired"
    path = tmp_path / "m" / "symptom_pattern" / "model_card.json"
    card = json.loads(path.read_text())
    card["quality_gate"]["passed"] = False
    path.write_text(json.dumps(card))
    assert synthetic_research.load("symptom_pattern")[2] == "failed_quality_gate"


def test_symptom_extraction_keeps_unknown_apart_from_denied():
    got = symptom_features.extract([{"modality": "symptom", "name": "symptom", "severity": "severe",
                                     "free_text": "My head hurts and I feel sick for 3 weeks. No dizziness."}])
    assert got["recognised_symptoms"] == ["headache", "nausea"] and got["denied_symptoms"] == ["dizziness"]
    assert got["values"]["duration_weeks"] == 3 and got["values"]["severity"] == 8
    assert "falls" not in got["values"] and got["provenance"]["headache"] == "stated_text"


@pytest.mark.parametrize("text", ["", "I feel odd", "my head hurts", "qwerty zxcv asdf"])
def test_too_little_information_abstains(channel, text):
    result = synthetic_research.symptom_pattern(symptom_features.extract([{"free_text": text}]))
    assert result["status"] == "abstained" and "ranked" not in result


def test_predictions_carry_uncertainty_and_reasons(channel):
    result = synthetic_research.symptom_pattern(symptom_features.extract(
        [{"free_text": "My head hurts, bright light bothers me and I have nausea"}]))
    assert result["status"] == "predicted" and result["ranked"][0]["pattern"] == "episodic_headache"
    assert 0 < result["ranked"][0]["probability"] < 1 and result["because_of"] and "not a diagnosis" in result["note"]


def test_series_estimates_need_known_direction_and_history(channel):
    stamps = [f"2026-0{1 + i // 4}-{1 + 7 * (i % 4):02d}T00:00:00Z" for i in range(20)]
    out = synthetic_research.series_estimates({"mystery_index": (stamps, list(range(20))),
                                               "symptom_severity": (stamps[:4], [3, 3, 4, 3]),
                                               "tremor_severity": (stamps, [3, 3.4, 2.8, 3.2, 3.1, 3.5, 3.7, 3.4, 4.2, 4.0, 4.6, 4.5, 5.1, 5.0, 5.6, 5.4,
                                                                  6.1, 6.0, 6.5, 6.6])})
    assert out["mystery_index"]["status"] == "abstained"
    assert out["symptom_severity"]["anomaly"]["status"] == "abstained"
    assert out["tremor_severity"]["progression"]["status"] == "predicted"
    assert out["tremor_severity"]["progression"]["course"] == "worsening"
    assert out["tremor_severity"]["risk_escalation"]["status"] == "abstained"      # sleep, adherence not recorded


def test_unavailable_model_is_reported_not_hidden(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "synthetic_research_enabled", True)
    monkeypatch.setattr(get_settings(), "synthetic_research_dir", str(tmp_path))
    out = synthetic_research.signal("symptoms", features=symptom_features.extract([]))
    assert out["status"] == "unavailable" and out["reason"] == "not_trained"


def _assess(client):
    res = client.post("/api/v1/workflows/symptom-assessment/p1",
                      json={"free_text": "My hand shakes at rest, I move slowly, and today my face is drooping."})
    assert res.status_code == 200, res.text
    return res.json()["workflow"]


def _care(wf, db, mail):
    """Everything that reaches care."""
    agents = wf["agent_results"]
    return {"emergency": wf["is_emergency"], "consensus": wf.get("consensus"),
            "actions": sorted((a["action_type"], a["status"]) for a in db["actions"]),
            "alerts": sorted(re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "<id>", a["reason"]) for a in db["alerts"]),
            "messages": len(mail),
            "findings": {n: r["findings"] for n, r in agents.items() if n != "data_intake_agent"},
            "risk": agents["risk_stratification_agent"]["raw_payload"].get("factors"),
            "confidence": {n: r["confidence"] for n, r in agents.items()}}


def test_research_models_change_nothing_and_are_never_stored(system, monkeypatch, channel):
    client, db, mail = system
    _save_report(client)
    monkeypatch.setattr(get_settings(), "synthetic_research_enabled", False)
    off = _care(_assess(client), db, mail)

    for table in ("actions", "alerts", "notifications", "workflows", "observations", "agent_event_log", "symptom_assessments"):   # both runs start without a history
        db.pop(table, None)
    mail.clear()
    monkeypatch.setattr(get_settings(), "synthetic_research_enabled", True)
    on_wf = _assess(client)
    assert _care(on_wf, db, mail) == off
    assert on_wf["agent_results"]["data_intake_agent"]["raw_payload"]["structured_features"]["provenance"]
    # Patients can read their own stored records and workflow responses, so research output must be in neither.
    assert "synthetic_research" not in json.dumps([on_wf, db], default=str)
    assert all("SYNTHETIC" not in m for m in mail)


def _as_role(monkeypatch, db, role):
    from app.api.routes import research_models as routes
    from tests import test_seven_agents_e2e as seven
    monkeypatch.setattr(routes, "get_authed_client", lambda *a, **k: seven.Client(db))
    db["profiles"] = [{"id": "doctor-user", "role": role}]


def test_research_signal_is_for_clinicians_and_writes_nothing(system, monkeypatch, channel):
    client, db, mail = system
    _as_role(monkeypatch, db, "clinician")
    url = "/api/v1/patients/p1/research-signal"
    assert client.get(url).json()["diagnosis"]["reason"] == "no saved symptom assessment yet"

    _save_report(client)
    _assess(client)
    before = json.dumps(db, default=str, sort_keys=True)
    body = client.get(url).json()
    assert body["enabled"] and body["diagnosis"]["label"].startswith("SYNTHETIC")
    assert "rest_tremor" in body["diagnosis"]["recorded"]["symptoms"]
    assert body["series"]["metrics"]["gait_speed_m_s"]
    assert json.dumps(db, default=str, sort_keys=True) == before and not any("SYNTHETIC" in m for m in mail)
    assert client.get("/api/v1/patients/nobody/research-signal").status_code == 404

    monkeypatch.setattr(get_settings(), "synthetic_research_enabled", False)
    assert client.get(url).json() == {"enabled": False, "diagnosis": None, "series": None}

    for role in ("patient", "caregiver"):
        _as_role(monkeypatch, db, role)
        assert client.get(url).status_code == 403


def test_chat_never_receives_research_output(system, monkeypatch, channel):
    from app.services import chat_assistant
    client, db, mail = system
    _save_report(client)
    client.post("/api/v1/workflows/symptom-assessment/p1", json={"free_text": "My hand shakes at rest and I am stiff."})
    for w in db["workflows"]:              # the chat asks the model only about an assessment whose AI review completed
        w["result_json"]["verification"] = {"outcome": "PASS", "ai": {"status": "completed"}}
    prompts = []

    def capture(prompt, schema, **kw):
        prompts.append(prompt)
        return schema(answer="ok")

    monkeypatch.setattr(chat_assistant, "generate_structured", capture)
    client.post("/api/v1/patients/p1/chat", json={"message": "what did you find?"})
    assert prompts and "SYNTHETIC" not in prompts[0] and "movement_slowing" not in prompts[0]


def test_registry_and_sandbox_api(channel):
    client = TestClient(app)
    assert client.get("/api/v1/model-registry").status_code in (401, 403)
    assert client.post("/api/v1/research-sandbox/anomaly", json={}).status_code in (401, 403)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        models = {m["id"]: m for m in client.get("/api/v1/model-registry").json()["models"]}
        assert models["symptom_pattern"]["state"] == "RESEARCH_ONLY" and models["symptom_pattern"]["metrics"]["test"]
        assert models["diagnosis"]["state"] == "NOT_TRAINED"
        for task in train.TASKS:
            r = client.post(f"/api/v1/research-sandbox/{task}", json={"example": 1})
            assert r.status_code == 200 and r.json()["result"], (task, r.text)
        assert client.post("/api/v1/research-sandbox/nope", json={}).status_code == 404
        assert client.post("/api/v1/research-sandbox/anomaly", json={"text": "x"}).status_code == 422
        assert client.post("/api/v1/research-sandbox/anomaly", json={"example": -1}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_sandbox_is_repeatable():
    assert research_sandbox.run("symptom_pattern", 9) == research_sandbox.run("symptom_pattern", 9)


def test_neural_trainer_on_cpu_or_gpu(tmp_path):
    pytest.importorskip("torch")
    from ml.research import gpu_train
    build.build(tmp_path / "data", scale=0.05)
    gpu_train.main(["--data", str(tmp_path / "data"), "--out", str(tmp_path / "runs"), "--epochs", "2"])
    report = json.loads((tmp_path / "runs" / "REPORT.json").read_text())
    assert report["hardware"]["device"] in ("cpu", "cuda") and len(report["tasks"]) == 5
