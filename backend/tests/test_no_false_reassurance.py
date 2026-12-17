"""The symptom model never names "nothing unusual", and refuses descriptions that fit no single pattern."""
import pytest

from app.services import symptom_features, synthetic_research
from tests.test_synthetic_research import channel   # noqa: F401  (pytest fixture)
from ml.research import train


def test_ordinary_variation_is_ranked_but_never_answered(channel):
    answered = set()
    for words in train.jumbled_pictures(300, 5):
        features = symptom_features.extract([{"symptom": s, "free_text": None, "severity": None} for s in words])
        features["recognised_symptoms"] = words
        features["values"].update({s: 1 for s in words}, age=60.0)
        result = synthetic_research.symptom_pattern(features)
        if result["status"] == "predicted":
            answered.add(result["ranked"][0]["pattern"])
    assert answered and not answered & set(synthetic_research.NEVER_OFFERED)


def test_mixed_picture_check_is_shipped_and_refuses_jumbles_more_than_single_pictures(channel):
    bundle, card, reason = synthetic_research.load("symptom_pattern")
    assert reason is None and card["mixed_picture_check"]["one_pattern_descriptions_kept"] == 0.95
    jumbles = train.jumbled_pictures(500, 6)
    refused = sum(not synthetic_research.fits_one_pattern(bundle, s) for s in jumbles) / len(jumbles)
    assert refused >= 0.2
    for one in (["rest_tremor", "stiffness", "slowness"], ["headache", "light_sensitivity", "nausea"]):
        assert synthetic_research.fits_one_pattern(bundle, one), one


def test_a_bundle_without_the_check_still_serves():
    assert synthetic_research.fits_one_pattern({}, ["headache"])
