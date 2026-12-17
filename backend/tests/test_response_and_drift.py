"""Medication-response table builder, drift check and model health. SYNTHETIC data: tests the software only."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import get_current_user
from ml import drift
from ml.training import labelled, response

START = pd.Timestamp("2026-03-01", tz="UTC")


def _readings(subject, before, after):
    days = [(-30, before), (-20, before), (-10, before), (20, after), (30, after), (40, after)]
    return [{"subject": subject, "metric": "tremor_rms_ms2", "value": v,
             "recorded_at": (START + pd.Timedelta(days=d)).isoformat()} for d, v in days]


def _exposure(subject, medication="x", start="2026-03-01", stop=None):
    return {"subject": subject, "medication": medication, "started_on": start, "stopped_on": stop}


def _build(exposures, readings):
    return response.build(pd.DataFrame(exposures), pd.DataFrame(readings), metric="tremor_rms_ms2", better="lower",
                          min_change=0.2)


def test_outcome_and_exclusions():
    exposures = [_exposure("good"), _exposure("flat"), _exposure("short", stop="2026-03-05"),
                 _exposure("mixed"), _exposure("mixed", "y", "2026-03-10"), _exposure("nodate", start=None),
                 _exposure("sparse")]
    readings = (_readings("good", 1.0, 0.5) + _readings("flat", 1.0, 0.95) + _readings("short", 1, 1)
                + _readings("mixed", 1, 0.2))
    table, report = _build(exposures, readings)
    assert dict(zip(table.subject, table.label)) == {"good": 1, "flat": 0}
    assert report["excluded"] == {"stopped_before_an_effect_could_be_measured": 1, "no_start_date": 1,
                                  "another_medicine_changed_in_the_window": 2, "too_few_readings_before_or_after": 1}
    assert "control group" in report["warning"]


def test_features_never_see_readings_after_the_start():
    low, _ = _build([_exposure("a")], _readings("a", 1.0, 0.1))
    high, _ = _build([_exposure("a")], _readings("a", 1.0, 9.0))
    cols = [c for c in low.columns if c.startswith("tremor")]
    assert cols and low[cols].equals(high[cols])


def test_a_clinician_threshold_is_required():
    with pytest.raises(ValueError):
        response.build(pd.DataFrame([_exposure("a")]), pd.DataFrame(_readings("a", 1, 1)), metric="m",
                       better="lower", min_change=0)


def test_drift_flags_a_shifted_input():
    rng = np.random.default_rng(0)
    train = pd.DataFrame({"subject": np.arange(80), "a": rng.normal(0, 1, 80), "b": rng.normal(5, 1, 80)})
    train["label"] = (train.a + rng.normal(0, 1, 80) > 0).astype(int)
    bundle, card = labelled.train(train, subject="subject", label="label", data_kind="synthetic", n_boot=20,
                                  ensemble=3)
    assert card["random_seed"] == 0 and card["no_skill_brier"] > 0
    same = drift.check(bundle, pd.DataFrame({"a": rng.normal(0, 1, 500), "b": rng.normal(5, 1, 500)}))
    moved = drift.check(bundle, pd.DataFrame({"a": rng.normal(0, 1, 500), "b": rng.normal(9, 1, 500)}))
    assert moved["flagged"] == ["b"] and "b" not in same["flagged"]
    assert drift.check(bundle, pd.DataFrame({"a": [1.0]}))["status"] == "abstained"


def test_model_health_says_why_and_shows_no_paths():
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        got = TestClient(app).get("/api/v1/model-health")
    finally:
        app.dependency_overrides.clear()
    assert {m["model"]: m["reason"] for m in got.json()["models"]} == {
        "diagnosis": "not_configured", "risk": "not_configured", "deterioration": "not_configured"}
    assert "/home" not in got.text


def test_model_health_needs_sign_in():
    assert TestClient(app).get("/api/v1/model-health").status_code in (401, 403)
