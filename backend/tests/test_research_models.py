"""
SYNTHETIC data only. These test that a model is fed its own modality's inputs and nothing else. The fixture marks
its random data "real" solely to get past the serving gate inside this test; no result here means anything.
"""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api.routes import research_models as routes
from app.core.config import get_settings
from app.main import app
from app.services import research_models as R
from app.services.auth import get_current_user
from ml.training import datasets as D
from ml.validation.data import DatasetVerificationError
from tests.test_dataset_adapters import _gait
from tests.test_workflow_routes import FakeClient

rng = np.random.default_rng(1)
VOICE = ["voice_f0_hz", "voice_f0_sd_semitones", "voice_jitter_pct", "voice_shimmer_pct", "voice_hnr_db"]
URL = "/api/v1/patients/p1/research-models"


def _app_voice(path):
    rows = []
    for i in range(80):
        ill = i % 2
        rows.append({"subject": f"s{i}", "diagnosis": "condition x" if ill else "",
                     **{f: float(rng.normal(5 + ill * 2, 1)) for f in VOICE}})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


@pytest.fixture(scope="module")
def models(tmp_path_factory):
    root = tmp_path_factory.mktemp("models")
    csv = _app_voice(root / "voice.csv")
    D.run("app-voice", csv, root / "app-voice", data_kind="real", n_boot=20, ensemble=3)
    gait = root / "series"
    gait.mkdir()
    D.run("physionet-gait", _gait(gait), root / "physionet-gait", n_boot=20, ensemble=2)
    return root


@pytest.fixture
def api(models, monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    db = {"patients": [{"id": "p1"}],
          "metric_readings": [{"patient_id": "p1", "metric": f, "value": 6.0, "recorded_at": now} for f in VOICE]}
    monkeypatch.setattr(routes, "get_authed_client", lambda token: FakeClient(db))
    monkeypatch.setattr(get_settings(), "research_models_dir", str(models))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    yield TestClient(app), db
    app.dependency_overrides.clear()


def test_app_data_needs_a_declared_kind_and_the_right_columns(tmp_path):
    csv = _app_voice(tmp_path / "v.csv")
    with pytest.raises(DatasetVerificationError, match="real or synthetic"):
        D.run("app-voice", csv, tmp_path / "out")
    with pytest.raises(DatasetVerificationError, match="missing columns"):
        D.run("app-gait", csv, tmp_path / "out", data_kind="synthetic")


def test_each_modality_is_reported_with_its_own_availability(api):
    listed = {m["modality"]: m for m in api[0].get("/api/v1/research-models").json()}
    assert listed["app-voice"]["available"] and listed["physionet-gait"]["available"]
    assert listed["app-gait"]["reason"] == "no_model_installed" and not listed["uci-174"]["available"]


def test_app_model_uses_saved_recordings_and_records_what_it_saw(api):
    client, db = api
    got = client.post(f"{URL}/app-voice", json={}).json()
    assert got["status"] in ("predicted", "inconclusive") and set(got["inputs"]) == set(VOICE)
    assert got["data_kind"] == "real" and got["model"]["sha256"]
    assert db["observations"][0]["payload"]["model"] == got["model"]
    assert client.post(f"{URL}/app-voice", json={"features": {f: 1.0 for f in VOICE}}).status_code == 422


def test_app_model_abstains_when_a_measurement_is_missing(api):
    client, db = api
    db["metric_readings"].pop()
    got = client.post(f"{URL}/app-voice", json={}).json()
    assert got["status"] == "abstained" and "observations" not in db


def test_dataset_model_takes_its_own_format_only(api):
    client, db = api
    series = np.c_[np.arange(20.0), rng.normal(1.0, 0.05, (20, 12))]
    text = "\n".join(" ".join(f"{v:.4f}" for v in row) for row in series)
    got = client.post(f"{URL}/physionet-gait", json={"gait_series_text": text}).json()
    assert got["status"] in ("predicted", "inconclusive") and len(got["inputs"]) == 24
    # the phone's walking numbers are not foot-switch timings
    got = client.post(f"{URL}/physionet-gait", json={"features": {"cadence_spm": 100.0}}).json()
    assert got["status"] == "abstained" and "missing inputs" in got["reason"]
    assert client.post(f"{URL}/physionet-gait", json={"gait_series_text": "1 2 3"}).status_code == 422
    assert client.post(f"{URL}/app-gait", json={}).json()["status"] == "unavailable"
    assert client.post(f"{URL}/nonsense", json={}).status_code == 404


def test_a_model_in_the_wrong_folder_is_refused(models, tmp_path):
    import shutil
    shutil.copytree(models / "app-voice", tmp_path / "uci-174")
    assert R.predict(str(tmp_path), "uci-174", {f: 1.0 for f in VOICE}) == {
        "modality": "uci-174", "kind": "voice", "task": "Parkinson disease vs healthy",
        "note": "research model, not clinically validated; not a diagnosis",
        "status": "unavailable", "reason": "model_belongs_to_another_modality"}


def test_a_synthetic_model_is_never_served(tmp_path):
    D.run("app-voice", _app_voice(tmp_path / "v.csv"), tmp_path / "app-voice", data_kind="synthetic",
          n_boot=20, ensemble=2)
    got = R.predict(str(tmp_path), "app-voice", {f: 1.0 for f in VOICE})
    assert got["status"] == "unavailable" and "synthetic" in got["reason"]
