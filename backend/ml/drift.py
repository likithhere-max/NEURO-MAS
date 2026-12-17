"""
Has the data a model sees moved away from the data it learned from?

    python -m ml.drift runs/risk recent_inputs.csv

recent_inputs.csv has one column per model input. For each input this reports the population stability index (PSI)
against the training deciles, the share outside the training range and the share missing. PSI above 0.25 is a common
rule of thumb for "look at this", not a validated limit. It says nothing about accuracy: that needs new labels.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.services import diagnosis_model

MIN_ROWS, PSI_FLAG, OUTSIDE_FLAG = 50, 0.25, 0.05


def reference(column: pd.Series) -> dict:
    """Decile edges and the share of training values in each bin. No individual values are kept."""
    values = column.dropna().to_numpy(float)
    edges = np.unique(np.quantile(values, np.linspace(0.1, 0.9, 9)))
    share = np.bincount(np.searchsorted(edges, values, side="right"), minlength=len(edges) + 1) / len(values)
    return {"edges": [float(e) for e in edges], "share": [float(s) for s in share]}


def check(bundle: dict, recent: pd.DataFrame) -> dict:
    refs = bundle.get("reference")
    if not refs:
        return {"status": "unavailable", "reason": "model has no training reference: train it again"}
    if len(recent) < MIN_ROWS:
        return {"status": "abstained", "reason": f"need at least {MIN_ROWS} rows, got {len(recent)}"}
    features = {}
    for name, ref in refs.items():
        column = pd.to_numeric(recent.get(name, pd.Series([np.nan] * len(recent))), errors="coerce")
        values = column.dropna().to_numpy(float)
        entry = {"missing_share": round(float(column.isna().mean()), 3)}
        if len(values):
            seen = np.bincount(np.searchsorted(ref["edges"], values, side="right"),
                               minlength=len(ref["edges"]) + 1) / len(values)
            p, q = np.clip(np.asarray(ref["share"]), 1e-4, None), np.clip(seen, 1e-4, None)
            lo, hi = bundle["ranges"][name]
            entry["psi"] = round(float(np.sum((q - p) * np.log(q / p))), 4)
            entry["outside_training_range"] = round(float(np.mean((values < lo) | (values > hi))), 3)
        entry["flag"] = (entry.get("psi", np.inf) > PSI_FLAG
                         or entry.get("outside_training_range", 0) > OUTSIDE_FLAG)
        features[name] = entry
    return {"status": "checked", "rows": int(len(recent)), "flagged": [k for k, v in features.items() if v["flag"]],
            "features": features}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model_folder")
    ap.add_argument("recent_csv", type=Path)
    a = ap.parse_args(argv)
    bundle, reason = diagnosis_model.load(a.model_folder)
    result = {"status": "unavailable", "reason": reason} if bundle is None else check(bundle, pd.read_csv(a.recent_csv))
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "checked" and not result["flagged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
