"""Text nobody could interpret must not come back as reassurance."""
import asyncio

import pytest

from app.orchestrator.orchestrator import run_workflow
from app.schemas.patient_state import PatientState


def _run(text):
    return asyncio.run(run_workflow(
        patient_id="p", trigger_reason="patient_symptom_assessment",
        input_payload={"symptoms": [{"name": "patient-reported symptoms (verbatim)", "free_text": text}],
                       "medication_logs": [], "wearable": {}, "vitals": {}, "caregiver_notes": None},
        patient_state=PatientState(patient_id="p")))


@pytest.mark.parametrize("text", ["asdf qwerty zzz", "things have been a bit off with dad lately",
                                  "my cup keeps rattling on the saucer"])
def test_unreadable_text_is_not_reported_as_low_risk(text):
    risk = _run(text).agent_results["risk_stratification_agent"]
    assert risk.raw_payload["insufficient_information"] is True
    assert "insufficient_information_to_assess_risk" in risk.warnings
    assert "not mean the risk is low" in risk.reasoning_summary


def test_the_flag_never_hides_an_emergency():
    state = _run("sudden face drooping and cannot speak")
    assert state.is_emergency is True
