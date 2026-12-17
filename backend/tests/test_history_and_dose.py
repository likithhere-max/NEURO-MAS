"""SYNTHETIC inputs. The dose limit below is made up to test the code; it is not a real reference."""
import json

import pytest
from fastapi.testclient import TestClient

from app.api.routes import patients, reports
from app.main import app
from app.services.auth import get_current_user
from app.services.dose_check import check_doses, load_reference, times_per_day
from app.services.medication_checks import spelling_suggestions
from app.services.report_intake import match_conditions
from scripts.make_synthetic_reports import pdf_bytes
from tests.test_workflow_routes import FakeClient


@pytest.fixture
def api(monkeypatch):
    db = {"patients": [{"id": "p1", "full_name": "Ravi Kumar", "age": 60, "sex": "male"}]}
    for mod in (patients, reports):
        monkeypatch.setattr(mod, "get_authed_client", lambda token: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u1", "_access_token": "t"}
    yield TestClient(app), db
    app.dependency_overrides.clear()


def test_history_matches_only_the_patients_own_confirmed_conditions():
    got = match_conditions(["Known case of Parkinson's disease", "Family history of epilepsy", "No history of migraine",
                            "Suspected multiple sclerosis", "TIA in 2024", "met et al"])
    assert [m["preferred_name"] for m in got] == ["Parkinson's disease", "Transient ischemic attack"]


def test_report_history_reaches_the_condition_list_once_and_identity_is_enforced(api):
    client, db = api
    text = ["Patient Name: Asha Rao", "Report date: 14/11/2026", "Sodium: 140 mmol/L", "Past medical history: epilepsy"]
    r = client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(text)).json()
    value = {k: r["values"][0][k] for k in ("metric", "value", "page", "line", "source_text", "match_score", "method")}
    body = {"sha256": "a" * 64, "filename": "a.pdf", "report_date": "2026-11-14", "values": [value],
            "history": r["history"], "identity": {"name": "Asha Rao"}}
    refused = client.post("/api/v1/patients/p1/reports", json=body)
    assert refused.status_code == 409 and not db.get("metric_readings")
    res = client.post("/api/v1/patients/p1/reports", json={**body, "confirm_identity": True})
    assert res.status_code == 200 and res.json()["conditions_added"] == 1
    assert db["conditions"][0]["disease_id"] == "NEURO-EPI-001"
    record = db["observations"][0]["payload"]
    assert record["identity_confirmed_despite_mismatch"] and record["values"][0]["method"] == "pdf_text"

    again = {**body, "sha256": "b" * 64, "confirm_identity": True}
    assert client.post("/api/v1/patients/p1/reports", json=again).status_code == 409      # same results, other file
    res = client.post("/api/v1/patients/p1/reports", json={**again, "confirm_duplicate": True})
    assert (res.json()["saved"], res.json()["already_on_file"], res.json()["conditions_added"]) == (0, 1, 0)
    assert len(db["metric_readings"]) == 1


def test_medication_history_start_stop_and_date_checks(api):
    client, db = api
    url = "/api/v1/patients/p1/medications"
    mid = client.post(url, json={"name": "Levodopa 100 mg", "schedule": "1-0-1", "started_on": "2026-01-10"}).json()["id"]
    assert client.patch(f"{url}/{mid}", json={"stopped_on": "2025-01-01"}).status_code == 422
    assert client.patch(f"{url}/{mid}", json={"stopped_on": "2999-01-01"}).status_code == 422
    assert client.patch(f"{url}/nope", json={"stopped_on": "2026-02-01"}).status_code == 404
    assert client.patch(f"{url}/{mid}", json={"stopped_on": "2026-02-01"}).status_code == 200
    row = client.get(url).json()[0]
    assert row["active"] is False and (row["started_on"], row["stopped_on"]) == ("2026-01-10", "2026-02-01")
    client.post(url, json={"name": "Aspirin"})
    assert "started_on" not in db["medications"][-1]      # works before the migration


def test_dose_answers_unknown_unless_everything_is_clear(tmp_path):
    ref_file = tmp_path / "ref.json"
    ref_file.write_text(json.dumps({"entries": [
        {"ingredient": "levodopa", "max_daily_mg": 250, "source": "TEST", "reviewed_by": "test"},
        {"ingredient": "aspirin", "max_daily_mg": 100, "source": "", "reviewed_by": ""}]}))
    ref = load_reference(str(ref_file))
    assert set(ref) == {"levodopa"}                        # unreviewed entries are ignored
    run = lambda name, schedule, age=60, r=ref: check_doses([{"name": name, "schedule": schedule}], r, age)[0]
    assert run("Levodopa 100 mg", "1-0-1")["status"] == "within_reference"
    assert run("Syndopa 100 mg", "tds")["status"] == "above_reference"
    for case in (run("Levodopa", "bd"), run("Levodopa 100 mg", "as needed"), run("Levodopa 100 mg", "bd", age=9),
                 run("Aspirin 75 mg", "od"), run("Levodopa 100 mg", "bd", r={}), run("Levodopa 100/25 mg", "bd")):
        assert case["status"] == "unknown" and case["reason"]
    assert times_per_day("every 8 hours") == 3 and times_per_day("twice weekly") is None


def test_misspelling_is_suggested_not_assumed():
    assert spelling_suggestions(["Haloperidl 5 mg", "Haloperidol", "Vitamin D"]) == {"Haloperidl 5 mg": "haloperidol"}
