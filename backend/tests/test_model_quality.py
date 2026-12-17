"""Calibration, experiment integrity, the neural course model and the agents' research view."""
import inspect
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression

from app.core.config import get_settings
from app.orchestrator import orchestrator
from app.schemas.patient_state import PatientState
from app.services import symptom_features, synthetic_research
from ml.research import calibration, escalation, gru_numpy, hardware, independent, train
from ml.synthetic import engine
from tests.test_seven_agents_e2e import _save_report, system   # noqa: F401  (pytest fixture)
from tests.test_synthetic_research import SHIPPED, _as_role, _assess, channel   # noqa: F401

NEURAL = synthetic_research.NEURAL_COURSE


def _severity(values, name="symptom_severity"):
    times = [f"2026-{1 + i // 4:02d}-{1 + 7 * (i % 4):02d}T00:00:00Z" for i in range(len(values))]
    return {name: (times, list(values))}


def _card(task):
    return json.loads((SHIPPED / task / "model_card.json").read_text())


# ---------------------------------------------------------------- experiment integrity
def test_frozen_cohort_is_separate_from_everything_used_to_build_models():
    assert engine.FROZEN.seed not in (engine.DEV.seed, engine.SHIFTED.seed)
    a, b = engine.patient(engine.FROZEN, 0), engine.patient(engine.DEV, 0)
    assert a["patient_id"] != b["patient_id"] and a["text"] != b["text"]
    for task, kind, cfg in (("symptom_pattern", "frozen", engine.FROZEN), ("progression", "frozen", engine.FROZEN),
                            ("risk_escalation", "sealed", engine.SEALED)):
        card = _card(task)
        assert cfg.seed not in (engine.DEV.seed, engine.SHIFTED.seed)
        assert card["test_set"].startswith(kind)
        assert any(d["name"].endswith("_" + kind) and d["seed"] == cfg.seed for d in card["datasets"])


def test_escalation_choices_use_no_test_data():
    card = _card("risk_escalation")
    best = max(card["feature_search"], key=lambda r: r["cv_pr_auc"])
    assert (card["feature_set"], card["algorithm"]) == (best["features"], best["algorithm"])
    chosen = card["alert_thresholds_chosen_on_selection_patients"]
    assert card["evaluation"]["test"]["alerting"]["alert_threshold"] == chosen["max_f2"]
    source = inspect.getsource(escalation.train)
    before_scoring = source[:source.index("def score(")]
    assert not any(part in before_scoring for part in ("_sealed", "_frozen", "_shifted"))
    y, p = np.array([0, 0, 0, 1, 1]), np.array([0.1, 0.2, 0.3, 0.25, 0.9])
    t = escalation.choose_thresholds(y, p)
    assert t["max_f2"] <= t["max_f1"] and escalation.at_threshold(y, p, t["recall_at_least_0.80"])["recall"] >= 0.8


def test_calibration_is_compared_within_calibration_patients_only():
    r = np.random.default_rng(0)
    X = r.normal(size=(600, 4))
    y = (X[:, 0] + r.normal(size=600) > 0).astype(int)
    base = LogisticRegression().fit(X[:300], y[:300])
    model, table, chosen, proba = calibration.compare(base, X[300:], y[300:], np.arange(300))
    assert set(table) == set(calibration.METHODS) and chosen == min(table, key=lambda m: table[m]["brier_multiclass"])
    assert proba.shape == (300, 2) and np.allclose(proba.sum(1), 1) and np.allclose(model.predict_proba(X[:5]).sum(1), 1)


def test_badly_calibrated_models_fail_the_gate():
    card = {"evaluation": {"test": {"roc_auc_ovr_macro": 0.95, "expected_calibration_error": 0.23}}}
    assert train.quality_gate(card)["passed"] is False
    card["evaluation"]["test"]["expected_calibration_error"] = 0.03
    assert train.quality_gate(card)["passed"] is True


# ---------------------------------------------------------------- abstention
@pytest.mark.parametrize("text, why", [
    ("My father has tremor at rest and his handwriting is getting smaller. I am fine.", "someone else"),
    ("The dizziness and balance problems I had last year have completely gone.", "past or resolved"),
    ("Sudden weakness down one side and slurred speech since an hour ago. I also feel dizzy.", "urgent"),
])
def test_no_answer_about_other_people_the_past_or_emergencies(channel, text, why):
    out = synthetic_research.symptom_pattern(symptom_features.extract([{"free_text": text}]))
    assert out["status"] == "abstained" and why in out["reason"], out


def test_independent_out_of_scope_inputs_get_no_answer(channel):
    for name, texts in independent.OUT_OF_SCOPE.items():
        for text in texts:
            out = synthetic_research.symptom_pattern(symptom_features.extract([{"free_text": text}]))
            assert out["status"] == "abstained", (name, text, out)


# ---------------------------------------------------------------- neural course model
def test_neural_model_is_used_where_it_applies_and_can_be_rolled_back(channel, tmp_path, monkeypatch):
    rising = list(np.clip(np.linspace(2, 7, 24), 0, 10))
    used = synthetic_research.series_estimates(_severity(rising))["symptom_severity"]["progression"]
    assert used["model"]["task"] == NEURAL and used["model"]["calibration"]

    for series, name in ((_severity([v * 10 for v in rising]), "symptom_severity"),       # not a 0-10 score
                         (_severity(rising, "tremor_amplitude"), "tremor_amplitude"),    # not a severity score
                         (_severity(rising[:12]), "symptom_severity")):                  # too short
        got = synthetic_research.series_estimates(series)[name]["progression"]
        assert got["model"]["task"] == "progression", got

    shutil.copytree(SHIPPED, tmp_path / "m")
    (tmp_path / "m" / "RETIRED.json").write_text(json.dumps([NEURAL]))
    monkeypatch.setattr(get_settings(), "synthetic_research_dir", str(tmp_path / "m"))
    got = synthetic_research.series_estimates(_severity(rising))["symptom_severity"]["progression"]
    assert got["model"]["task"] == "progression"


