"""Signal analyzers against SYNTHETIC signals whose true values are known."""
import io
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.api.routes import signals as routes
from app.main import app
from app.ml import signals
from app.services.auth import get_current_user
from tests.test_workflow_routes import FakeClient

rng = np.random.default_rng(0)


def accel(freq, amp, seconds=10, fs=100, noise=0.02):
    t = np.arange(0, seconds, 1 / fs)
    a = rng.normal(0, noise, (len(t), 3))
    a[:, 0] += amp * np.sin(2 * np.pi * freq * t)
    a[:, 2] += 9.81
    return t.tolist(), a.tolist()


def test_tremor_frequency_and_size():
    r = signals.tremor(*accel(5.0, 1.0))
    assert r["metrics"]["shake_peak_hz"] == pytest.approx(5.0, abs=0.25)
    assert r["metrics"]["tremor_rms_ms2"] == pytest.approx(1 / np.sqrt(2), rel=0.05)     # RMS of a unit sine
    still = signals.tremor(*accel(5.0, 0.0))
    assert "shake_peak_hz" not in still["metrics"] and still["details"]["rhythmic_oscillation"] is False
    assert signals.tremor(*accel(5, 1, seconds=2))["status"] == "abstained"
    assert signals.tremor(*accel(5, 1, fs=15))["status"] == "abstained"


def test_gait_cadence_variability_and_speed():
    r = signals.gait(*accel(1.8, 2.5, seconds=20, noise=0.05), distance_m=24)
    # |a| = |9.81 z + 2.5 sin x|: peaks twice per cycle
    t = np.arange(0, 20, 0.01)
    a = np.zeros((len(t), 3)); a[:, 2] = 9.81 + 2.5 * np.sin(2 * np.pi * 1.8 * t)
    r = signals.gait(t.tolist(), a.tolist(), distance_m=24)
    assert r["metrics"]["cadence_spm"] == pytest.approx(108, abs=2)
    assert r["metrics"]["step_time_cv"] < 0.02 and r["metrics"]["gait_speed_m_s"] == pytest.approx(1.2, abs=0.01)
    assert signals.gait(*accel(1.8, 0.0, seconds=20))["status"] == "abstained"


def wav(freq=150.0, jitter=0.0, shimmer=0.0, noise=0.0, seconds=3, fs=44100, gain=0.5):
    out, total = [], 0
    while total < seconds * fs:
        n = fs / (freq * (1 + rng.normal(0, jitter)))
        ph = np.arange(int(round(n))) / int(round(n))
        cycle = (np.sin(2 * np.pi * ph) + 0.3 * np.sin(4 * np.pi * ph)) * gain * (1 + rng.normal(0, shimmer))
        out.append(cycle); total += len(cycle)
    x = np.concatenate(out) + rng.normal(0, noise, total)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(fs)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_voice_pitch_and_perturbation_ordering():
    clean = signals.voice(wav())["metrics"]
    rough = signals.voice(wav(jitter=0.02, shimmer=0.1, noise=0.03))["metrics"]
    assert clean["voice_f0_hz"] == pytest.approx(150, rel=0.01)
    assert clean["voice_jitter_pct"] < 0.5 < rough["voice_jitter_pct"]
    assert clean["voice_shimmer_pct"] < 2 < rough["voice_shimmer_pct"]
    assert clean["voice_hnr_db"] > rough["voice_hnr_db"] + 5
    assert signals.voice(wav(gain=0.0))["status"] == "abstained"
    with pytest.raises(ValueError):
        signals.voice(b"not audio")


def spiral_points(wobble=0.0, hz=6.0, turns=3, seconds=10, fs=100):
    t = np.arange(0, seconds, 1 / fs)
    th = turns * 2 * np.pi * t / seconds
    r = 12 * th + wobble * np.sin(2 * np.pi * hz * t)
    return np.column_stack([300 + r * np.cos(th), 300 + r * np.sin(th), t]).tolist()


