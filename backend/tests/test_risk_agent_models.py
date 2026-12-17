"""SYNTHETIC data. Exercises the plumbing and refusal rules of model use inside the Risk Agent, not model quality."""
from datetime import datetime, timedelta, timezone

import pytest

from app.agents.registry import _REGISTRY
from app.core.config import get_settings
from app.schemas.agent import AgentTask
from app.schemas.patient_state import PatientState
from app.services import diagnosis_model
from ml.training import labelled
from tests.test_trajectory_models import _cohort


@pytest.fixture(scope="module")
def trained():
    df = labelled.features_from_readings(*_cohort())
    return labelled.train(df, subject="subject", label="label", data_kind="synthetic", time="index_date",
                          task="risk", n_boot=20, ensemble=5)


def _state(values):
    now = datetime.now(timezone.utc)
    times = [now - timedelta(days=10 * (len(values) - i)) for i in range(len(values))]
    return PatientState(patient_id="p", metric_series={"tremor": (times, values)})


async def _run(state, monkeypatch, folder="", det="", can_raise=True):
    s = get_settings()
    monkeypatch.setattr(s, "risk_model_path", folder)
    monkeypatch.setattr(s, "deterioration_model_path", det)
    monkeypatch.setattr(s, "risk_model_can_raise", can_raise)
    diagnosis_model.load.cache_clear()
    task = AgentTask(workflow_id="w", patient_id="p", agent_name="risk_stratification_agent", reason="t",
                     input_payload={})
    return await _REGISTRY["risk_stratification_agent"].execute(task, state)


def _save(trained, path, **change):
    bundle, card = trained
    labelled.save({**bundle, **change}, card, path)
    return str(path)


@pytest.mark.asyncio
async def test_no_model_keeps_the_rules_and_says_so(monkeypatch):
    r = await _run(_state([10, 12, 14]), monkeypatch)
    assert r.raw_payload["overall_bucket"] == r.raw_payload["rule_based_bucket"] == "low"
    assert {e["reason"] for e in r.raw_payload["ml_estimates"].values()} == {"not_configured"}
    assert any(w.startswith("ml_risk_inference_unavailable") for w in r.warnings)


@pytest.mark.asyncio
async def test_refuses_synthetic_wrong_task_old_format_and_bad_inputs(monkeypatch, trained, tmp_path):
    for change, expected in (({}, "synthetic"), ({"data_kind": "real", "task": "deterioration"}, "not_trained_for_risk"),
                             ({"data_kind": "real", "format_version": 1}, "format_version"),
                             ({"data_kind": "real", "sklearn_version": "0.1.0"}, "scikit_learn")):
        folder = _save(trained, tmp_path / expected, **change)
        r = await _run(_state([10, 12, 14]), monkeypatch, folder)
        assert expected in r.raw_payload["ml_estimates"]["risk"]["reason"]
    good = _save(trained, tmp_path / "good", data_kind="real")       # pretend-real ONLY for this test
    for state in (PatientState(patient_id="p"), _state([500, 600, 700])):
        r = await _run(state, monkeypatch, good)
        assert r.raw_payload["ml_estimates"]["risk"]["status"] == "abstained"
        assert r.raw_payload["overall_bucket"] == "low"


@pytest.mark.asyncio
async def test_confident_estimate_is_separate_explained_and_can_only_raise(monkeypatch, trained, tmp_path):
    good = _save(trained, tmp_path / "good", data_kind="real")
    r = await _run(_state([10, 12, 14, 16, 18]), monkeypatch, good)
    est = r.raw_payload["ml_estimates"]["risk"]
    assert est["status"] == "predicted" and est["model"]["sha256"] and est["inputs"]["tremor__last"] == 18
    assert est["drivers"] and est["range_5_95"][0] >= 0.5
    assert r.raw_payload["rule_based_bucket"] == "low" and r.raw_payload["overall_bucket"] == "high"
    assert r.requires_human_review and r.raw_payload["heuristic_scores"]["deterioration_risk"] == 0.0
    assert any(f.label == "ml_estimate:risk" for f in r.findings)
    r = await _run(_state([10, 12, 14, 16, 18]), monkeypatch, good, can_raise=False)
    assert r.raw_payload["overall_bucket"] == "low" and r.requires_human_review


def test_task_name_is_validated(trained):
    df = labelled.features_from_readings(*_cohort())
    with pytest.raises(ValueError, match="task"):
        labelled.train(df, subject="subject", label="label", data_kind="synthetic", task="anything")
