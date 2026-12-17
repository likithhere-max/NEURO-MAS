"""Report upload. All inputs are SYNTHETIC and go through the real PDF reader / OCR / parser."""
import shutil

import pytest
from fastapi.testclient import TestClient

from app.api.routes import reports
from app.main import app
from app.services import report_intake, report_text
from app.services.auth import get_current_user
from scripts.make_synthetic_reports import EDGE, NORMAL, pdf_bytes, png_bytes
from tests.test_workflow_routes import FakeClient

needs_ocr = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")


def _run(data):
    r = report_intake.extract(report_text.read_report(data))
    return r, {v["metric"]: v for v in r["values"]}


def test_normal_report_values_units_ranges_and_provenance():
    r, v = _run(pdf_bytes(NORMAL))
    assert r["report_date"] == "2026-11-14" and r["demographics"] == {"name": "Test Person A", "age": 62, "sex": "female"}
    assert v["vitamin_b12_pg_ml"]["flag"] == "low" and v["vitamin_b12_pg_ml"]["ref_source"] == "report"
    g = v["fasting_glucose_mg_dl"]
    assert g["value"] == pytest.approx(6.9 * 18.016, abs=1e-3) and g["ref_high"] == pytest.approx(5.5 * 18.016, abs=1e-3)
    assert g["flag"] == "high" and g["raw_unit"] == "mmol/L" and "Fasting Blood Sugar" in g["source_text"]
    assert (v["bp_systolic_mmhg"]["value"], v["bp_diastolic_mmhg"]["value"]) == (142, 88)
    assert v["moca_score"]["value"] == 24 and v["vitamin_d_ng_ml"]["value"] == 18
    assert v["sodium_mmol_l"]["flag"] == "within"
    assert r["medications"] == ["Levodopa 100 mg", "Metformin 500 mg"]
    assert r["symptoms"] == ["tremor in right hand at rest", "morning stiffness"]


def test_edge_cases_are_flagged_not_silently_accepted():
    r = report_intake.extract(report_text.read_report(pdf_bytes(EDGE)))
    rows = {}
    for x in r["values"]:
        rows.setdefault(x["metric"], []).append(x)
    assert rows["hemoglobin_g_dl"][0]["value"] == pytest.approx(13.1)
    na = rows["sodium_mmol_l"]
    assert len(na) == 1 and not na[0]["saveable"] and "implausible_value" in na[0]["issues"]   # prose line ignored
    assert len(rows["potassium_mmol_l"]) == 2
    assert all("contradictory_values_in_report" in k["issues"] for k in rows["potassium_mmol_l"])
    assert "unit_missing_assumed_canonical" in rows["calcium_mg_dl"][0]["issues"]
    assert not rows["tsh_miu_l"][0]["saveable"] and "unit_not_recognised" in rows["tsh_miu_l"][0]["issues"]
    assert rows["ldl_mg_dl"][0]["ref_high"] == pytest.approx(2.6 * 38.67, abs=1e-3)


@pytest.mark.parametrize("metric,unit_in,value,expected", [
    ("hba1c_percent", "mmol/mol", 48, 6.543),          # IFCC -> NGSP: 0.09148 * 48 + 2.152
    ("creatinine_mg_dl", "umol/l", 88.42, 1.0),
    ("vitamin_b12_pg_ml", "pmol/l", 148, 200.54),
    ("crp_mg_l", "mg/dl", 0.5, 5.0),
])
def test_unit_conversions(metric, unit_in, value, expected):
    a = report_intake._BY_METRIC[metric]
    assert report_intake._convert(a, value, unit_in) == pytest.approx(expected, abs=0.005)


@pytest.mark.parametrize("text,expected", [("05/03/2026", "2026-03-05"), ("5 Mar 2026", "2026-03-05"),
                                           ("31/02/2026", None), ("01/01/2999", None), ("soon", None)])
def test_dates_are_day_first_and_validated(text, expected):
    assert report_intake.parse_date(text) == expected


@needs_ocr
def test_scanned_image_is_read_by_local_ocr():
    r, v = _run(png_bytes(NORMAL))
    assert v["vitamin_b12_pg_ml"]["value"] == 160 and v["tsh_miu_l"]["value"] == pytest.approx(2.1)
    assert v["hemoglobin_g_dl"]["value"] == pytest.approx(13.1)
    assert all(x["method"] == "ocr" and "read_by_ocr_please_verify" in x["issues"] for x in v.values())


@pytest.mark.parametrize("data", [b"", b"hello world", b"%PDF-1.4 broken"])
def test_unreadable_files_are_refused(data):
    with pytest.raises(report_text.ReportReadError):
        report_text.read_report(data)


