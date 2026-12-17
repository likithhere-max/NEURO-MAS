"""The symptom reader: what it recognises, and above all what it must not take as a current symptom."""
from pathlib import Path

import pytest

from app.services import symptom_features, symptom_language
from ml.research import symptom_benchmark

DEV = Path(__file__).resolve().parents[1] / "data" / "benchmarks" / "symptom_dev.jsonl"


def present(text):
    return {m.symptom for m in symptom_language.analyse(text) if m.status == "present"}


@pytest.mark.parametrize("text,symptom", [
    ("I cannot hold a cup steadily.", "action_tremor"),
    ("My walking has become slower.", "walking_difficulty"),
    ("I keep losing my balance.", "balance_problem"),
    ("My speech sounds different.", "speech_change"),
    ("I feel unusually stiff.", "stiffness"),
    ("I have trouble starting to walk.", "walking_difficulty"),
    ("when my hand is just resting on the sofa it trembles", "rest_tremor"),
    ("my hnad shakes wen i hold a spoon", "action_tremor"),
])
def test_everyday_wording_is_recognised(text, symptom):
    assert symptom in present(text)


@pytest.mark.parametrize("text,status", [
    ("I do not have any headaches.", "denied"),
    ("I used to get headaches as a teenager.", "past"),
    ("What if I get headaches when I am older?", "hypothetical"),
    ("Maybe it is a headache, I am not sure.", "uncertain"),
    ("My father has headaches.", "other"),
])
def test_context_keeps_non_current_mentions_out(text, status):
    assert [m.status for m in symptom_language.analyse(text) if m.symptom == "headache"] == [status]
    assert symptom_features.mentions(text).get("headache") != 1


def test_a_relative_reporting_about_the_writer_is_the_writer():
    assert "memory_complaint" in present("My daughter says I keep forgetting things.")


def test_a_shake_without_a_situation_is_not_guessed():
    got = present("My hands keep shaking.")
    assert got == {"unspecified_tremor"}
    features = symptom_features.extract([{"name": "My hands keep shaking."}])
    assert not {"rest_tremor", "action_tremor"} & set(features["values"])
    assert [m["symptom"] for m in features["unclear_mentions"]] == ["unspecified_tremor"]


@pytest.mark.parametrize("text", [
    "Do I have Parkinson's?", "I fell asleep on the bus.", "I am tired of my boss.",
    "I need to check my bank balance.", "I gave a speech at the wedding.", "Do not forget to send me the report.",
    "The internet is very slow today.", "",
])
def test_ordinary_sentences_name_no_symptom(text):
    assert present(text) == set()


def test_no_disease_is_ever_returned():
    names = {m.symptom for m in symptom_language.analyse(
        "I think I have Parkinson's disease, epilepsy, dementia and a stroke")}
    assert not names & {"parkinsons", "epilepsy", "dementia", "stroke"}


def test_the_first_reader_can_be_switched_back_on(monkeypatch):
    text = "my signature has become really tiny"
    assert symptom_features.mentions(text) == {"handwriting_change": 1}
    monkeypatch.setenv("NEUROMAS_SYMPTOM_READER", "legacy")
    assert symptom_features.mentions(text) == {}


@pytest.mark.parametrize("text,weeks", [
    ("for two weeks", 2.0), ("since 2 days", 0.3), ("about a year", 52.0), ("since last month", 4.3),
    ("I shake twice a week", None), ("I wake at 4 in the morning", None),
])
def test_duration(text, weeks):
    assert symptom_features.duration_weeks(text) == weeks


def test_development_set_stays_recognised():
    result = symptom_benchmark.score(symptom_benchmark.load(DEV), boot=50)
    assert result["recall"]["value"] >= 0.98 and result["precision"]["value"] >= 0.98


def test_errors_of_a_sealed_set_are_never_printed(tmp_path):
    path = tmp_path / "x_sealed_v1.jsonl"
    path.write_text('{"id":"1","text":"hello","labels":{}}\n')
    with pytest.raises(SystemExit):
        symptom_benchmark.main([str(path), "--show-errors"])
