"""
Exploratory patient grouping (K-Means). Groups are descriptions of the patients a clinician can already see; they
are NOT diagnoses, disease subtypes or validated phenotypes. Abstains when the cohort is too small or the grouping
is not clearly separated.
"""
from __future__ import annotations

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score

MIN_PATIENTS = 10
MIN_SILHOUETTE = 0.25
MIN_COVERAGE = 0.7     # a feature is used only if most patients have it


def cluster(patients: dict[str, dict[str, float | None]], seed: int = 0) -> dict:
    ids = sorted(patients)
    n = len(ids)
    if n < MIN_PATIENTS:
        return {"status": "abstained", "reason": f"need >= {MIN_PATIENTS} patients (have {n})"}
    names = sorted({k for p in patients.values() for k in p})
    X = np.array([[patients[i].get(f) if patients[i].get(f) is not None else np.nan for f in names] for i in ids], float)
    usable = [j for j in range(len(names))
              if np.mean(~np.isnan(X[:, j])) >= MIN_COVERAGE and np.nanstd(X[:, j]) > 0]
    if len(usable) < 2:
        return {"status": "abstained", "reason": "need >= 2 features that most patients have and that differ between them"}
    feats = [names[j] for j in usable]
    raw = X[:, usable]
    filled = np.where(np.isnan(raw), np.nanmedian(raw, axis=0), raw)
    Z = (filled - filled.mean(axis=0)) / filled.std(axis=0)

    best = None
    for k in range(2, min(5, n // 4 + 1, len(np.unique(Z, axis=0)) - 1) + 1):
        labels = KMeans(k, n_init=20, random_state=seed).fit_predict(Z)
        score = float(silhouette_score(Z, labels))
        if best is None or score > best[0]:
            best = (score, k, labels)
    if best is None or best[0] < MIN_SILHOUETTE:
        return {"status": "abstained", "reason": "patients do not form clearly separated groups",
                "best_silhouette": None if best is None else round(best[0], 3)}
    score, k, labels = best

    rng = np.random.default_rng(seed)           # stability: re-cluster bootstrap samples and compare
    agreement = []
    for _ in range(30):
        idx = rng.integers(0, n, n)
        if len(np.unique(Z[idx], axis=0)) < k:
            continue
        model = KMeans(k, n_init=5, random_state=seed).fit(Z[idx])
        agreement.append(adjusted_rand_score(labels, model.predict(Z)))

    groups = []
    for g in range(k):
        members = labels == g
        centre = Z[members].mean(axis=0)
        top = np.argsort(-np.abs(centre))[:3]
        groups.append({
            "group": g + 1, "size": int(members.sum()), "patient_ids": [i for i, m in zip(ids, members) if m],
            "description": [{"feature": feats[j], "direction": "higher" if centre[j] > 0 else "lower",
                             "group_median": round(float(np.median(filled[members, j])), 3),
                             "cohort_median": round(float(np.median(filled[:, j])), 3)} for j in top],
        })
    return {"status": "assessed", "k": k, "silhouette": round(score, 3),
            "stability_ari": round(float(np.mean(agreement)), 3) if agreement else None,
            "features": feats, "groups": groups,
            "note": "Exploratory grouping of your own patients; not a diagnosis or a disease subtype."}