@pytest.fixture
def api(monkeypatch):
    db = {"patients": [{"id": "p1", "age": 30, "sex": "male"}]}
    monkeypatch.setattr(reports, "get_authed_client", lambda token: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u1", "_access_token": "t"}
    yield TestClient(app), db
    app.dependency_overrides.clear()


def _save_body(r):
    keep = ("metric", "value", "page", "line", "source_text")
    return {"sha256": r["sha256"], "filename": "r.pdf", "report_date": r["report_date"],
            "values": [{k: v[k] for k in keep} for v in r["values"] if v["saveable"]]}


def test_extract_stores_nothing_then_save_feeds_monitoring_and_blocks_duplicates(api):
    client, db = api
    r = client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(NORMAL)).json()
    assert not db.get("metric_readings") and not db.get("observations")
    assert any("differs" in w for w in r["warnings"]), "another person's report must be called out"

    res = client.post("/api/v1/patients/p1/reports", json=_save_body(r))
    assert res.status_code == 200, res.text
    assert len(db["metric_readings"]) == res.json()["saved"] == len(_save_body(r)["values"])
    assert db["metric_readings"][0]["recorded_at"].startswith("2026-11-14")
    assert db["observations"][0]["payload"]["sha256"] == r["sha256"]

    assert client.post("/api/v1/patients/p1/reports", json=_save_body(r)).status_code == 409
    assert client.get("/api/v1/patients/p1/reports").json()[0]["filename"] == "r.pdf"
    assert client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(NORMAL)).json()["already_saved"] is True


@pytest.mark.parametrize("change", [{"value": 99999}, {"metric": "made_up"}])
def test_server_revalidates_values(api, change):
    client, db = api
    body = {"sha256": "a" * 64, "filename": "x", "report_date": "2026-01-01",
            "values": [{"metric": "sodium_mmol_l", "value": 140, "page": 1, "line": 1, "source_text": "x", **change}]}
    assert client.post("/api/v1/patients/p1/reports", json=body).status_code == 422
    assert not db.get("metric_readings")


def test_unknown_patient_and_oversize_upload(api):
    client, _ = api
    assert client.post("/api/v1/patients/nope/reports/extract", content=b"x").status_code == 404
    assert client.post("/api/v1/patients/p1/reports/extract", content=b"%PDF-" + b"0" * report_text.MAX_BYTES).status_code == 413


def test_failed_save_leaves_nothing_behind(api, monkeypatch):
    client, db = api
    r = client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(NORMAL)).json()
    monkeypatch.setattr(reports, "get_authed_client", lambda token: FakeClient(db, fail=("metric_readings",)))
    assert client.post("/api/v1/patients/p1/reports", json=_save_body(r)).status_code == 500
    assert not db.get("metric_readings") and not db.get("observations")


def test_misread_unit_is_repaired_and_unread_lines_are_listed():
    page = report_text.Page(1, "TSH 2.1 ulU/mL 0.4 - 4.5\nMOoCA 24/30\nAge: 62", "ocr", 0.95)
    r = report_intake.extract([page])
    assert r["values"][0]["saveable"] and r["values"][0]["unit"] == "mIU/L"
    assert r["unread_lines"] == ["page 1: MOoCA 24/30"]


def test_name_missing_fields_allergies_history_and_already_recorded(api):
    client, db = api
    text = ["Patient Name: Mrs. Asha Rao    Age: 30", "Sex: male", "Report date: 14/11/2026", "Sodium: 140 mmol/L",
            "Allergies: penicillin", "Past medical history: migraine"]
    db["patients"][0]["full_name"] = "Ravi Kumar"
    db["metric_readings"] = [{"id": "old", "patient_id": "p1", "metric": "sodium_mmol_l", "value": 140,
                              "recorded_at": "2026-11-14T00:00:00+00:00"}]
    r = client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(text)).json()
    assert r["demographics"]["name"] == "Mrs. Asha Rao" and r["missing"] == []
    assert any("name on the report" in w for w in r["warnings"])
    assert "already_recorded_for_this_date" in r["values"][0]["issues"]
    assert r["allergies"] == ["penicillin"] and r["history"] == ["migraine"]

    body = {"sha256": r["sha256"], "filename": "r.pdf", "report_date": r["report_date"],
            "allergies": r["allergies"], "history": r["history"]}
    res = client.post("/api/v1/patients/p1/reports", json=body)
    assert res.status_code == 200 and res.json()["allergies_added"] == 1
    assert db["allergies"][0]["substance"] == "penicillin"
    saved = client.get("/api/v1/patients/p1/reports").json()[0]
    assert saved["history"] == ["migraine"] and saved["allergies"] == ["penicillin"]
