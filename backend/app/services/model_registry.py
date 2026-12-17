"""
One list of every model the app knows about, with its lifecycle state. Listing a model never makes it usable:
each serving path does its own checks.

States: NOT_TRAINED, TRAINING, TRAINED, EVALUATED, RESEARCH_ONLY, VALIDATION_REQUIRED, UNAVAILABLE, RETIRED.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.core.config import get_settings
from app.services import diagnosis_model, research_models, synthetic_research, trajectory_models
from ml.research.train import TASKS
from ml.training.modalities import MODALITIES

_MONITORING = "Monitoring Agent and Orchestrator, clinician research view only"
AGENTS = {"symptom_pattern": "Diagnosis Agent and Orchestrator, clinician research view only", "progression": _MONITORING,
          "anomaly": _MONITORING, "risk_escalation": _MONITORING,
          "medication_response": "None: sandbox only, never used for a patient", "clustering": "None: sandbox only",
          **{f"signal_{m}": "None: sandbox only" for m in ("voice", "gait", "spiral", "tremor")}}


_ALERT_KEYS = {"recall": "alert_recall", "precision": "alert_precision", "specificity": "alert_specificity",
               "f1": "alert_f1", "pr_auc": "alert_pr_auc", "roc_auc": "alert_roc_auc"}


def _alert(card: dict, split: str) -> dict:
    """How the model does at the threshold it actually alerts at; {} for models that do not alert."""
    result = (card.get("evaluation") or {}).get(split) or {}
    if "alerting" in result:
        return result["alerting"]
    return ((card.get("detector_comparison") or {}).get("supervised_model") or {}).get(split) or {}


def _headline(card: dict) -> dict:
    """For an alerting model the class averages at a 0.5 cut-off would hide how many alerts are missed, so the
    alert-threshold numbers are shown in their place."""
    ev = card.get("evaluation") or {}
    keys = ("accuracy", "macro_precision", "macro_recall", "macro_f1", "roc_auc_ovr_macro", "pr_auc_macro",
            "brier_multiclass", "expected_calibration_error", "silhouette", "agreement_with_simulator_pattern_ari")
    out = {}
    for split, values in ev.items():
        if not values:
            continue
        alert = _alert(card, split)
        if alert:
            out[split] = {name: round(alert[k], 3) for k, name in _ALERT_KEYS.items() if k in alert}
            out[split].update({k: round(values[k], 3) for k in ("expected_calibration_error",) if k in values})
        else:
            out[split] = {k: round(values[k], 3) for k in keys if k in values}
    return out


def _report(name: str) -> dict | None:
    try:
        return json.loads((synthetic_research.root() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _independent(task: str, report: dict | None) -> list[dict]:
    """Rows of the stress test that concern this model: label and the numbers as measured."""
    if not report:
        return []
    if task == "symptom_pattern":
        return [{"case": name.replace("_", " "), "answered_share": v["answered_share"],
                 "accuracy_when_answered": v["accuracy_when_answered"]}
                for name, v in report["symptom_pattern"].items() if "answered_share" in v]
    if task in ("risk_escalation", "anomaly"):
        key = "escalation" if task == "risk_escalation" else "anomaly"
        return [{"case": name.replace("_", " "), "recall": v[key].get("recall"), "precision": v[key].get("precision")}
                for name, v in report["series"].items()]
    return []


def synthetic_entries() -> list[dict]:
    folder = synthetic_research.root()
    stress = _report("independent_evaluation.json")
    listed = [(task, title, task) for task, (title, _, _) in TASKS.items()]
    listed.insert(2, (synthetic_research.NEURAL_COURSE, "B2. Symptom-course neural research model", "progression"))
    out = []
    for task, title, served_as in listed:
        entry = {"id": task, "name": title, "group": "synthetic", "used_by": AGENTS[served_as],
                 "classification": "SYNTHETIC · RESEARCH ONLY", "has_sandbox": task in TASKS}
        bundle, card, reason = synthetic_research.load(task)
        if (folder / task / "TRAINING").exists():
            state = "TRAINING"
        elif reason == "not_trained":
            state = "NOT_TRAINED"
        elif reason == "retired":
            state = "RETIRED"
        elif bundle is None:
            state = "UNAVAILABLE"
        elif not card.get("evaluation"):
            state = "TRAINED"
        else:
            state = "RESEARCH_ONLY"
        entry.update(state=state, available=bundle is not None, reason=reason)
        if card:
            test = card.get("evaluation", {}).get("test") or {}
            entry.update(model_type=card.get("algorithm"), version=card.get("version"), trained_at=card.get("created"),
                         training_seconds=card.get("training_seconds"), hardware=card.get("hardware"),
                         datasets=card.get("datasets"), limitations=card.get("limitations"),
                         quality_gate=card.get("quality_gate"), metrics=_headline(card),
                         threshold=card.get("abstention_threshold", card.get("threshold")),
                         sha256=card.get("model_sha256"), development_note=card.get("development_note"),
                         calibration=card.get("calibration"), calibration_comparison=card.get("calibration_comparison"),
                         selected_by=card.get("selected_by"), split=card.get("split"), test_set=card.get("test_set"),
                         reliability=test.get("reliability"), alerting=test.get("alerting"),
                         missed_cases=test.get("missed_cases"), confusion_matrix=test.get("confusion_matrix"),
                         per_class=test.get("per_class"), independent=_independent(task, stress))
            alert = _alert(card, "test")
            if alert:          # the 0.5-cut-off matrix would disagree with what the model actually flags
                c = alert.get("confusion")
                entry.update(confusion_matrix=c and {
                    "labels": ["no event", "event"],
                    "rows_are_true": [[c["true_negative"], c["false_positive"]],
                                      [c["false_negative"], c["true_positive"]]]}, per_class=None)
        out.append(entry)
    return out


def course_comparison() -> dict | None:
    report = _report("progression_comparison.json")
    if not report:
        return None
    return {"candidate": report["candidate"], "promoted": report["promoted"], "rules": report["rules"],
            "frozen_accuracy_gain": report["frozen_accuracy_gain"],
            "contenders": [{"name": name, **{f"{c}_accuracy": r[c]["accuracy"]
                                              for c in ("frozen", "shifted", "independent")},
                            "frozen_brier": r["frozen"]["brier_multiclass"]}
                           for name, r in report["results"].items()]}


def real_data_entries() -> list[dict]:
    """Slots for models trained on real labelled data. Served only by their own guarded loaders."""
    s = get_settings()
    out = []
    for kind, folder in (("diagnosis", s.diagnosis_model_path), ("risk", s.risk_model_path),
                         ("deterioration", s.deterioration_model_path)):
        entry = {"id": kind, "name": f"{kind.title()} model (your labelled data)", "group": "real-data"}
        if not folder:
            entry.update(state="NOT_TRAINED", available=False, reason="not_configured")
        else:
            bundle, reason = diagnosis_model.load(folder)
            if bundle is not None and kind != "diagnosis":
                reason = trajectory_models.why_incompatible(bundle, kind)
            usable = bundle is not None and reason is None
            entry.update(state="VALIDATION_REQUIRED" if usable else "UNAVAILABLE", available=usable, reason=reason)
        out.append(entry)
    for m in research_models.status(s.research_models_dir):
        usable = m["available"]
        out.append({"id": m["modality"], "name": f"{m['modality']} ({m['kind']})", "group": "real-data",
                    "state": "VALIDATION_REQUIRED" if usable else
                    "NOT_TRAINED" if m["reason"] == "no_model_installed" else "UNAVAILABLE",
                    "available": usable, "reason": m["reason"]})
    return out


def gpu_comparison() -> dict | None:
    try:
        report = json.loads((synthetic_research.BACKEND / "runs_gpu" / "REPORT.json").read_text(encoding="utf-8"))
        return {"created": report["created"], "hardware": report["hardware"],
                "tasks": {name: {"training_seconds": t["training_seconds"], "peak_vram_mb": t["peak_vram_mb"],
                                 **{f"{split}_{k}": round(t["evaluation"][split][k], 3)
                                    for split in ("test", "shifted") for k in ("accuracy", "roc_auc_ovr_macro")}}
                          for name, t in report["tasks"].items()}}
    except (OSError, ValueError, KeyError):
        return None


def registry() -> dict:
    assert set(AGENTS) == set(TASKS)
    assert MODALITIES      # real-data slots come from this table
    return {"synthetic_research_enabled": synthetic_research.enabled(),
            "models": synthetic_entries() + real_data_entries(), "neural_comparison": gpu_comparison(),
            "course_comparison": course_comparison(), "experiments": _report("experiments.json") or []}
