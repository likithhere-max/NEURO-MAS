"""SYNTHETIC readings. They test the plumbing and the refusal rules, not model quality."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from app.ml import monitoring
from app.services import diagnosis_model, trajectory_models
from ml.training import labelled

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _cohort(n=80, seed=0):
    rng = np.random.default_rng(seed)
    readings, outcomes = [], []
    for s in range(n):
        label, start = s % 2, NOW - timedelta(days=500 - 3 * s)
        for k in range(5):
            readings.append({"subject": s, "metric": "tremor", "value": 10 + label * k * 2 + rng.normal(0, 1),
                             "recorded_at": start + timedelta(days=10 * k)})
        outcomes.append({"subject": s, "index_date": start + timedelta(days=45), "label": label})
    return pd.DataFrame(readings), pd.DataFrame(outcomes)


def test_train_with_temporal_holdout_then_serve_only_real_fresh_matching_data(tmp_path):
    df = labelled.features_from_readings(*_cohort())
    bundle, card = labelled.train(df, subject="subject", label="label", data_kind="synthetic", time="index_date",
                                  task="risk", n_boot=20, ensemble=3)
    hold = card["temporal_holdout"]
    assert hold["status"] == "assessed" and hold["subjects_later"] < hold["subjects_earlier"]
    assert "index_date" not in bundle["features"]
    labelled.save(bundle, card, tmp_path / "syn")

    recent = [NOW - timedelta(days=40 - 10 * k) for k in range(5)]
    series = {"tremor": (recent[:4], [10, 12, 14, 16])}
    diagnosis_model.load.cache_clear()
    assert "synthetic" in trajectory_models.estimate(series, str(tmp_path / "syn"), "risk", NOW)["reason"]

    # Pretend-real ONLY to exercise the serving path in this test.
    labelled.save({**bundle, "data_kind": "real"}, card, tmp_path / "real")
    got = trajectory_models.estimate(series, str(tmp_path / "real"), "risk", NOW)
    assert got["status"] == "predicted" and got["probability"] > 0.5
    assert trajectory_models.estimate(series, str(tmp_path / "real"), "risk", NOW + timedelta(days=200))["status"] == "abstained"
    assert trajectory_models.estimate({"other": (recent[:2], [1, 2])}, str(tmp_path / "real"), "risk", NOW)["status"] == "abstained"
    (tmp_path / "real" / "model.joblib").write_bytes(b"tampered")
    diagnosis_model.load.cache_clear()
    assert trajectory_models.estimate(series, str(tmp_path / "real"), "risk", NOW)["status"] == "unavailable"


def test_backtest_compares_the_line_with_no_change():
    t = np.arange(20) * 7.0
    rising = monitoring.backtest(t, 2 + 0.5 * t)
    assert rising["status"] == "assessed" and rising["better_than_no_change"] and rising["mean_error"] < 1e-6
    noise = monitoring.backtest(t, np.random.default_rng(1).normal(0, 1, 20))
    assert noise["status"] == "assessed" and noise["checks"] == 12
    assert monitoring.backtest(t[:9], t[:9])["status"] == "abstained"
