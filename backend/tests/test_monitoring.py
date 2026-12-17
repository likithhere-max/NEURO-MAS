"""Monitoring maths on SYNTHETIC series."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.api.routes import monitoring as routes
from app.main import app
from app.ml import monitoring
from app.services.auth import get_current_user
from tests.test_workflow_routes import FakeClient

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def days(n, step=1):
    return [(T0 + timedelta(days=i * step)).isoformat() for i in range(n)]


def test_forecast_recovers_a_line_and_abstains_when_short():
    v = monitoring.series_view("tremor_amplitude", days(20), [1 + 0.1 * i for i in range(20)])
    f = v["forecast"]
    assert f["status"] == "projected" and f["horizon_days"] == 19          # never beyond the observed span
    assert f["value"] == pytest.approx(1 + 0.1 * 38, abs=1e-6)
    assert v["deteriorating"] is True and v["trend_line"][1]["value"] == pytest.approx(2.9)
    assert monitoring.series_view("tremor_amplitude", days(4), [1, 2, 3, 4])["forecast"]["status"] == "abstained"


def test_forest_flags_an_odd_day_but_not_a_normal_one():
    rng = np.random.default_rng(1)
    a, b = rng.normal(10, 1, 60), rng.normal(100, 5, 60)
    s = lambda x, y: {"m_a": (days(60), list(x)), "m_b": (days(60), list(y))}
    a[-1], b[-1] = 10.0, 100.0
    assert monitoring.multivariate_anomaly(s(a, b))["is_unusual"] is False
    a[-1], b[-1] = 25.0, 40.0
    r = monitoring.multivariate_anomaly(s(a, b))
    assert r["is_unusual"] is True and {c["metric"] for c in r["contributions"]} == {"m_a", "m_b"}
    assert monitoring.multivariate_anomaly({"m_a": (days(60), list(a))})["status"] == "abstained"


def test_medication_response_direction_uses_metric_polarity():
    vals = [10, 11, 10, 12, 11, 10, 6, 5, 6, 5, 6, 5]
    r = monitoring.medication_response("tremor_amplitude", days(12), vals, "2026-01-07")
    assert (r["n_before"], r["n_after"], r["direction"]) == (6, 6, "better")
    assert r["ci95"][1] < 0
    assert monitoring.medication_response("gait_speed_m_s", days(12), vals, "2026-01-07")["direction"] == "worse"
    flat = monitoring.medication_response("tremor_amplitude", days(12), [5, 6] * 6, "2026-01-07")
    assert flat["direction"] == "no_clear_change"
    assert monitoring.medication_response("tremor_amplitude", days(12), vals, "2026-01-02")["status"] == "abstained"


def test_routes(monkeypatch):
    db = {"patients": [{"id": "p1"}], "metric_readings": [
        {"patient_id": "p1", "metric": "sleep_hours", "value": 7, "recorded_at": d} for d in days(3)]}
    monkeypatch.setattr(routes, "get_authed_client", lambda t: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        c = TestClient(app)
        body = c.get("/api/v1/patients/p1/monitoring").json()
        assert body["series"][0]["metric"] == "sleep_hours" and body["multivariate"]["status"] == "abstained"
        assert c.get("/api/v1/patients/zz/monitoring").status_code == 404
        assert c.get("/api/v1/patients/p1/medication-response?metric=sleep_hours&start_date=2026-13-40").status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_overdue_readings_and_clinical_meaning_need_an_approved_threshold():
    t = np.arange(10, dtype=float) * 7
    assert monitoring.recency(t, today=t[-1] + 8)["overdue"] is False
    assert monitoring.recency(t, today=t[-1] + 40)["overdue"] is True
    assert monitoring.recency(t[:1], today=500)["overdue"] is False
    assert monitoring.clinical_meaning("tremor_amplitude", 1.0, 3.0) == "not_established"
