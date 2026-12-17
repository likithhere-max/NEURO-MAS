"""Made-up names and limits: they test the handling of supplied files, not any medical fact."""
import json
from datetime import date

from app.core.config import get_settings
from app.services.clinical_rules import canonical_drug_names
from app.services.ddi import DDIChecker, SnapshotSource
from app.services.dose_check import check_doses, load_reference
from app.services.medication_checks import check_class_allergies
from app.services.medication_files import dose_reference_info

ENTRY = {"ingredient": "levodopa", "max_daily_mg": 250, "source": "TEST", "reviewed_by": "test"}


def _ref(tmp_path, **over):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"version": "1", "reviewed_at": "2026-01-01", "entries": [ENTRY], **over}))
    return str(path)


def test_reference_status(tmp_path):
    today = date(2026, 6, 1)
    assert dose_reference_info("")["status"] == "not_configured"
    assert dose_reference_info(str(tmp_path / "no.json"))["status"] == "invalid"
    assert dose_reference_info(_ref(tmp_path), today)["status"] == "current"
    assert dose_reference_info(_ref(tmp_path, max_age_days=30), today)["status"] == "outdated"
    assert dose_reference_info(_ref(tmp_path, max_age_days=99999), date(2029, 1, 1))["status"] == "outdated"
    for bad in ({"version": ""}, {"reviewed_at": "soon"}, {"reviewed_at": "2030-01-01"}):
        assert dose_reference_info(_ref(tmp_path, **bad), today)["status"] == "undated"
    got = dose_reference_info(_ref(tmp_path, entries=[ENTRY, {"ingredient": "x"}]), today)
    assert got["entries"] == 1 and got["rejected_entries"] == 1 and len(got["sha256"]) == 64
    assert dose_reference_info(_ref(tmp_path, entries=[]), today)["status"] == "invalid"


def test_old_reference_cannot_say_within_and_duplicates_add_up(tmp_path):
    ref = load_reference(_ref(tmp_path))
    one = [{"name": "Levodopa 100 mg", "schedule": "bd"}]
    assert check_doses(one, ref, 60)[0]["status"] == "within_reference"
    assert check_doses(one, ref, 60, "outdated")[0]["status"] == "unknown"
    two = check_doses(one + [{"name": "Syndopa 100 mg", "schedule": "bd"}], ref, 60)
    assert [r["status"] for r in two] == ["above_reference"] * 2 and two[0]["total_daily_mg"] == 400


def test_supplied_brand_names_need_provenance(tmp_path, monkeypatch):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"brands": {"zzbrand": ["alpha", "beta"]}}))
    monkeypatch.setattr(get_settings(), "medication_names_path", str(path))
    assert "alpha" not in canonical_drug_names("Zzbrand 10 mg")
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"version": "1", "source": "TEST", "reviewed_by": "t",
                                "brands": {"zzbrand": ["alpha", "beta"]}}))
    monkeypatch.setattr(get_settings(), "medication_names_path", str(path))
    assert {"alpha", "beta"} <= canonical_drug_names("Zzbrand CR 10 mg")


def test_release_forms_and_class_allergies():
    assert "levetiracetam" in canonical_drug_names("Levipil XL 500 mg")
    assert "clopidogrel" in canonical_drug_names("Clopidogrel bisulfate 75 mg")
    hits = check_class_allergies(["Ibuprofen 400", "Paracetamol"], ["NSAIDs"])
    assert [h["drug"] for h in hits] == ["Ibuprofen 400"]
    assert check_class_allergies(["Ibuprofen"], ["penicillin"]) == []


def test_undated_export_cannot_claim_no_interaction():
    data = {"exhaustive_pairs": True, "drugs": ["x", "y"], "interactions": []}
    assert DDIChecker([SnapshotSource(data=data)]).check(["x", "y"]).pairs[0].status.value == "combination_not_assessed"
