"""The labelled-data pipeline, exercised on SYNTHETIC data (software test only)."""
import numpy as np
import pandas as pd
import pytest

from ml.training.labelled import features_from_readings, predict, train


def make(signal: float, n=30, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        y = s % 2
        for _ in range(3):
            rows.append({"subject": f"s{s}", "outcome": y, "a": rng.normal(y * signal, 1), "b": rng.normal()})
    return pd.DataFrame(rows)


def test_finds_real_signal_and_reports_none_for_noise():
    bundle, card = train(make(3.0), subject="subject", label="outcome", data_kind="synthetic", n_boot=100, ensemble=5)
    assert card["evaluation"]["metrics"]["roc_auc"]["point"] > 0.9
    assert card["warning"].startswith("SYNTHETIC") and card["subjects"] == 30
    ok = predict(bundle, {"a": 3.0, "b": 0.0})
    assert ok["status"] == "predicted" and ok["probability"] > 0.7 and ok["range_5_95"][0] <= ok["range_5_95"][1]
    assert predict(bundle, {"a": 99.0, "b": 0.0})["status"] == "abstained"
    assert predict(bundle, {"a": 1.0})["status"] == "abstained"
    _, noise = train(make(0.0, seed=1), subject="subject", label="outcome", data_kind="synthetic", n_boot=100, ensemble=5)
    assert noise["evaluation"]["metrics"]["roc_auc"]["point"] < 0.75


def test_refuses_too_little_data_and_mixed_subject_labels():
    with pytest.raises(ValueError, match="subjects in each class"):
        train(make(1.0, n=12), subject="subject", label="outcome", data_kind="synthetic")
    bad = make(1.0)
    bad.loc[0, "outcome"] = 1
    with pytest.raises(AssertionError):
        train(bad, subject="subject", label="outcome", data_kind="synthetic")


def test_trend_features_ignore_readings_after_the_index_date():
    readings = pd.DataFrame([{"subject": "s", "metric": "m", "value": v, "recorded_at": d}
                             for v, d in [(1, "2026-01-01"), (3, "2026-01-03"), (100, "2026-02-01")]])
    f = features_from_readings(readings, pd.DataFrame([{"subject": "s", "index_date": "2026-01-15", "label": 1}]))
    assert f.loc[0, "m__last"] == 3 and f.loc[0, "m__slope_per_day"] == pytest.approx(1.0)