def test_tampered_neural_weights_are_refused(tmp_path, monkeypatch):
    shutil.copytree(SHIPPED, tmp_path / "m")
    with open(tmp_path / "m" / NEURAL / "weights.npz", "ab") as f:
        f.write(b"x")
    monkeypatch.setattr(get_settings(), "synthetic_research_dir", str(tmp_path / "m"))
    assert synthetic_research.load(NEURAL)[2] == "model_file_does_not_match_its_card"


def test_numpy_forward_pass_matches_torch():
    torch = pytest.importorskip("torch")
    from ml.research.gpu_train import GRU
    torch.manual_seed(0)
    model = GRU(2, 4).eval()
    x = np.random.default_rng(0).normal(size=(20, 2)).astype(np.float32)
    weights = {k: v.numpy() for k, v in model.state_dict().items()}
    with torch.no_grad():
        expected = model(torch.as_tensor(x[None]))[0].numpy()
    assert np.allclose(gru_numpy.logits(weights, x), expected, atol=1e-5)


def test_weekly_grid_fills_gaps_and_marks_them():
    g = gru_numpy.grid([0, 1, 4], [2, 3, 5], relative=False)
    assert g[:, 0].tolist() == [2, 3, 3, 3, 5] and g[:, 1].tolist() == [0, 0, 1, 1, 0]
    assert len(gru_numpy.grid(list(range(40)), [1] * 40, relative=True)) == gru_numpy.MAX_WEEKS


# ---------------------------------------------------------------- agents
def _state(values):
    return PatientState(patient_id="p", metric_series=_severity(values))


OBSERVED = [{"free_text": "My hand shakes at rest, my handwriting is smaller and I move slowly.", "severity": "6"}]


def test_agent_research_view_is_off_by_default():
    out = orchestrator.research_review(_state([3] * 24), OBSERVED)
    assert out["diagnosis"] is None and out["series"] is None and out["research_review_suggested"] is False


@pytest.mark.parametrize("values", [[2] * 24, list(np.linspace(1, 9, 24))])
@pytest.mark.parametrize("recorded", [None, {"is_emergency": True, "risk_bucket": "critical"}])
def test_orchestrator_never_lowers_or_clears_risk(channel, values, recorded):
    state = _state(values)
    out = orchestrator.research_review(state, OBSERVED, recorded)
    assert out["authority"].startswith("none")
    assert out["recorded_assessment"] == (recorded or {"is_emergency": None, "risk_bucket": None})
    assert state.risk_state.current_risk == {}
    text = out["statement"].lower()
    assert "low risk" not in text and "reassur" not in text.replace("not reassurance", "")
    if recorded:
        assert "stands" in text
    if values[-1] == 9:
        assert out["research_review_suggested"] and out["raised"]


def test_research_signal_carries_orchestrator_view_and_provenance(system, monkeypatch, channel):
    client, db, mail = system
    _as_role(monkeypatch, db, "clinician")
    _save_report(client)
    _assess(client)
    before = json.dumps(db, default=str, sort_keys=True)
    body = client.get("/api/v1/patients/p1/research-signal").json()
    assert body["orchestrator"]["recorded_assessment"]["is_emergency"] is True
    assert body["orchestrator"]["statement"].endswith("risk stands.")
    model = body["diagnosis"]["model"]
    assert model["sha256"] and model["version"] and model["data_kind"] == "synthetic" and model["test_set"]
    assert body["diagnosis"]["status"] == "abstained" and "urgent" in body["diagnosis"]["reason"]
    assert json.dumps(db, default=str, sort_keys=True) == before


# ---------------------------------------------------------------- hardware
def test_no_gpu_is_claimed_without_one():
    info = hardware.detect()
    assert info["cpu"] and info["logical_cores"] >= 1 and hardware.workers() >= 1
    if not info["cuda_available"]:
        assert hardware.why_no_gpu(info) and info["torch_gpu"] is None
    assert hardware.why_no_gpu({"cuda_available": False, "nvidia_driver": None}).startswith("no NVIDIA driver")


def test_out_of_memory_shrinks_the_piece_and_keeps_the_batch_gradient():
    torch = pytest.importorskip("torch")
    from ml.research.gpu_train import train_step
    torch.manual_seed(0)
    x, y = torch.randn(32, 3), torch.randint(0, 2, (32,))
    loss_fn, device = torch.nn.CrossEntropyLoss(), torch.device("cpu")
    scaler = torch.amp.GradScaler("cuda", enabled=False)

    class SmallCard(torch.nn.Linear):
        def forward(self, v):
            if len(v) > 8:
                raise torch.OutOfMemoryError("too big")
            return super().forward(v)

    small = SmallCard(3, 2)
    assert train_step(small, loss_fn, x, y, device, scaler, 32) == 8
    whole = torch.nn.Linear(3, 2)
    whole.load_state_dict(small.state_dict())
    loss_fn(whole(x), y).backward()
    assert torch.allclose(small.weight.grad, whole.weight.grad, atol=1e-6)
