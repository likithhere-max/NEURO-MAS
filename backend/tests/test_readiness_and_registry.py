"""SYNTHETIC files. They test the checks, not any model."""
import numpy as np
import pandas as pd

from ml import readiness, registry
from ml.training import labelled

rng = np.random.default_rng(3)


def _csv(path, n=60, leak=False):
    y = np.arange(n) % 2
    df = pd.DataFrame({"subject": [f"s{i}" for i in range(n)], "outcome": y,
                       "a": rng.normal(y, 1.0), "b": rng.normal(0, 1, n), "c": rng.normal(0, 1, n)})
    if leak:
        df["final_status_code"] = y * 10
    df.to_csv(path, index=False)
    return path


def test_readiness_passes_a_clean_file_and_names_leakage(tmp_path):
    good = readiness.check("risk", _csv(tmp_path / "g.csv"))
    assert good["ok"] and good["subjects_positive_negative"] == [30, 30] and not good["warnings"]
    text = " ".join(readiness.check("risk", _csv(tmp_path / "l.csv", leak=True))["warnings"])
    assert "perfectly" in text and "may carry the answer" in text


def test_readiness_refuses_unusable_files(tmp_path):
    assert not readiness.check("risk", _csv(tmp_path / "s.csv", n=8))["ok"]
    assert "missing columns" in readiness.check("app-voice", _csv(tmp_path / "v.csv"))["errors"][0]
    assert not readiness.check("uci-174", tmp_path / "none")["ok"]
    bad = tmp_path / "b.csv"
    pd.DataFrame({"subject": ["a", None], "outcome": [0, 1]}).to_csv(bad, index=False)
    assert "subject id" in readiness.check("risk", bad)["errors"][0]


def test_symptom_labels_are_counted_per_subject(tmp_path):
    df = pd.DataFrame({"subject": [f"s{i}" for i in range(40)],
                       "diagnosis": ["x"] * 15 + [""] * 22 + ["rare"] * 3, "age": rng.integers(20, 80, 40)})
    df.to_csv(tmp_path / "s.csv", index=False)
    got = readiness.check("symptoms", tmp_path / "s.csv")
    assert got["ok"] and got["trainable_labels"] == ["x"] and got["subjects_per_label"]["rare"] == 3


def test_training_is_reproducible_and_registry_explains_refusals(tmp_path):
    df = pd.read_csv(_csv(tmp_path / "g.csv"))
    args = dict(subject="subject", label="outcome", data_kind="synthetic", task="risk", n_boot=20, ensemble=3)
    one, card = labelled.train(df, **args)
    two, _ = labelled.train(df, **args)
    row = {"a": 0.5, "b": 0.0, "c": 0.0}
    assert labelled.predict(one, row) == labelled.predict(two, row)
    labelled.save(one, card, tmp_path / "runs" / "syn")
    labelled.save(one, {**card, "data_kind": "real"}, tmp_path / "runs" / "ok")   # only to reach the next gate
    labelled.save(one, {**card, "data_kind": "real", "sklearn_version": "0.1"}, tmp_path / "runs" / "old")
    (tmp_path / "runs" / "broken").mkdir()
    (tmp_path / "runs" / "broken" / "model_card.json").write_text("{}")
    got = {e["folder"]: e for e in registry.scan(tmp_path / "runs")}
    assert got["ok"]["servable"] and got["ok"]["metrics"]
    assert "synthetic" in got["syn"]["reason"] and "scikit-learn" in got["old"]["reason"]
    assert "missing" in got["broken"]["reason"]
