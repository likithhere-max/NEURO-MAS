"""Faults seen in the demo state and fixed on 17 December 2026. Developer-written sentences; not clinical validation."""
import pytest

from app.services.clinical_rules import detect_emergency, detect_emergency_detailed
from app.services.report_intake import extract
from app.services.report_text import Page


@pytest.mark.parametrize("text", [
    # plain wording the first set of rules missed
    "She has a fever and a stiff neck.",
    "He is having a fit that will not stop.",
    "I want to kill myself.",
    "I don't want to live anymore.",
    "I am thinking about suicide.",
    "I can't stop vomiting after I hit my head.",
    "After I hit my head I keep vomiting.",
    # a "no" or "not" about something else used to silence the warning
    "I have no idea why my face is drooping.",
    "I'm not feeling well and my face is drooping.",
    "No pain and my left arm suddenly went weak.",
    "No one is home and I can't breathe.",
    "Not a joke, I want to end my life.",
    "Without any warning she had a seizure and it has not stopped.",
    "I have never had the worst headache of my life until now.",
])
def test_emergency_wording_alerts(text):
    assert detect_emergency([text])[0] is True


@pytest.mark.parametrize("text", [
    "No facial drooping and no slurred speech.",
    "There is no facial drooping and slurred speech.",
    "He denies slurred speech and facial drooping.",
    "She has no weakness, speech is normal.",
    "No one-sided facial drooping.",
    "There were no warning signs such as facial drooping.",
    "I have never had a seizure.",
    "I do not want to die.",
    "I don't want to live in this flat.",
    "I do not have a fever or a stiff neck.",
    "No thoughts of suicide.",
    "My neck is stiff from working on the laptop.",
    "I had a fit of laughing for 5 minutes.",
])
def test_denials_and_ordinary_sentences_do_not_alert(text):
    assert detect_emergency([text])[0] is False


def test_a_suppressed_match_is_still_reported():
    assert detect_emergency_detailed(["No facial drooping."])["negated"]


def _values(line):
    return {v["metric"]: v for v in extract([Page(1, line, "pdf_text", None)])["values"]}


@pytest.mark.parametrize("line", [
    "Sodium valproate 500 mg", "Calcium 500 mg", "Folic acid 5 mg", "Vitamin B12 1500 mcg",
    "Vitamin D3 60000 IU", "Potassium chloride 600 mg",
])
def test_a_medicine_dose_is_not_read_as_a_blood_result(line):
    assert _values(line) == {}


@pytest.mark.parametrize("line,metric,value", [
    ("Calcium 9.4 mg/dL", "calcium_mg_dl", 9.4), ("Calcium: 9.4 mg%", "calcium_mg_dl", 9.4),
    ("Haemoglobin 13.5 gm%", "hemoglobin_g_dl", 13.5), ("Haemoglobin 13.5 g%", "hemoglobin_g_dl", 13.5),
    ("Haemoglobin 13.5 gm/dl", "hemoglobin_g_dl", 13.5), ("Vitamin B12 350 pg/mL", "vitamin_b12_pg_ml", 350),
])
def test_real_results_are_still_read(line, metric, value):
    found = _values(line)[metric]
    assert found["value"] == pytest.approx(value) and found["saveable"]
