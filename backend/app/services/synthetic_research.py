"""
Serves the models trained on SYNTHETIC data (ml/research/train.py), through a channel of its own.

Rules this module and its callers keep:
  * off unless SYNTHETIC_RESEARCH_ENABLED=true (patient data only; the model page sandbox uses synthetic input);
  * results are computed when a clinician asks (GET /patients/{id}/research-signal) and are never stored, because
    patients can read their own records. No agent uses them, so they cannot reach findings, consensus, risk, safety,
    actions, notifications, a language model or a patient;
  * abstains rather than guesses; a model that fails its hash, version or quality gate is not run.
The real-data channel (diagnosis_model.py, research_models.py) still refuses synthetic models.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from app.core.config import get_settings
from app.core.metric_semantics import metric_polarity
from app.ml.safe_load import restricted_joblib_load
from app.services import model_monitor, symptom_features
from ml.research import gru_numpy
from ml.research.features import (CONTEXT_CHANNELS, HISTORY_FEATURES, MIN_SERIES, PROFILE_FEATURES, risk_features,
                                  series_features)

logger = logging.getLogger("neuromas.synthetic_research")

BACKEND = Path(__file__).resolve().parents[2]
LABEL = "SYNTHETIC / RESEARCH / DEMONSTRATION"
NOTE = ("Learned from computer-generated data. It is not a diagnosis, not clinically validated, and does not change "
        "any score, alert or recommendation.")
PATTERN_TEXT = {
    "movement_slowing": "movement slowing", "action_tremor": "tremor during action", "episodic_headache": "episodic headache",
    "peripheral_sensory": "numbness and sensation", "cognitive_change": "memory and word-finding",
    "balance_dizziness": "balance and dizziness", "stress_and_sleep": "stress and poor sleep (non-neurological)",
    "medication_side_effect": "possible medicine side effect (non-neurological)",
    "general_medical": "general medical cause (non-neurological)", "ordinary_variation": "ordinary day-to-day variation",
}
MIN_RECOGNISED = 2
MIN_MARGIN = 0.1       # the leading pattern must be clearly ahead of the next one
SERIES_WINDOW_WEEKS = {"progression": 24, "anomaly": 24, "risk_escalation": 20}
PROGRESSION_MIN_SPAN = 16


def root() -> Path:
    configured = Path(get_settings().synthetic_research_dir)
    return configured if configured.is_absolute() else BACKEND / configured


def enabled() -> bool:
    return bool(get_settings().synthetic_research_enabled)


def retired(folder: Path) -> set[str]:
    try:
        return set(json.loads((folder / "RETIRED.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


NEURAL_COURSE = "progression_gru"     # preferred over "progression" where it applies; retire it to roll back
MIN_NEURAL_COVERAGE = 0.6            # share of weeks in the window that have a reading


def model_file(task: str) -> str:
    return "weights.npz" if task == NEURAL_COURSE else "model.joblib"


@lru_cache(maxsize=32)
def _load(path: str, digest: str):
    if path.endswith(".npz"):
        with np.load(path, allow_pickle=False) as stored:      # arrays only: nothing in the file can run
            return {k: stored[k] for k in stored.files}
    return restricted_joblib_load(path)


def health(tasks) -> list[dict]:
    """Whether each model can be served right now: the same checks as serving it, without running it."""
    out = []
    for task in tasks:
        _, card, reason = load(task)
        out.append({"model": task, "version": (card or {}).get("version"), "usable": reason is None, "reason": reason})
    return out


def load(task: str) -> tuple[dict | None, dict | None, str | None]:
    """(bundle, card, None) or (None, card or None, reason). The file hash is checked on every call."""
    folder = root() / task
    path = folder / model_file(task)
    if not path.exists():
        return None, None, "not_trained"
    try:
        card = json.loads((folder / "model_card.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None, None, "model_card_unreadable"
    if digest != card.get("model_sha256"):
        return None, card, "model_file_does_not_match_its_card"
    if card.get("data_kind") != "synthetic":
        return None, card, "not_a_synthetic_research_model"
    if task in retired(root()):
        return None, card, "retired"
    if path.suffix == ".joblib" and str(card.get("sklearn_version", "")).split(".")[:2] != sklearn.__version__.split(".")[:2]:
        return None, card, "trained_with_another_scikit_learn_version"
    if not card.get("quality_gate", {}).get("passed"):
        return None, card, "failed_quality_gate"
    try:
        bundle = _load(str(path), digest)
    except Exception as exc:
        logger.warning("synthetic_model_unusable task=%s error=%s", task, type(exc).__name__)
        return None, card, "model_unreadable"
    return bundle, card, None


def _result(task: str, card: dict | None, **fields) -> dict:
    model = None if card is None else {"task": task, "version": card.get("version"), "algorithm": card.get("algorithm"),
                                       "sha256": card.get("model_sha256"), "data_kind": card.get("data_kind"),
                                       "trained_at": card.get("created"), "calibration": card.get("calibration"),
                                       "test_set": card.get("test_set")}
    model_monitor.record(task, (card or {}).get("version"), fields.get("status"), fields.get("reason"))
    return {"label": LABEL, "note": NOTE, "model": model, **fields}


def _proba(bundle: dict, rows: list[dict]) -> np.ndarray:
    X = pd.DataFrame(rows).reindex(columns=bundle["features"]).astype(float)
    return bundle["model"].predict_proba(X.to_numpy())


def unfamiliar(bundle: dict, values: dict) -> list[str]:
    """Inputs far outside what the model saw in training: further beyond the training range than half its width.
    A model's probability for such an input means nothing, however confident it looks."""
    out = []
    for name, (low, high) in (bundle.get("reference_range") or {}).items():
        value = values.get(name)
        if value is None or not np.isfinite(value):
            continue
        margin = 0.5 * (high - low) or 0.5 * max(abs(high), 1.0)
        if value < low - margin or value > high + margin:
            out.append(name)
    return out


