"""Live progress stream, clustering and report medicine/symptom persistence."""
import json

import numpy as np
from fastapi.testclient import TestClient

from app.api.routes import cohort, reports, workflows
from app.main import app
from app.ml.clustering import cluster
from app.services.auth import get_current_user
from app.schemas.symptom_assessment import ExtractedSymptomProfile
from tests.test_workflow_routes import FakeClient, setup  # noqa: F401


def test_stream_reports_every_agent_then_the_result(setup, monkeypatch):  # noqa: F811
    async def fake_extract(payload):
        return ExtractedSymptomProfile.model_validate({"symptoms": []})
    monkeypatch.setattr(workflows, "extract_symptom_profile", fake_extract)
    r = TestClient(app).post("/api/v1/workflows/symptom-assessment/pat1/stream", json={"free_text": "mild headache"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    items = [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]
    assert items[-1]["event"] == "result" and items[-1]["data"]["workflow"]["patient_id"] == "pat1"
    started = {i["agent"] for i in items if i["event"] == "agent_started"}
    finished = {i["agent"] for i in items if i["event"] == "agent_completed"}
    assert started == finished == set(items[-1]["data"]["workflow"]["agent_results"])
    assert "headache" not in json.dumps(items[:-1]), "progress events carry no patient text"


def test_stream_reports_errors(setup):  # noqa: F811
    r = TestClient(app).post("/api/v1/workflows/symptom-assessment/nobody/stream", json={"free_text": "x"})
    assert '"status": 404' in r.text


def test_cluster_finds_two_real_groups_and_abstains_otherwise():
    rng = np.random.default_rng(0)
    pts = {f"p{i}": {"age": float(rng.normal(40 if i < 12 else 75, 3)), "tremor": float(rng.normal(1 if i < 12 else 6, .4))}
           for i in range(24)}
    r = cluster(pts)
    assert r["status"] == "assessed" and r["k"] == 2 and r["stability_ari"] > 0.9
    assert sorted(g["size"] for g in r["groups"]) == [12, 12]
    assert cluster({k: pts[k] for k in list(pts)[:5]})["status"] == "abstained"
    noise = {f"p{i}": {f"f{j}": float(rng.normal()) for j in range(6)} for i in range(60)}
    assert cluster(noise)["status"] == "abstained"


def test_cohort_is_clinician_only(monkeypatch):
    db = {"profiles": [{"id": "u", "role": "patient"}]}
    monkeypatch.setattr(cohort, "get_authed_client", lambda t: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        c = TestClient(app)
        assert c.get("/api/v1/cohort/clusters").status_code == 403
        db["profiles"][0]["role"] = "clinician"
        assert c.get("/api/v1/cohort/clusters").json()["status"] == "abstained"
    finally:
        app.dependency_overrides.clear()


def test_report_medicines_and_symptoms_are_saved_without_duplicates(monkeypatch):
    db = {"patients": [{"id": "p1"}], "medications": [{"patient_id": "p1", "name": "Metformin 500 mg"}]}
    monkeypatch.setattr(reports, "get_authed_client", lambda t: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        c = TestClient(app)
        body = {"sha256": "b" * 64, "filename": "r.pdf", "report_date": "2026-01-02",
                "medications": ["metformin 500 MG", "Levodopa 100 mg"], "symptoms": ["tremor at rest"]}
        r = c.post("/api/v1/patients/p1/reports", json=body).json()
        assert (r["saved"], r["medications_added"], r["symptoms_added"]) == (0, 1, 1)
        assert len(db["medications"]) == 2 and not db.get("metric_readings")
        assert c.post("/api/v1/patients/p1/reports", json={**body, "sha256": "c" * 64, "medications": [], "symptoms": []}).status_code == 422
    finally:
        app.dependency_overrides.clear()
