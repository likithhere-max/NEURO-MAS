"""
Train every research model from the synthetic cohorts and write one folder per model.

    python -m ml.research.train --data data/synthetic/generated       # writes candidates only
    python -m ml.research.registry promote ml/research_artifacts/_candidates/latest <task> --reason "..."

See docs/EXPERIMENT_PROTOCOL.md: symptom, course and escalation are tested on separately seeded frozen cohorts.

Protocol otherwise: patients are split 60/15/10/15 into train / model selection / calibration+threshold / test.
The algorithm is chosen on the selection patients only; calibration and the abstention threshold use the calibration
patients only; the test patients and the separately generated "shifted" cohort are scored once, at the end.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn import metrics as M
from sklearn.mixture import GaussianMixture
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from app.services import symptom_features, synthetic_research
from app.services.synthetic_research import MIN_MARGIN, MIN_RECOGNISED
from ml.research import calibration, escalation, evaluate, hardware
from ml.research.features import (CONTEXT_CHANNELS, RISK_FEATURES, SERIES_FEATURES, profile_matrix, risk_features,
                                  series_features)
from ml.synthetic.signals import MODALITY_FEATURES
from ml.synthetic.spec import PATTERN_NAMES, PATTERNS, SYMPTOM_NAMES

SEED = 0
LABEL = "SYNTHETIC / RESEARCH / DEMONSTRATION"
BASE_LIMITS = ["Trained and tested only on SYNTHETIC data: scores show how well it recovers the simulator's rules.",
               "Not clinically validated. Never a diagnosis, never a basis for treatment."]


def split(ids) -> np.ndarray:
    """0 train, 1 selection, 2 calibration, 3 test - by patient id, stable across runs."""
    u = np.array([int(hashlib.sha256(f"{SEED}:{i}".encode()).hexdigest()[:8], 16) / 16 ** 8 for i in ids])
    return np.digitize(u, [0.60, 0.75, 0.85])


def candidates(balanced: bool = False) -> dict:
    weight = "balanced" if balanced else None
    fill = lambda: SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)
    return {
        "baseline_majority": make_pipeline(fill(), DummyClassifier(strategy="prior")),
        "logistic_regression": make_pipeline(fill(), StandardScaler(), LogisticRegression(max_iter=3000, class_weight=weight)),
        "random_forest": make_pipeline(fill(), RandomForestClassifier(
            n_estimators=150, min_samples_leaf=5, max_depth=14, class_weight=weight, random_state=SEED, n_jobs=hardware.workers())),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            max_iter=150, learning_rate=0.06, max_leaf_nodes=15, min_samples_leaf=30, l2_regularization=1.0,
            class_weight=weight, random_state=SEED),
    }


def reference_range(X: pd.DataFrame) -> dict:
    """[lowest, highest] of the central 99.8% of each feature in training."""
    return {c: [float(X[c].quantile(0.001)), float(X[c].quantile(0.999))] for c in X.columns if X[c].notna().any()}


def fit_classifier(name: str, X: pd.DataFrame, y: np.ndarray, part: np.ndarray, shifted, *, models: dict | None = None,
                   target_accuracy: float = 0.8, balanced: bool = False, groups=None,
                   methods: tuple = ("sigmoid",), frozen=None) -> tuple[dict, dict]:
    """`methods` with more than one entry are compared inside the calibration patients (ml/research/calibration.py).
    With a `frozen` cohort, that is the test result and the old test patients are only listed for continuity."""
    models = models or candidates(balanced)
    tr, sel, cal, test = (part == k for k in range(4))
    scores, fitted = {}, {}
    for key, model in models.items():
        started = time.perf_counter()
        model.fit(X[tr].to_numpy(), y[tr])
        proba = model.predict_proba(X[sel].to_numpy())
        rep = evaluate.report(y[sel], proba, list(model.classes_))
        scores[key] = {"fit_seconds": round(time.perf_counter() - started, 2),
                       **{k: rep[k] for k in ("accuracy", "macro_f1", "roc_auc_ovr_macro", "brier_multiclass")}}
        fitted[key] = model
    # lowest Brier score on the selection patients: rewards honest probabilities, which abstention relies on
    best = min((k for k in scores if not k.startswith("baseline")), key=lambda k: scores[k]["brier_multiclass"])
    rarest = int(np.unique(y[cal], return_counts=True)[1].min())
    if rarest < 2:
        raise ValueError(f"{name}: too few calibration patients in the rarest class; generate a larger cohort")
    compared = None
    if len(methods) > 1:
        model, compared, method, proba_cal = calibration.compare(fitted[best], X[cal].to_numpy(), y[cal],
                                                                 np.asarray(groups)[cal], methods)
    else:
        method = methods[0]
        model = CalibratedClassifierCV(FrozenEstimator(fitted[best]), method=method,
                                       cv=min(5, rarest)).fit(X[cal].to_numpy(), y[cal])
        proba_cal = model.predict_proba(X[cal].to_numpy())
    classes = list(model.classes_)
    threshold = evaluate.choose_threshold(y[cal], proba_cal, classes, target_accuracy)

    def score(Xs, ys):
        proba = model.predict_proba(Xs.to_numpy())
        return {**evaluate.report(ys, proba, classes), "with_abstention": evaluate.selective(ys, proba, classes, threshold)}

    card = {"algorithm": best, "calibration": f"{method} on separate patients", "calibration_method": method,
            "selected_by": "brier_multiclass",
            "hyperparameters": {k: str(v) for k, v in fitted[best].get_params(deep=False).items() if k != "steps"}
                               if not hasattr(fitted[best], "steps") else str(fitted[best].steps[-1][1]),
            "candidates_on_selection_set": scores,
            "split": {k: int((part == i).sum()) for i, k in enumerate(("train", "selection", "calibration", "test"))},
            "evaluation": {"test": score(*(frozen or (X[test], y[test]))),
                           "shifted": score(*shifted) if shifted else None},
            "abstention_threshold": threshold}
    if compared:
        card["calibration_comparison"] = compared
    if frozen:
        card["test_set"] = "frozen cohort: another seed, scored once"
        card["evaluation"]["previous_test_patients"] = score(X[test], y[test])
    bundle = {"model": model, "classes": [c.item() if hasattr(c, "item") else c for c in classes],
              "features": list(X.columns), "threshold": threshold, "reference_range": reference_range(X[tr]),
              "train_medians": {c: (None if pd.isna(v) else float(v)) for c, v in X[tr].median().items()}}
    return bundle, card


# ---------------------------------------------------------------- one function per task -------------------------
# A model that fails its gate is still recorded, but the app will not run it.
MIN_TEST_ROC_AUC = 0.75
MAX_TEST_CALIBRATION_ERROR = 0.10     # scores shown to a clinician must mean roughly what they say


def quality_gate(card: dict) -> dict:
    test = card["evaluation"]["test"]
    auc = (test.get("alerting") or {}).get("roc_auc", test.get("roc_auc_ovr_macro"))
    if auc is None:        # clustering: exploratory, no predictive claim to gate
        return {"passed": True, "rule": "exploratory: not gated"}
    error = test.get("expected_calibration_error")
    return {"passed": bool(auc >= MIN_TEST_ROC_AUC and error is not None and error <= MAX_TEST_CALIBRATION_ERROR),
            "rule": f"test ROC-AUC >= {MIN_TEST_ROC_AUC} and calibration error <= {MAX_TEST_CALIBRATION_ERROR}",
            "value": round(float(auc), 3), "calibration_error": round(float(error), 3)}


# Policy, not statistics: how often an answered case should be right. See the protocol's amendments.
SYMPTOM_TARGET_ACCURACY = 0.85


def symptom_pattern(data: dict):
    d, s, f = (data[f"symptom_scenarios{k}"] for k in ("", "_shifted", "_frozen"))
    models = candidates()
    models["svm_rbf"] = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                                      StandardScaler(), SVC(probability=True, random_state=SEED))
    # The app usually has free text: symptoms nobody mentioned are unknown, not "no". Each patient therefore appears
    # twice, once as a full record and once that way. Both copies stay in the same split.
    X, y, part = profile_matrix(d), d["label_pattern"].to_numpy(), split(d["patient_id"])
    X2 = pd.concat([X, as_free_text(X)], ignore_index=True)
    bundle, card = fit_classifier("symptom_pattern", X2, np.concatenate([y, y]), np.concatenate([part, part]),
                                  (profile_matrix(s), s["label_pattern"].to_numpy()), models=models,
                                  target_accuracy=SYMPTOM_TARGET_ACCURACY, methods=calibration.METHODS,
                                  groups=np.concatenate([d["patient_id"], d["patient_id"]]),
                                  frozen=(profile_matrix(f), f["label_pattern"].to_numpy()))
    card["split"] = {k: int((part == i).sum()) for i, k in enumerate(("train", "selection", "calibration", "test"))}
    card["training_rows_per_patient"] = 2
    bundle["fits_one_pattern"], card["mixed_picture_check"] = mixed_picture_detector(d, part)
    card["evaluation"]["test_from_free_text"] = end_to_end(bundle, f)
    card["evaluation"]["shifted_from_free_text"] = end_to_end(bundle, s)
    return bundle, card


def jumbled_pictures(n: int, seed: int) -> list[list[str]]:
    """Symptoms taken one each from three to five different simulated patterns: descriptions that fit no single one."""
    r = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        picked = r.choice(PATTERN_NAMES, size=int(r.integers(3, 6)), replace=False)
        said = set()
        for pattern in picked:
            chances = PATTERNS[pattern][4]
            weight = np.array(list(chances.values()), float)
            said.add(str(r.choice(list(chances), p=weight / weight.sum())))
        out.append(sorted(said))
    return out


KEPT_WHEN_ONE_PATTERN = 0.95      # set before it was first scored: it may refuse 5% of single-pattern descriptions


def mixed_picture_detector(d: pd.DataFrame, part: np.ndarray) -> tuple[dict, dict]:
    """A second look at which symptoms were named: do they plausibly come from one pattern? Fitted on the training
    patients against jumbled pictures, with its cut set on the calibration patients."""
    def flags(said):
        return np.array([[s in names for s in SYMPTOM_NAMES] for names in said], float)

    full = d[SYMPTOM_NAMES].fillna(0).to_numpy(float)
    told = as_free_text(profile_matrix(d))[SYMPTOM_NAMES].fillna(0).to_numpy(float)
    one = np.vstack([full[part == 0], told[part == 0]])
    one = one[one.sum(1) >= MIN_RECOGNISED]
    X = np.vstack([one, flags(jumbled_pictures(len(one), SEED + 1))])
    y = np.r_[np.ones(len(one)), np.zeros(len(one))]
    model = HistGradientBoostingClassifier(max_depth=4, random_state=SEED).fit(X, y)
    held = told[part == 2]
    held = held[held.sum(1) >= MIN_RECOGNISED]
    floor = float(np.quantile(model.predict_proba(held)[:, 1], 1 - KEPT_WHEN_ONE_PATTERN))
    fresh = model.predict_proba(flags(jumbled_pictures(2000, SEED + 2)))[:, 1]
    return ({"model": model, "floor": floor, "symptoms": list(SYMPTOM_NAMES)},
            {"floor": floor, "one_pattern_descriptions_kept": KEPT_WHEN_ONE_PATTERN,
             "jumbled_descriptions_refused_by_this_check": float((fresh < floor).mean())})


def as_free_text(X: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    out = X.copy()
    rng = np.random.default_rng(seed)
    silent = (out[SYMPTOM_NAMES] == 0) & (rng.random((len(out), len(SYMPTOM_NAMES))) > 0.08)
    out[SYMPTOM_NAMES] = out[SYMPTOM_NAMES].mask(silent)
    return out


def end_to_end(bundle: dict, frame: pd.DataFrame) -> dict:
    """The path the app really takes: description -> phrase extraction -> model, abstaining as the app does."""
    rows, found, said, fits = [], 0, 0, []
    for _, r in frame.iterrows():
        got = symptom_features.extract([{"free_text": r["text"], "severity": None if pd.isna(r["severity"])
                                         else str(int(r["severity"]))}])
        values = {**got["values"], "age": r["age"]}
        rows.append((values, len(got["recognised_symptoms"])))
        fits.append(synthetic_research.fits_one_pattern(bundle, got["recognised_symptoms"]))
        truly = [s for s in SYMPTOM_NAMES if r[s] == 1]
        said += len(truly)
        found += len(set(truly) & set(got["recognised_symptoms"]))
    X = pd.DataFrame([v for v, _ in rows]).reindex(columns=bundle["features"]).astype(float)
    proba = bundle["model"].predict_proba(X.to_numpy())
    ahead = np.sort(proba, axis=1)
    answered = (np.array([n >= MIN_RECOGNISED for _, n in rows]) & (ahead[:, -1] >= bundle["threshold"])
                & (ahead[:, -1] - ahead[:, -2] >= MIN_MARGIN) & np.array(fits)
                & ~np.isin(np.asarray(bundle["classes"])[proba.argmax(1)], synthetic_research.NEVER_OFFERED))
    right = np.asarray(bundle["classes"])[proba.argmax(1)] == frame["label_pattern"].to_numpy()
    return {**evaluate.report(frame["label_pattern"].to_numpy(), proba, bundle["classes"]),
            "extraction_recall": float(found / max(said, 1)),
            "with_abstention": {"answered_share": float(answered.mean()), "accuracy_if_forced": float(right.mean()),
                                "accuracy_when_answered": float(right[answered].mean()) if answered.any() else None,
                                "threshold": bundle["threshold"]}}


def _windows(frame: pd.DataFrame, label, lengths, context: bool = False) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """One row per (patient, window end): features use ONLY weeks <= end."""
    rows, ys, ids = [], [], []
    for pid, g in frame.groupby("patient_id", sort=False):
        for end in lengths:
            past = g[g["week"] <= end]
            f = (risk_features(past["week"], past["severity"], {c: (past["week"], past[c]) for c in CONTEXT_CHANNELS})
                 if context else series_features(past["week"], past["severity"]))
            y = None if f is None else label(g, past, end)
            if y is not None:
                rows.append(f); ys.append(y); ids.append(pid)
    return pd.DataFrame(rows, columns=RISK_FEATURES if context else SERIES_FEATURES), np.asarray(ys), np.asarray(ids)


def progression(data: dict):
    def label(g, past, end):
        return g["course"].iloc[0]
    X, y, ids = _windows(data["longitudinal"], label, [23])
    Xs, ys, _ = _windows(data["longitudinal_shifted"], label, [23])
    Xf, yf, _ = _windows(data["longitudinal_frozen"], label, [23])
    return fit_classifier("progression", X, y, split(ids), (Xs, ys), target_accuracy=0.85, frozen=(Xf, yf),
                          methods=calibration.METHODS, groups=ids)


def risk_escalation(data: dict):
    return escalation.train(data, split)


def anomaly(data: dict):
    """Is the newest reading unusual for this patient? Compares a supervised model with two unsupervised baselines."""
    def label(g, past, end):
        row = past.iloc[-1]
        if row["week"] != end:
            return None
        start = int(g["escalation_week"].iloc[0])
        if 0 <= start < end < start + 4:
            return None            # inside an already-detected episode: neither a new change nor normal
        return int(row["change_event"])
    weeks = range(7, 24)
    X, y, ids = _windows(data["longitudinal"], label, weeks)
    Xs, ys, _ = _windows(data["longitudinal_shifted"], label, weeks)
    bundle, card = fit_classifier("anomaly", X, y, split(ids), (Xs, ys), target_accuracy=0.97)
    part = split(ids)
    tr, cal, test = part == 0, part == 2, part == 3
    forest = make_pipeline(StandardScaler(), IsolationForest(n_estimators=200, random_state=SEED)).fit(
        X[tr].to_numpy()[y[tr] == 0])
    scorers = {"supervised_model": lambda Z: bundle["model"].predict_proba(Z.to_numpy())[:, 1],
               "baseline_robust_z_of_last_step": lambda Z: Z["z_step"].to_numpy(),
               "isolation_forest": lambda Z: -forest.score_samples(Z.to_numpy())}
    comparison = {}
    for name, fn in scorers.items():
        s_cal = fn(X[cal])
        grid = np.quantile(s_cal, np.linspace(0.5, 0.995, 100))
        thr = float(grid[np.argmax([M.f1_score(y[cal], s_cal >= t, zero_division=0) for t in grid])])
        comparison[name] = {}
        for key, (Xx, yy) in {"test": (X[test], y[test]), "shifted": (Xs, ys)}.items():
            s = fn(Xx)
            comparison[name][key] = {
                "precision": float(M.precision_score(yy, s >= thr, zero_division=0)),
                "recall": float(M.recall_score(yy, s >= thr, zero_division=0)),
                "f1": float(M.f1_score(yy, s >= thr, zero_division=0)),
                "pr_auc": float(M.average_precision_score(yy, s)), "roc_auc": float(M.roc_auc_score(yy, s)),
                "false_alerts_per_100_normal_weeks": float(100 * np.mean(s[yy == 0] >= thr))}
        if name == "supervised_model":
            bundle["alert_threshold"] = thr
    card["detector_comparison"] = comparison
    return bundle, card


def medication_response(data: dict):
    cols = ["age", "baseline_severity", "baseline_variability", "early_severity", "early_change",
            "adherence_first_8_weeks"]
    d, s = data["medication_response"], data["medication_response_shifted"]
    bundle, card = fit_classifier("medication_response", d[cols], d["label_response"].to_numpy(),
                                  split(d["patient_id"]), (s[cols], s["label_response"].to_numpy()))
    card["extra_limitations"] = ["The medicine is imaginary. This says nothing about any real medicine or patient, "
                                 "and no agent uses it."]
    return bundle, card


def signal_model(modality: str):
    def run(data: dict):
        d, s = data[f"signals_{modality}"], data[f"signals_{modality}_shifted"]
        cols = MODALITY_FEATURES[modality]
        bundle, card = fit_classifier(modality, d[cols], d["label_altered"].to_numpy(), split(d["patient_id"]),
                                      (s[cols], s["label_altered"].to_numpy()), target_accuracy=0.85)
        card["extra_limitations"] = ["Waveforms are computer-generated, not recordings of people. 'altered' is a "
                                     "simulator switch, not a disease."]
        return bundle, card
    return run


def clustering(data: dict):
    """Groups of similar synthetic profiles. Exploratory: the number of groups is chosen by silhouette and stability."""
    d = data["symptom_scenarios"]
    cols = SYMPTOM_NAMES + ["age", "duration_weeks", "severity"]
    part = split(d["patient_id"])
    prep = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(),
                         PCA(n_components=8, random_state=SEED))
    Z = prep.fit_transform(d.loc[part == 0, cols].to_numpy(float))
    Zt = prep.transform(d.loc[part == 3, cols].to_numpy(float))
    truth = d.loc[part == 3, "label_pattern"].to_numpy()
    rng = np.random.default_rng(SEED)
    table = {}
    for k in range(3, 13):
        km = KMeans(k, n_init=10, random_state=SEED).fit(Z)
        stab = [M.adjusted_rand_score(km.labels_, KMeans(k, n_init=3, random_state=SEED).fit(
            Z[rng.integers(0, len(Z), len(Z))]).predict(Z)) for _ in range(8)]
        table[k] = {"silhouette": float(M.silhouette_score(Z, km.labels_, sample_size=3000, random_state=SEED)),
                    "bootstrap_stability_ari": float(np.mean(stab))}
    k = max(table, key=lambda i: table[i]["silhouette"] + table[i]["bootstrap_stability_ari"])
    km = KMeans(k, n_init=20, random_state=SEED).fit(Z)
    gmm = GaussianMixture(k, random_state=SEED, n_init=3).fit(Z)
    groups = []
    train = d.loc[part == 0]
    overall = train[cols].mean()
    for g in range(k):
        members = train[km.labels_ == g]
        lift = (members[cols].mean() - overall) / (train[cols].std() + 1e-9)
        groups.append({"group": g + 1, "size": int(len(members)),
                       "stands_out": [{"feature": f, "direction": "higher" if lift[f] > 0 else "lower"}
                                      for f in lift.abs().sort_values(ascending=False).index[:3]]})
    labels_t = km.predict(Zt)
    card = {"algorithm": "kmeans", "hyperparameters": {"k": k, "pca_components": 8}, "k_search": table,
            "split": {"train": int((part == 0).sum()), "test": int((part == 3).sum())},
            "evaluation": {"test": {
                "silhouette": float(M.silhouette_score(Zt, labels_t, sample_size=min(3000, len(Zt)), random_state=SEED)),
                "agreement_with_simulator_pattern_ari": float(M.adjusted_rand_score(truth, labels_t)),
                "gaussian_mixture_ari_for_comparison": float(M.adjusted_rand_score(truth, gmm.predict(Zt)))},
                "shifted": None},
            "groups": groups,
            "extra_limitations": ["Groups overlap heavily (low silhouette): a way to browse data, not subtypes."]}
    return {"prep": prep, "model": km, "features": cols, "classes": list(range(1, k + 1))}, card


TASKS = {
    "symptom_pattern": ("A. Symptom-pattern research model", symptom_pattern,
                        ["symptom_scenarios", "symptom_scenarios_frozen"]),
    "progression": ("B. Symptom-course research model", progression, ["longitudinal", "longitudinal_frozen"]),
    "anomaly": ("C. Change-from-baseline detector", anomaly, ["longitudinal"]),
    "risk_escalation": ("D. Escalation risk-pattern model", risk_escalation,
                        ["longitudinal", "longitudinal_sealed"]),
    "clustering": ("E. Profile clustering", clustering, ["symptom_scenarios"]),
    "medication_response": ("F. Medication-response experiment", medication_response, ["medication_response"]),
    **{f"signal_{m}": (f"G. Synthetic {m} signal model", signal_model(m), [f"signals_{m}"])
       for m in MODALITY_FEATURES},
}


VERSIONS = {"risk_escalation": "1.2.0", "symptom_pattern": "1.3.0"}


def save(folder: Path, bundle: dict, card: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    bundle = {**bundle, "data_kind": "synthetic", "task": card["task"], "sklearn_version": sklearn.__version__}
    joblib.dump(bundle, folder / "model.joblib", compress=3)
    card["model_sha256"] = hashlib.sha256((folder / "model.joblib").read_bytes()).hexdigest()
    (folder / "model_card.json").write_text(json.dumps(card, indent=2) + "\n")


def run(data_dir: Path, out: Path, only: list[str] | None = None) -> list[dict]:
    manifest = json.loads((data_dir / "MANIFEST.json").read_text())
    listed = {e["name"]: e for e in manifest["datasets"]}
    data = {}
    for name, e in listed.items():
        raw = (data_dir / e["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != e["sha256"] or e["data_kind"] != "synthetic":
            raise ValueError(f"{name}: file does not match its manifest entry")
        data[name] = pd.read_csv(data_dir / e["file"])
    out.mkdir(parents=True, exist_ok=True)
    found = hardware.detect()
    # these are scikit-learn models: they run on the CPU whatever else the machine has
    machine = {"device": "cpu", "cpu": found["cpu"], "logical_cores": found["logical_cores"],
               "ram_total_gb": found["ram_total_gb"], "system": found["system"], "python": found["python"], "gpu": None}
    cards = []
    for task, (title, fn, used) in TASKS.items():
        if only and task not in only:
            continue
        folder = out / task
        folder.mkdir(exist_ok=True)
        (folder / "TRAINING").write_text("in progress\n")
        started = time.perf_counter()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=FutureWarning)
            bundle, card = fn(data)
        card = {"task": task, "title": title, "label": LABEL, "data_kind": "synthetic",
                "version": VERSIONS.get(task, "1.1.0"),
                "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "training_seconds": round(time.perf_counter() - started, 1), "hardware": machine,
                "sklearn_version": sklearn.__version__, "features": bundle["features"],
                "datasets": [{"name": u, "seed": listed[u]["seed"], "sha256": listed[u]["sha256"],
                              "patients": listed[u]["synthetic_patients"]} for u in used],
                "limitations": BASE_LIMITS + card.pop("extra_limitations", []), **card}
        card["quality_gate"] = quality_gate(card)
        save(folder, bundle, card)
        (folder / "TRAINING").unlink()
        cards.append(card)
        t = card["evaluation"]["test"]
        print(f"{task:22} {card['algorithm']:24} " +
              " ".join(f"{k}={t[k]:.3f}" for k in ("accuracy", "macro_f1", "roc_auc_ovr_macro", "silhouette",
                                                   "agreement_with_simulator_pattern_ari") if k in t) +
              f"  ({card['training_seconds']}s)", flush=True)
    return cards


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/synthetic/generated"))
    ap.add_argument("--out", type=Path, default=Path("ml/research_artifacts/_candidates/latest"),
                    help="candidates; served models change only through ml.research.registry")
    ap.add_argument("--only", nargs="*", choices=list(TASKS))
    a = ap.parse_args()
    run(a.data, a.out, a.only)