# Naming this would tell a clinician that described symptoms are nothing. The model may rank it, never answer it.
NEVER_OFFERED = ("ordinary_variation",)


def fits_one_pattern(bundle: dict, said: list[str]) -> bool:
    check = bundle.get("fits_one_pattern")
    if not check:
        return True
    row = np.array([[s in said for s in check["symptoms"]]], float)
    return float(check["model"].predict_proba(row)[0, 1]) >= check["floor"]


def symptom_pattern(features: dict) -> dict:
    """`features` is the output of symptom_features.extract()."""
    bundle, card, reason = load("symptom_pattern")
    if bundle is None:
        return _result("symptom_pattern", card, status="unavailable", reason=reason)
    said = features["recognised_symptoms"]
    missing = [f for f in ("age", "duration_weeks", "severity") if f not in features["values"]]
    base = {"recorded": {"symptoms": said, "denied": features["denied_symptoms"], "missing": missing,
                         "symptoms_not_mentioned": features["not_mentioned"]},
            "provenance": features["provenance"]}
    if features.get("urgent_warning_signs"):
        # the research model knows no emergencies, so any pattern it named here could only reassure
        return _result("symptom_pattern", card, status="abstained",
                       reason="urgent warning signs are recorded: the safety rules apply, not this model", **base)
    if features.get("context_warnings"):
        return _result("symptom_pattern", card, status="abstained",
                       reason=f"{' and '.join(features['context_warnings'])}: it cannot tell what applies now", **base)
    if len(said) < MIN_RECOGNISED:
        return _result("symptom_pattern", card, status="abstained",
                       reason=f"fewer than {MIN_RECOGNISED} recognised symptoms", **base)
    row = features["values"]
    proba = _proba(bundle, [row] + [{k: v for k, v in row.items() if k != s} for s in said])
    classes = bundle["classes"]
    order = np.argsort(-proba[0])[:3]
    top = int(order[0])
    ranked = [{"pattern": classes[i], "description": PATTERN_TEXT.get(classes[i], classes[i]),
               "probability": round(float(proba[0, i]), 3)} for i in order]
    drops = sorted(((s, float(proba[0, top] - proba[n + 1, top])) for n, s in enumerate(said)), key=lambda x: -x[1])
    because = [{"symptom": s, "effect": round(d, 3)} for s, d in drops if d > 0.005][:3]
    if proba[0, top] < bundle["threshold"] or proba[0, top] - proba[0, order[1]] < MIN_MARGIN:
        return _result("symptom_pattern", card, status="abstained",
                       reason="ambiguous: no simulated pattern is clearly ahead", ranked=ranked,
                       threshold=bundle["threshold"], **base)
    if classes[top] in NEVER_OFFERED:
        return _result("symptom_pattern", card, status="abstained",
                       reason="nothing specific stands out, which is not a sign that nothing is wrong", ranked=ranked,
                       threshold=bundle["threshold"], **base)
    if not fits_one_pattern(bundle, said):
        return _result("symptom_pattern", card, status="abstained",
                       reason="the symptoms described do not fit any one simulated pattern", ranked=ranked,
                       threshold=bundle["threshold"], **base)
    return _result("symptom_pattern", card, status="predicted", ranked=ranked, because_of=because,
                   threshold=bundle["threshold"], **base)


