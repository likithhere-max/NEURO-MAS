from app.agents.medication import MedicationSafetyAgent
from app.schemas.agent import AgentTask
from app.schemas.patient_state import PatientState
from app.services.medication_checks import check_condition_conflicts, check_duplicates
from app.services.openfda import OpenFDALabelSource, ingredient


def test_brand_and_generic_are_the_same_medicine():
    hits = check_duplicates(["Syndopa 110", "Levodopa 100 mg tablet"])
    assert [h["type"] for h in hits] == ["same_ingredient"]


def test_class_duplicate_and_no_false_positive_from_strengths_or_salts():
    assert check_duplicates(["Haloperidol", "Risperidone"])[0]["type"] == "same_class"
    assert check_duplicates(["Sinemet 25/100", "Amlodipine 5/100"]) == []
    assert check_duplicates(["Potassium chloride", "Sodium chloride"]) == []
    assert check_duplicates(["Levetiracetam", "Lamotrigine"]) == []


def test_condition_conflicts_carry_a_label_reference():
    hits = check_condition_conflicts(["Serenace 5 mg", "Levodopa"], ["Parkinson's disease"])
    assert len(hits) == 1 and hits[0]["level"] == "contraindicated" and "set_id" in hits[0]["reference"]
    assert check_condition_conflicts(["haloperidol"], ["migraine"]) == []
    assert check_condition_conflicts(["Ciplox 500"], ["Myasthenia gravis"])[0]["severity"] == "high"


async def test_agent_reports_both_checks():
    st = PatientState(patient_id="p")
    st.disease_state.conditions = ["Epilepsy"]
    st.medication_state.active_medications = [{"name": "Bupropion"}, {"name": "Clonazepam"}, {"name": "Frisium"}]
    r = await MedicationSafetyAgent().execute(
        AgentTask(workflow_id="w", patient_id="p", agent_name="m", reason="t", input_payload={}), st)
    labels = {f.label for f in r.findings}
    assert "condition_conflict:Bupropion" in labels and "duplicate_therapy:Clonazepam+Frisium" in labels
    assert r.requires_human_review


def test_openfda_contraindication_class_mention_and_brand_lookup():
    labels = {
        "selegiline": {"set_id": "s", "contraindications": ["Selegiline is contraindicated with meperidine."]},
        "levodopa": {"set_id": "l", "drug_interactions": ["Monoamine oxidase inhibitors may raise blood pressure."]},
    }
    src = OpenFDALabelSource(fetch=labels.get)
    assert src.lookup("selegiline", "meperidine")[0] == "contraindicated"
    severity, text, _ = src.lookup("Syndopa", "rasagiline")
    assert severity == "unknown" and "class 'MAO-B inhibitor'" in text
    assert ingredient("Syndopa 110 mg") == "levodopa"
    assert src.lookup("levodopa", "paracetamol") is None
