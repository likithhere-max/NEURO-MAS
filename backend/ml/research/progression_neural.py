"""
Symptom course: is the neural model really better than the served one? (docs/EXPERIMENT_PROTOCOL.md, P3)

    python -m ml.research.progression_neural      # after ml.synthetic.build and ml.research.train; needs torch

Same target, same patients, same weeks for every contender. Fit on train patients, stop early on selection patients,
temperature on calibration patients; result on the frozen cohort and on the independent generator. If the neural
model passes the promotion rule written beforehand, its weights are saved for the app (ml/research/gru_numpy.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.services.synthetic_research import _load

from ml.research.features import series_features
from ml.research.gpu_train import GRU, fit, predict_logits
from ml.research.train import BASE_LIMITS, LABEL, split
from ml.research import evaluate, gru_numpy, hardware, independent

SEED = 0
WINDOWS = (16, 20, 24)
INDEPENDENT_PATIENTS = 1000
ACCURACY_MARGIN = 0.02
TARGET_ACCURACY = 0.85          # for abstention, the same as the served course model


def sequences(frame: pd.DataFrame, relative: bool, weeks: int = 24):
    seqs, ys, ids = [], [], []
    for pid, g in frame.groupby("patient_id", sort=False):
        g = g[g["week"] <= weeks - 1]
        x = gru_numpy.grid(g["week"], g["severity"], relative)
        seqs.append(np.pad(x, ((weeks - len(x), 0), (0, 0)), mode="edge"))     # first two weeks are never missing
        ys.append(g["course"].iloc[0])
        ids.append(pid)
    return np.stack(seqs), np.asarray(ys), np.asarray(ids)


def served_probabilities(bundle: dict, frame: pd.DataFrame, weeks: int = 24) -> np.ndarray:
    rows = [series_features(g[g["week"] < weeks]["week"], g[g["week"] < weeks]["severity"]) or {}
            for _, g in frame.groupby("patient_id", sort=False)]
    return bundle["model"].predict_proba(pd.DataFrame(rows).reindex(columns=bundle["features"]).to_numpy(float))


def temperature(logits: torch.Tensor, y: torch.Tensor) -> float:
    grid = np.exp(np.linspace(np.log(0.3), np.log(5), 200))
    return float(grid[np.argmin([float(torch.nn.functional.cross_entropy(logits / t, y)) for t in grid])])


def train_gru(frame: pd.DataFrame, relative: bool, device, batch: int, epochs: int):
    X, y, ids = sequences(frame, relative)
    part = split(ids)
    classes = sorted(set(y.tolist()))
    yi = np.array([classes.index(v) for v in y])
    mean, std = X[part == 0].mean((0, 1)), X[part == 0].std((0, 1)) + 1e-6
    Xn = ((X - mean) / std).astype(np.float32)
    torch.manual_seed(SEED)
    with tempfile.TemporaryDirectory() as folder:
        started = time.perf_counter()
        model, used = fit(GRU(2, len(classes)), Xn, yi, part, device, epochs=epochs, batch=batch,
                          folder=Path(folder), stop_on=(1,))
        seconds = time.perf_counter() - started
    cal = part == 2
    cal_logits = predict_logits(model, torch.as_tensor(Xn[cal]), device)
    t = temperature(cal_logits, torch.as_tensor(yi[cal]))
    threshold = evaluate.choose_threshold(y[cal], torch.softmax(cal_logits / t, 1).numpy(), classes, TARGET_ACCURACY)
    weights = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
    weights.update(input_mean=mean, input_std=std, temperature=np.float64(t))
    return weights, classes, {"training_seconds": round(seconds, 1), "epochs_run": used, "temperature": round(t, 3),
                              "abstention_threshold": threshold}


def numpy_probabilities(weights, frame: pd.DataFrame, relative: bool, weeks: int = 24) -> np.ndarray:
    """Exactly what the app computes."""
    return np.stack([gru_numpy.probabilities(weights, g[g["week"] < weeks]["week"],
                                             g[g["week"] < weeks]["severity"], relative)
                     for _, g in frame.groupby("patient_id", sort=False)])


def raw_values_logistic(frame: pd.DataFrame, relative: bool):
    """Ablation: a linear model on the very same weekly inputs as the GRU."""
    X, y, ids = sequences(frame, relative)
    part = split(ids)
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000)).fit(X[part == 0].reshape((part == 0).sum(), -1), y[part == 0])
    return lambda f: model.predict_proba(sequences(f, relative)[0].reshape(f["patient_id"].nunique(), -1))


def labels(frame: pd.DataFrame) -> np.ndarray:
    return frame.groupby("patient_id", sort=False)["course"].first().to_numpy()


def run(data_dir: Path, artifacts: Path, *, batch: int = 128, epochs: int = 60, require_gpu: bool = False) -> dict:
    device = hardware.select_device(require_gpu=require_gpu)
    frames = {n: pd.read_csv(data_dir / f"{f}.csv.gz") for n, f in
              (("development", "longitudinal"), ("frozen", "longitudinal_frozen"), ("shifted", "longitudinal_shifted"))}
    frames["independent"] = independent.timelines(INDEPENDENT_PATIENTS)
    dev = frames["development"]
    ids = dev.groupby("patient_id", sort=False).head(1)["patient_id"].to_numpy()
    part = split(ids)
    selection = dev[dev["patient_id"].isin(ids[part == 1])]

    served = _load(str(artifacts / "progression" / "model.joblib"), "served")
    classes = list(served["classes"])
    contenders = {"served_logistic_on_features": lambda f, w=24: served_probabilities(served, f, w)}
    grus, info = {}, {}
    for relative, name in ((False, "gru_recorded_severity"), (True, "gru_relative_to_baseline")):
        weights, gru_classes, meta = train_gru(dev, relative, device, batch, epochs)
        assert gru_classes == classes
        grus[name], info[name] = (weights, relative), meta
        contenders[name] = lambda f, w=24, weights=weights, relative=relative: numpy_probabilities(weights, f, relative, w)
    for relative, name in ((False, "logistic_on_weekly_severity"), (True, "logistic_on_weekly_relative")):
        fn = raw_values_logistic(dev, relative)
        contenders[name] = lambda f, w=24, fn=fn: fn(f) if w == 24 else None

    results = {}
    for name, fn in contenders.items():
        results[name] = {"selection": evaluate.report(labels(selection), fn(selection), classes)}
        for cohort in ("frozen", "shifted", "independent"):
            results[name][cohort] = evaluate.report(labels(frames[cohort]), fn(frames[cohort]), classes)
        by_window = {}
        for w in WINDOWS:
            p = fn(frames["frozen"], w)
            if p is not None:
                by_window[str(w)] = evaluate.report(labels(frames["frozen"]), p, classes)["accuracy"]
        results[name]["frozen_accuracy_by_weeks_of_history"] = by_window

    candidate = min(grus, key=lambda n: results[n]["selection"]["brier_multiclass"])
    truth = labels(frames["frozen"])
    index = np.asarray(classes)
    right = {n: index[contenders[n](frames["frozen"]).argmax(1)] == truth for n in (candidate, "served_logistic_on_features")}
    gain = right[candidate].astype(float) - right["served_logistic_on_features"].astype(float)
    interval = evaluate.bootstrap(np.arange(len(gain)), lambda i: gain[i].mean(), rounds=2000)
    a, b = results[candidate], results["served_logistic_on_features"]
    rules = {
        "lower_brier_on_selection_patients": a["selection"]["brier_multiclass"] < b["selection"]["brier_multiclass"],
        "frozen_accuracy_gain_interval_above_zero": interval[0] > 0,
        "not_worse_on_independent_generator": a["independent"]["accuracy"] >= b["independent"]["accuracy"] - ACCURACY_MARGIN,
    }
    return {"label": LABEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "hardware": hardware.describe(device), "classes": classes, "candidate": candidate,
            "candidate_weights": grus[candidate], "training": info, "results": results,
            "frozen_accuracy_gain": {"mean": float(gain.mean()), "interval_95": interval}, "rules": rules,
            "promoted": all(rules.values())}


def save(report: dict, artifacts: Path, frozen: pd.DataFrame) -> None:
    artifacts.mkdir(parents=True, exist_ok=True)
    weights, relative = report.pop("candidate_weights")
    folder = artifacts / "progression_gru"
    folder.mkdir(parents=True, exist_ok=True)
    (artifacts / "progression_comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    if not report["promoted"]:
        return
    np.savez(folder / "weights.npz", **weights)
    test = report["results"][report["candidate"]]["frozen"]
    confidence_threshold = report["training"][report["candidate"]]["abstention_threshold"]
    proba = numpy_probabilities(weights, frozen, relative)
    test = {**test, "with_abstention": evaluate.selective(labels(frozen), proba, report["classes"], confidence_threshold)}
    card = {"task": "progression_gru", "title": "B2. Symptom-course neural research model", "label": LABEL,
            "data_kind": "synthetic", "version": "1.0.0", "created": report["created"],
            "algorithm": "2-layer GRU, 64 units", "classes": report["classes"], "relative_to_baseline": bool(relative),
            "threshold": confidence_threshold, "calibration": "temperature on separate patients",
            "calibration_method": "temperature", "hardware": report["hardware"],
            "training_seconds": report["training"][report["candidate"]]["training_seconds"],
            "selected_by": "promotion rule written beforehand (docs/EXPERIMENT_PROTOCOL.md)",
            "promotion_rules": report["rules"], "frozen_accuracy_gain_over_served": report["frozen_accuracy_gain"],
            "test_set": "frozen cohort: another seed, scored once",
            "evaluation": {"test": test, "shifted": report["results"][report["candidate"]]["shifted"],
                           "independent": report["results"][report["candidate"]]["independent"]},
            "limitations": BASE_LIMITS + ["Applies only to severity scores from 0 to 10.",
                                          "Previous model (progression) is kept and used when this one cannot be."],
            "model_sha256": hashlib.sha256((folder / "weights.npz").read_bytes()).hexdigest(),
            "quality_gate": {"passed": True, "rule": "promotion rule", "value": round(test["roc_auc_ovr_macro"], 3)}}
    (folder / "model_card.json").write_text(json.dumps(card, indent=2) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/synthetic/generated"))
    ap.add_argument("--artifacts", type=Path, default=Path("ml/research_artifacts"))
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--out", type=Path, default=None, help="write here instead, leaving --artifacts untouched")
    ap.add_argument("--require-gpu", action="store_true")
    a = ap.parse_args(argv)
    hardware.seed_everything(SEED)
    report = run(a.data, a.artifacts, batch=a.batch, epochs=a.epochs, require_gpu=a.require_gpu)
    save(report, a.out or a.artifacts, pd.read_csv(a.data / "longitudinal_frozen.csv.gz"))
    for name, r in report["results"].items():
        print(f"{name:30}", " ".join(f"{c}={r[c]['accuracy']:.3f}" for c in ("selection", "frozen", "shifted", "independent")),
              f"brier={r['frozen']['brier_multiclass']:.3f} ece={r['frozen']['expected_calibration_error']:.3f}",
              r["frozen_accuracy_by_weeks_of_history"])
    print("candidate", report["candidate"], report["frozen_accuracy_gain"], report["rules"], "promoted", report["promoted"])


if __name__ == "__main__":
    main()