# ---------------------------------------------------------------- series ------------------------------------------
def weekly(times: list, values: list) -> tuple[list[float], list[float]]:
    """One median value per week, the spacing the models were trained on."""
    frame = pd.DataFrame({"t": pd.to_datetime(pd.Series(times, dtype=object), utc=True, errors="coerce"),
                          "v": pd.to_numeric(pd.Series(values, dtype=object), errors="coerce")}).dropna()
    if frame.empty:
        return [], []
    week = ((frame["t"] - frame["t"].min()).dt.total_seconds() // (7 * 86400)).astype(int)
    grouped = frame.groupby(week)["v"].median()
    return [float(w) for w in grouped.index], [float(v) for v in grouped]


def _window(weeks: list, values: list, length: int) -> tuple[list, list]:
    keep = [i for i, w in enumerate(weeks) if w > (weeks[-1] if weeks else 0) - length]
    return [weeks[i] for i in keep], [values[i] for i in keep]


def _series_model(task: str, feats: dict | None, short: str) -> dict:
    bundle, card, reason = load(task)
    if bundle is None:
        return _result(task, card, status="unavailable", reason=reason)
    if feats is None:
        return _result(task, card, status="abstained", reason=short)
    if odd := unfamiliar(bundle, feats):
        return _result(task, card, status="abstained",
                       reason=f"inputs unlike anything the model was trained on: {', '.join(odd[:3])}")
    proba = _proba(bundle, [feats])[0]
    classes = bundle["classes"]
    if task in ("anomaly", "risk_escalation"):
        p = float(proba[classes.index(1)])
        flag = p >= bundle["alert_threshold"]
        return _result(task, card, status="predicted", flagged=bool(flag), probability=round(p, 3),
                       alert_threshold=round(float(bundle["alert_threshold"]), 3), inputs=_round(feats))
    top = int(proba.argmax())
    ranked = {c: round(float(proba[i]), 3) for i, c in enumerate(classes)}
    if proba[top] < bundle["threshold"]:
        return _result(task, card, status="abstained", reason="ambiguous course", probabilities=ranked)
    return _result(task, card, status="predicted", course=classes[top], probabilities=ranked, inputs=_round(feats))


def _neural_course(weeks: list, values: list) -> dict | None:
    """None when the neural model does not apply; the served logistic model is then used."""
    bundle, card, _ = load(NEURAL_COURSE)
    if bundle is None or len(weeks) < MIN_SERIES:
        return None
    span = weeks[-1] - weeks[0]
    covered = len(weeks) / (span + 1)
    if span < PROGRESSION_MIN_SPAN or covered < MIN_NEURAL_COVERAGE or min(values) < 0 or max(values) > 10:
        return None                                  # it was trained on 0-10 severity scores only
    proba = gru_numpy.probabilities(bundle, weeks, values, card["relative_to_baseline"])
    classes = card["classes"]
    top = int(proba.argmax())
    ranked = {c: round(float(proba[i]), 3) for i, c in enumerate(classes)}
    if proba[top] < card["threshold"]:
        return _result(NEURAL_COURSE, card, status="abstained", reason="ambiguous course", probabilities=ranked)
    return _result(NEURAL_COURSE, card, status="predicted", course=classes[top], probabilities=ranked)


def _round(d: dict) -> dict:
    """The summaries a reader can check. A week with no reading is unknown (NaN), which JSON cannot carry, and the
    week-by-week values are the series itself, so those are not repeated."""
    return {k: round(float(v), 3) for k, v in d.items() if k not in HISTORY_FEATURES and np.isfinite(v)}


def series_estimates(series: dict[str, tuple[list, list]]) -> dict:
    """{metric: {anomaly, progression, risk_escalation?}} for metrics whose direction is known."""
    by_week = {m: weekly(*v) for m, v in series.items()}
    out: dict[str, dict] = {}
    for metric, (weeks, values) in by_week.items():
        polarity = metric_polarity(metric)
        if polarity == "unknown":
            out[metric] = {"status": "abstained", "reason": "unknown whether higher is better or worse for this metric"}
            continue
        oriented = values if polarity == "higher_worse" else [-v for v in values]
        entry = {}
        for task in ("anomaly", "progression"):
            w, y = _window(weeks, oriented, SERIES_WINDOW_WEEKS[task])
            feats = series_features(w, y)
            short = f"needs readings in at least {MIN_SERIES} different weeks"
            if task == "progression" and feats and feats["span_weeks"] < PROGRESSION_MIN_SPAN:
                feats, short = None, f"needs a history of at least {PROGRESSION_MIN_SPAN} weeks"
            entry[task] = _series_model(task, feats, short)
        is_severity = "severity" in metric.lower() and "sleep" not in metric.lower()
        if is_severity and polarity == "higher_worse":
            neural = _neural_course(*_window(weeks, values, SERIES_WINDOW_WEEKS["progression"]))
            if neural is not None:
                entry["progression"] = neural
        if is_severity:
            w, y = _window(weeks, oriented, SERIES_WINDOW_WEEKS["risk_escalation"])
            context = {}
            for channel in CONTEXT_CHANNELS:
                cw, cv = _window(*by_week.get(channel, ([], [])), SERIES_WINDOW_WEEKS["risk_escalation"])
                if channel == "adherence" and cv and max(cv) > 1.5:
                    cv = [v / 100 for v in cv]
                context[channel] = (cw, cv)
            entry["risk_escalation"] = _series_model(
                "risk_escalation", risk_features(w, y, context),
                f"needs {', '.join(CONTEXT_CHANNELS)} as well as severity, each in at least {MIN_SERIES} weeks")
        out[metric] = entry
    return out


def signal(kind: str, **kwargs) -> dict | None:
    """One part of the clinician's research panel. None when the channel is off; never raises."""
    if not enabled():
        return None
    try:
        if kind == "symptoms":
            return symptom_pattern(kwargs["features"])
        return {"label": LABEL, "note": NOTE, "metrics": series_estimates(kwargs["series"])}
    except Exception as exc:       # a research extra must never break the screen that asks for it
        logger.warning("synthetic_research_failed kind=%s error=%s", kind, type(exc).__name__)
        return {"label": LABEL, "status": "unavailable", "reason": "research_model_error"}
