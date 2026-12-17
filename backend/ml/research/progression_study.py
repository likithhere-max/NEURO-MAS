"""
Disease-course model, second round (docs/EXPERIMENT_PROTOCOL.md, S4). SYNTHETIC. Needs torch.

    python -m ml.research.progression_study --out ml/research_artifacts/_candidates/latest
    python -m ml.research.registry promote ml/research_artifacts/_candidates/latest progression_gru --reason "..."
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

from app.services.synthetic_research import _load
from ml.research import evaluate, gru_numpy, hardware, independent
from ml.research.progression_neural import labels, numpy_probabilities, sequences, served_probabilities
from ml.research.train import BASE_LIMITS, LABEL, split
from ml.synthetic import engine

SEEDS = (0, 1, 2)
EPOCHS, PATIENCE, BATCH = 90, 15, 64
EXTRA_PATIENTS = 6000
CONDITIONS = ("clean", "more_weeks_missing", "four_week_gap", "last_12_weeks", "added_noise")


# ---------------------------------------------------------------- conditions ---------------------------------------
def perturb(frame: pd.DataFrame, condition: str, seed: int = 1) -> pd.DataFrame:
    """The same patients, recorded worse. The first reading of the window is always kept."""
    if condition == "clean":
        return frame
    r = np.random.default_rng([seed, CONDITIONS.index(condition)])
    out = []
    for _, g in frame.groupby("patient_id", sort=False):
        g = g.copy()
        if condition == "more_weeks_missing":
            keep = r.random(len(g)) > 0.25
        elif condition == "four_week_gap":
            start = int(r.integers(3, 18))
            keep = ~g["week"].between(start, start + 3).to_numpy(copy=True)
        elif condition == "last_12_weeks":
            keep = (g["week"] >= 12).to_numpy(copy=True)
        else:
            keep = np.ones(len(g), bool)
            g["severity"] = np.clip(g["severity"] + r.normal(0, 0.5, len(g)), 0, 10)
        keep = np.array(keep)
        keep[np.argmax(g["week"].to_numpy() >= (12 if condition == "last_12_weeks" else 0))] = True
        out.append(g[keep])
    return pd.concat(out, ignore_index=True)


# ---------------------------------------------------------------- training ----------------------------------------
class Net(nn.Module):
    def __init__(self, kind: str, classes: int, hidden: int = 64):
        super().__init__()
        self.rnn_kind = kind
        self.rnn = {"gru": nn.GRU, "lstm": nn.LSTM}[kind](2, hidden, 2, batch_first=True, dropout=0.2)
        self.head = nn.Linear(hidden, classes)

    def forward(self, x):
        return self.head(self.rnn(x)[0][:, -1])


def augment(x: np.ndarray, r: np.random.Generator) -> np.ndarray:
    """A training batch (n, weeks, [value, missing]) recorded worse, at random: shorter, with gaps and noise."""
    x = x[:, -int(r.integers(10, x.shape[1] + 1)):].copy()
    n, length, _ = x.shape
    value, missing = x[..., 0], x[..., 1] > 0.5
    value = np.where(missing, value, np.clip(value + r.normal(0, 1, value.shape) * r.uniform(0, 0.5, (n, 1)), 0, 10))
    missing = missing | (r.random((n, length)) < r.uniform(0, 0.3, (n, 1)))
    start = r.integers(1, length, n)
    size = r.integers(0, 6, n)
    week = np.arange(length)[None]
    missing |= (week >= start[:, None]) & (week < (start + size)[:, None])
    missing[:, 0] = False
    last = np.maximum.accumulate(np.where(missing, 0, week), axis=1)      # carry the last reading forward
    return np.stack([np.take_along_axis(value, last, 1), missing], axis=-1).astype(np.float32)


def train_net(kind: str, X: np.ndarray, y: np.ndarray, stop: list, classes: int, seed: int, augmented: bool):
    """`stop` is a list of raw (X, y) sets whose mean cross-entropy decides when to stop."""
    torch.manual_seed(seed)
    r = np.random.default_rng(seed)
    mean, std = X.mean((0, 1)), X.std((0, 1)) + 1e-6
    norm = lambda a: torch.from_numpy(((a - mean) / std).astype(np.float32))
    model = Net(kind, classes)
    opt = torch.optim.AdamW(model.parameters(), lr=4e-3, weight_decay=1e-2)
    steps = int(np.ceil(len(X) / BATCH))
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, EPOCHS * steps)
    best, state, waited = np.inf, None, 0
    checks = [(norm(a), torch.from_numpy(b)) for a, b in stop]
    for epoch in range(EPOCHS):
        model.train()
        order = r.permutation(len(X))
        for k in range(steps):
            rows = order[k * BATCH:(k + 1) * BATCH]
            batch = augment(X[rows], r) if augmented else X[rows]
            loss = nn.functional.cross_entropy(model(norm(batch)), torch.from_numpy(y[rows]))
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            schedule.step()
        model.eval()
        with torch.no_grad():
            value = float(np.mean([float(nn.functional.cross_entropy(model(a), b)) for a, b in checks]))
        if value < best - 1e-4:
            best, state, waited = value, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            waited += 1
            if waited >= PATIENCE:
                break
    model.load_state_dict(state)
    model.eval()
    return model, mean, std, epoch + 1


def export(model: Net, mean, std, temperature: float) -> dict:
    """Weights under the names gru_numpy expects."""
    weights = {k.replace("rnn.", f"{model.rnn_kind}."): v.numpy() for k, v in model.state_dict().items()}
    weights.update(input_mean=mean, input_std=std, temperature=np.float64(temperature))
    return weights


def fit_temperature(model: Net, mean, std, sets: list) -> float:
    with torch.no_grad():
        logits = torch.cat([model(torch.from_numpy(((a - mean) / std).astype(np.float32))) for a, _ in sets])
    y = torch.from_numpy(np.concatenate([b for _, b in sets]))
    grid = np.exp(np.linspace(np.log(0.3), np.log(5), 200))
    return float(grid[np.argmin([float(nn.functional.cross_entropy(logits / t, y)) for t in grid])])


# ---------------------------------------------------------------- study -------------------------------------------
def condition_arrays(frame: pd.DataFrame, classes: list) -> dict:
    """Raw (X, y) per condition, for early stopping and calibration. The 12-week condition is cut to 12 steps."""
    out = {}
    for c in CONDITIONS:
        X, y, _ = sequences(perturb(frame, c), False)
        out[c] = (X[:, -12:] if c == "last_12_weeks" else X, np.array([classes.index(v) for v in y]))
    return out


def measure(fn, cohort: pd.DataFrame, classes: list) -> tuple[dict, np.ndarray]:
    """{condition: report}, and per-patient share of conditions answered correctly."""
    reports, right = {}, []
    for c in CONDITIONS:
        seen = perturb(cohort, c, seed=7)
        p, truth = fn(seen), labels(seen)
        reports[c] = evaluate.report(truth, p, classes)
        right.append(np.asarray(classes)[p.argmax(1)] == truth)
    return reports, np.mean(right, axis=0)


def run(data_dir: Path, artifacts: Path, out: Path) -> dict:
    started = time.perf_counter()
    dev = pd.read_csv(data_dir / "longitudinal.csv.gz")
    sealed = pd.read_csv(data_dir / "longitudinal_sealed.csv.gz")
    ids = dev.groupby("patient_id", sort=False).head(1)["patient_id"].to_numpy()
    part = split(ids)
    cohort = lambda k: dev[dev["patient_id"].isin(ids[part == k])]
    X, y, _ = sequences(cohort(0), False)
    classes = sorted(dev["course"].unique().tolist())
    yi = np.array([classes.index(v) for v in y])
    extra = engine.timelines(engine.DEV, len(ids) + EXTRA_PATIENTS)
    extra = extra[~extra["patient_id"].isin(ids)]
    Xe, ye, _ = sequences(extra, False)
    X_more, y_more = np.concatenate([X, Xe]), np.concatenate([yi, np.array([classes.index(v) for v in ye])])
    stop, calibrate = condition_arrays(cohort(1), classes), condition_arrays(cohort(2), classes)
    selection = cohort(1)

    kinds = {"gru_augmented": ("gru", X, yi), "lstm_augmented": ("lstm", X, yi),
             "gru_augmented_more_patients": ("gru", X_more, y_more)}
    trained: dict = {}
    for name, (kind, Xk, yk) in kinds.items():
        for seed in SEEDS:
            t0 = time.perf_counter()
            model, mean, std, epochs = train_net(kind, Xk, yk, list(stop.values()), len(classes), seed, True)
            temp = fit_temperature(model, mean, std, list(calibrate.values()))
            weights = export(model, mean, std, temp)
            reports, _ = measure(lambda f, w=weights: numpy_probabilities(w, f, False), selection, classes)
            brier = float(np.mean([reports[c]["brier_multiclass"] for c in CONDITIONS]))
            trained[(name, seed)] = {"weights": weights, "selection_brier": brier, "epochs": epochs,
                                     "temperature": temp, "seconds": round(time.perf_counter() - t0, 1),
                                     "patients": len(Xk)}
            print(f"{name:30} seed {seed} selection brier {brier:.4f} epochs {epochs}", flush=True)
    median = {n: float(np.median([trained[(n, s)]["selection_brier"] for s in SEEDS])) for n in kinds}
    kind = min(median, key=median.get)
    seed = min(SEEDS, key=lambda s: trained[(kind, s)]["selection_brier"])
    best = trained[(kind, seed)]

    served_w = _load(str(artifacts / "progression_gru" / "weights.npz"), "study")
    served_card = json.loads((artifacts / "progression_gru" / "model_card.json").read_text())
    logistic = _load(str(artifacts / "progression" / "model.joblib"), "study")
    contenders = {"served_gru": lambda f: numpy_probabilities(served_w, f, served_card["relative_to_baseline"]),
                  "logistic_on_features": lambda f: served_probabilities(logistic, f),
                  **{f"{n}_seed{s}": (lambda f, w=v["weights"]: numpy_probabilities(w, f, False))
                     for (n, s), v in trained.items()}}
    outside = {"sealed": sealed, "shifted": pd.read_csv(data_dir / "longitudinal_shifted.csv.gz"),
               "independent": independent.timelines(1000)}
    results, right = {}, {}
    for name, fn in contenders.items():
        results[name] = {}
        results[name]["sealed"], right[name] = measure(fn, outside["sealed"], classes)
        for other in ("shifted", "independent"):
            results[name][other] = evaluate.report(labels(outside[other]), fn(outside[other]), classes)

    candidate = f"{kind}_seed{seed}"
    gain = right[candidate] - right["served_gru"]
    interval = evaluate.bootstrap(np.arange(len(gain)), lambda i: gain[i].mean(), rounds=2000)
    a, b = results[candidate], results["served_gru"]
    rules = {"higher_accuracy_across_conditions": interval[0] > 0,
             "clean_accuracy_not_lower_by_over_0.01":
                 a["sealed"]["clean"]["accuracy"] >= b["sealed"]["clean"]["accuracy"] - 0.01,
             "clean_calibration_error_at_most_0.05": a["sealed"]["clean"]["expected_calibration_error"] <= 0.05,
             "independent_not_lower_by_over_0.02": a["independent"]["accuracy"] >= b["independent"]["accuracy"] - 0.02}
    proba = contenders[candidate](sealed)
    # abstention threshold from calibration patients, as for the served model
    cal_p = numpy_probabilities(best["weights"], cohort(2), False)
    threshold = evaluate.choose_threshold(labels(cohort(2)), cal_p, classes, 0.85)
    report = {"label": LABEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "classes": classes, "conditions": list(CONDITIONS), "candidate": candidate,
              "median_selection_brier": median, "seeds": list(SEEDS),
              "training": {f"{n}_seed{s}": {k: v[k] for k in ("selection_brier", "epochs", "temperature", "seconds",
                                                              "patients")} for (n, s), v in trained.items()},
              "results": results, "accuracy_gain_across_conditions": {"mean": float(gain.mean()),
                                                                      "interval_95": interval},
              "rules": rules, "promoted": all(rules.values()), "abstention_threshold": threshold,
              "total_seconds": round(time.perf_counter() - started, 1),
              "hardware": hardware.describe(torch.device("cpu"))}
    if report["promoted"]:
        folder = out / "progression_gru"
        folder.mkdir(parents=True, exist_ok=True)
        np.savez(folder / "weights.npz", **best["weights"])
        test = {**a["sealed"]["clean"],
                "with_abstention": evaluate.selective(labels(sealed), proba, classes, threshold)}
        card = {"task": "progression_gru", "title": "B2. Symptom-course neural research model", "label": LABEL,
                "data_kind": "synthetic", "version": "1.1.0", "created": report["created"],
                "algorithm": f"2-layer {kind.split('_')[0].upper()}, 64 units, trained with gaps, noise and short histories",
                "classes": classes, "relative_to_baseline": False, "threshold": threshold,
                "calibration": "temperature on separate patients", "calibration_method": "temperature",
                "hardware": report["hardware"], "training_seconds": best["seconds"], "seed": seed,
                "training_patients": best["patients"],
                "selected_by": "lowest Brier score over five recording conditions on selection patients",
                "promotion_rules": rules, "frozen_accuracy_gain_over_served": report["accuracy_gain_across_conditions"],
                "test_set": "sealed cohort: another seed, scored once",
                "datasets": [{"name": "longitudinal", "seed": engine.DEV.seed},
                             {"name": "longitudinal_sealed", "seed": engine.SEALED.seed}],
                "evaluation": {"test": test, "shifted": a["shifted"], "independent": a["independent"],
                               **{c: a["sealed"][c] for c in CONDITIONS[1:]}},
                "limitations": BASE_LIMITS + ["Applies only to severity scores from 0 to 10.",
                                              "The previous network is archived and can be restored."],
                "model_sha256": hashlib.sha256((folder / "weights.npz").read_bytes()).hexdigest(),
                "quality_gate": {"passed": True, "rule": "promotion rules written beforehand (S4)",
                                 "value": round(test["roc_auc_ovr_macro"], 3)}}
        (folder / "model_card.json").write_text(json.dumps(card, indent=2) + "\n")
    (artifacts / "progression_study.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/synthetic/generated"))
    ap.add_argument("--artifacts", type=Path, default=Path("ml/research_artifacts"))
    ap.add_argument("--out", type=Path, default=Path("ml/research_artifacts/_candidates/latest"))
    a = ap.parse_args(argv)
    torch.set_num_threads(2)
    rep = run(a.data, a.artifacts, a.out)
    for name, r in rep["results"].items():
        print(f"{name:40}", " ".join(f"{c[:8]}={r['sealed'][c]['accuracy']:.3f}" for c in CONDITIONS),
              f"ece={r['sealed']['clean']['expected_calibration_error']:.3f} indep={r['independent']['accuracy']:.3f}")
    print(rep["candidate"], rep["accuracy_gain_across_conditions"], rep["rules"], "promoted", rep["promoted"])


if __name__ == "__main__":
    main()