def test_spiral_clean_vs_shaky():
    clean, shaky = signals.spiral(spiral_points())["metrics"], signals.spiral(spiral_points(wobble=6))["metrics"]
    assert clean["spiral_deviation"] < 0.005 < shaky["spiral_deviation"]
    assert shaky["spiral_shake_peak_hz"] == pytest.approx(6, abs=0.4) and "spiral_shake_peak_hz" not in clean
    assert signals.spiral(spiral_points(turns=1))["status"] == "abstained"


def test_routes_save_only_when_asked(monkeypatch):
    db = {"patients": [{"id": "p1"}]}
    monkeypatch.setattr(routes, "get_authed_client", lambda t: FakeClient(db))
    app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
    try:
        c = TestClient(app)
        t, a = accel(5, 1)
        r = c.post("/api/v1/patients/p1/signals/tremor", json={"t": t, "xyz": a}).json()
        assert r["status"] == "measured" and r["saved"] is False and not db.get("metric_readings")
        assert c.post("/api/v1/patients/p1/spiral", json={"points": spiral_points(), "save": True}).json()["saved"]
        assert {x["metric"] for x in db["metric_readings"]} >= {"spiral_deviation"}
        assert c.post("/api/v1/patients/p1/voice", content=wav()).json()["status"] == "measured"
        assert c.post("/api/v1/patients/p1/voice", content=b"junk").status_code == 422
        assert c.post("/api/v1/patients/zz/signals/gait", json={"t": t, "xyz": a}).status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------- faults that would still produce numbers
@pytest.mark.parametrize("damage, why", [
    (lambda t, a: (t, a / 9.81), "gravity"),                              # readings in g
    (lambda t, a: (t, a - [0, 0, 9.81]), "gravity"),                      # gravity removed by the phone
    (lambda t, a: (t, np.tile(a[0], (len(t), 1))), "same value"),         # stuck sensor
    (lambda t, a: (t, np.clip((a - [0, 0, 9.81]) * 40 + [0, 0, 9.81], -19.6, 19.6)), "limit"),
])
def test_faulty_motion_recordings_are_refused(damage, why):
    t, a = (np.asarray(x) for x in accel(5.0, 0.6))
    t, a = damage(t, a)
    for measure in (signals.tremor, signals.gait):
        out = measure(t.tolist(), np.asarray(a).tolist())
        assert out["status"] == "abstained" and why in out["reason"]


def test_turning_the_phone_during_a_tremor_test_is_refused():
    t = np.arange(0, 8, 0.01)
    angle = np.where(t < 4, 0.0, np.pi / 2)
    a = np.c_[9.81 * np.sin(angle), rng.normal(0, 0.02, len(t)), 9.81 * np.cos(angle)]
    assert "turned" in signals.tremor(t.tolist(), a.tolist())["reason"]


def test_noise_that_is_not_a_voice_is_refused_and_quiet_voice_is_marked():
    x = rng.normal(0, 0.1, 44100 * 3)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    assert signals.voice(buf.getvalue())["status"] == "abstained"
    quiet = signals.voice(wav(gain=0.02))
    assert quiet["quality"]["level"] == "limited" and "very quiet recording" in quiet["quality"]["notes"]
    assert signals.voice(wav())["quality"] == {"level": "adequate", "notes": []}


def test_a_spiral_with_the_finger_lifted_is_refused():
    p = np.asarray(spiral_points())
    cut = np.delete(p, np.s_[500:650], axis=0)
    assert "lifting" in signals.spiral(cut.tolist())["reason"]


def test_inputs_far_outside_training_get_no_model_answer():
    from app.services import synthetic_research

    bundle = {"reference_range": {"a": [1.0, 3.0]}}
    assert synthetic_research.unfamiliar(bundle, {"a": 3.9}) == []
    assert synthetic_research.unfamiliar(bundle, {"a": 4.5}) == ["a"]
    assert synthetic_research.unfamiliar(bundle, {"a": float("nan")}) == []
