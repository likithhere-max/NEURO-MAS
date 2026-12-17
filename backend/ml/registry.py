"""
The model registry: every trained run folder under a root, whether the app would serve it, and why not.

    python -m ml.registry runs            # prints the table and writes runs/registry.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import sklearn

from ml.training.labelled import FORMAT_VERSION


def _headline(card: dict) -> dict:
    def pick(c):
        metrics = (c.get("evaluation") or {}).get("metrics") or {}
        return {k: metrics[k].get("point") for k in ("auroc", "brier", "sensitivity", "specificity") if k in metrics}
    if "per_label" in card:
        return {name: pick(c) for name, c in card["per_label"].items()}
    return pick(card)


def entry(folder: Path, root: Path) -> dict:
    out = {"folder": str(folder.relative_to(root)) or ".", "servable": False}
    try:
        card = json.loads((folder / "model_card.json").read_text())
        digest = hashlib.sha256((folder / "model.joblib").read_bytes()).hexdigest()
    except (OSError, ValueError):
        return {**out, "reason": "model or card missing or unreadable"}
    labels = card.get("per_label") or {}
    version = card.get("sklearn_version") or next((c.get("sklearn_version") for c in labels.values()), None)
    out.update(sha256=digest, data_kind=card.get("data_kind"), task=card.get("task"), modality=card.get("modality"),
               created=card.get("created") or next((c.get("created") for c in labels.values()), None),
               sklearn_version=version, dataset=card.get("dataset"), metrics=_headline(card),
               warning=card.get("warning"))
    if digest != card.get("model_sha256"):
        out["reason"] = "model file does not match its card"
    elif card.get("data_kind") != "real":
        out["reason"] = "trained on synthetic data: never served"
    elif str(version or "").split(".")[:2] != sklearn.__version__.split(".")[:2]:
        out["reason"] = f"trained with scikit-learn {version}, this environment has {sklearn.__version__}"
    elif card.get("task") and card.get("format_version") != FORMAT_VERSION:
        out["reason"] = "old model format: train it again"
    else:
        out.update(servable=True, reason=None)
    return out


def scan(root: Path) -> list[dict]:
    root = Path(root)
    return [entry(p.parent, root) for p in sorted(root.rglob("model_card.json"))]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path)
    a = ap.parse_args(argv)
    entries = scan(a.root)
    (a.root / "registry.json").write_text(json.dumps(entries, indent=2, default=str))
    for e in entries:
        print(f"{'SERVABLE' if e['servable'] else 'refused ':8} {e['folder']:30} {e.get('reason') or ''}")
    print(f"{len(entries)} model(s); details in {a.root / 'registry.json'}")


if __name__ == "__main__":
    main()
