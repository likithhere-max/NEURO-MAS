"""All data here is SYNTHETIC: it tests the software, not diagnostic accuracy."""
import numpy as np
import pandas as pd
import pytest

from app.services import diagnosis_model
from ml.training.diagnosis import phrases_in, predict, save, train

PROFILES = {"alpha": ["resting tremor", "slow movement", "muscle stiffness"],
            "beta": ["throbbing headache", "light sensitivity", "nausea"]}


@pytest.fixture(scope="module")
def trained():
    rng = np.random.default_rng(0)
    rows = []
    for i in range(80):
        name = "alpha" if i % 2 else "beta"
        said = list(rng.choice(PROFILES[name], 2, replace=False))
        if rng.random() < 0.3:
            said.append("poor sleep")
        rows.append({"pid": i, "dx": name + (";rare" if i < 3 else ""), "symptoms": "; ".join(said),
                     "age": int(rng.integers(30, 80))})
    return train(pd.DataFrame(rows), subject="pid", label="dx", symptoms="symptoms", data_kind="synthetic",
                 n_boot=50, ensemble=5)


def test_rare_label_is_skipped_not_guessed(trained):
    bundle, card = trained
    assert set(bundle["labels"]) == {"alpha", "beta"} and "rare" in card["skipped_labels"]
    assert card["data_kind"] == "synthetic" and "SYNTHETIC" in card["warning"]


def test_ranking_explanation_and_abstention(trained):
    bundle, _ = trained
    out = predict(bundle, "I have a resting tremor, slow movement and muscle stiffness", {"age": 55})
    assert out["status"] == "predicted" and out["ranked"][0]["label"] == "alpha"
    assert out["ranked"][0]["because_of"][0]["effect"] > 0
    assert predict(bundle, "resting tremor", {"age": 55})["reason"] == "too few recognised symptoms"
    assert predict(bundle, "resting tremor, slow movement", {})["status"] == "abstained"   # age missing
    noise = "resting tremor, slow movement, purple giraffe spaceship bicycle yesterday volcano orchestra piano lantern"
    assert "unlike the training data" in predict(bundle, noise + " harbour meadow comet", {"age": 55})["reason"]


def test_negated_symptom_is_not_counted():
    assert phrases_in("no nausea but throbbing headache", ["nausea", "throbbing headache"]) == ["throbbing headache"]


def test_synthetic_model_is_never_loaded_for_patients(trained, tmp_path):
    bundle, card = trained
    save(bundle, card, tmp_path)
    assert diagnosis_model.load(str(tmp_path)) == (None, "model_trained_on_synthetic_data_is_never_used_for_patients")


def test_real_labelled_bundle_loads_and_tampering_is_refused(trained, tmp_path):
    bundle, card = trained
    save({**bundle, "data_kind": "real"}, card, tmp_path / "a")       # the flag only, to exercise the loader
    loaded, why = diagnosis_model.load(str(tmp_path / "a"))
    assert why is None and predict(loaded, "throbbing headache and nausea", {"age": 40})["ranked"][0]["label"] == "beta"
    save(bundle, card, tmp_path / "b")
    with open(tmp_path / "b" / "model.joblib", "ab") as f:
        f.write(b"x")
    assert diagnosis_model.load(str(tmp_path / "b"))[1] == "model_file_does_not_match_its_card"
