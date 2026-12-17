"""
Served models are replaced only on purpose. Training writes to a candidate folder; `promote` checks a candidate and
moves it into the served folder, keeping the model it replaces; `rollback` puts that one back.

    python -m ml.research.registry verify
    python -m ml.research.registry promote ml/research_artifacts/_candidates/latest risk_escalation --reason "..."
    python -m ml.research.registry rollback risk_escalation
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import sklearn

ARTIFACTS = Path(__file__).resolve().parents[1] / "research_artifacts"
ARCHIVE, LEDGER = "_archive", "registry.json"


class Refused(ValueError):
    """The candidate is not fit to be served; nothing was changed."""


def _model_file(folder: Path) -> Path:
    for name in ("model.joblib", "weights.npz"):
        if (folder / name).is_file():
            return folder / name
    raise Refused(f"{folder.name}: no model file")


def check(folder: Path) -> dict:
    """The card of a model that may be served, or Refused. Nothing is unpickled."""
    try:
        card = json.loads((folder / "model_card.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused(f"{folder.name}: model card missing or unreadable") from None
    path = _model_file(folder)
    if (folder / "TRAINING").exists():
        raise Refused(f"{folder.name}: training did not finish")
    if hashlib.sha256(path.read_bytes()).hexdigest() != card.get("model_sha256"):
        raise Refused(f"{folder.name}: model file does not match its card")
    if card.get("data_kind") != "synthetic":
        raise Refused(f"{folder.name}: only synthetic research models belong here")
    if not card.get("quality_gate", {}).get("passed"):
        raise Refused(f"{folder.name}: failed its quality gate")
    if path.suffix == ".joblib" and str(card.get("sklearn_version", "")).split(".")[:2] != sklearn.__version__.split(".")[:2]:
        raise Refused(f"{folder.name}: trained with scikit-learn {card.get('sklearn_version')}, "
                      f"this is {sklearn.__version__}")
    return card


def _record(root: Path, entry: dict) -> None:
    path = root / LEDGER
    history = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    history.append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry})
    path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")


def _archive(root: Path, task: str) -> str | None:
    served = root / task
    if not served.is_dir():
        return None
    try:
        digest = hashlib.sha256(_model_file(served).read_bytes()).hexdigest()[:12]
    except Refused:
        digest = "nomodel"
    kept = root / ARCHIVE / task / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}-{digest}"
    shutil.copytree(served, kept)
    return str(kept.relative_to(root))


def _install(source: Path, served: Path) -> None:
    served.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.is_file():
            shutil.copy2(item, served / item.name)


def promote(candidates: Path, task: str, *, reason: str, root: Path = ARTIFACTS) -> dict:
    if not reason.strip():
        raise Refused("say why the model is being replaced")
    card = check(candidates / task)
    kept = _archive(root, task)
    _install(candidates / task, root / task)
    entry = {"action": "promote", "task": task, "version": card.get("version"), "sha256": card["model_sha256"],
             "replaced": kept, "reason": reason}
    _record(root, entry)
    return entry


def rollback(task: str, *, root: Path = ARTIFACTS) -> dict:
    kept = sorted((root / ARCHIVE / task).glob("*"))
    if not kept:
        raise Refused(f"{task}: nothing to roll back to")
    previous = kept[-1]
    card = check(previous)
    replaced = _archive(root, task)
    _install(previous, root / task)
    shutil.move(str(previous), str(root / ARCHIVE / f"{task}-restored-{previous.name}"))
    entry = {"action": "rollback", "task": task, "version": card.get("version"), "sha256": card["model_sha256"],
             "replaced": replaced}
    _record(root, entry)
    return entry


def verify(root: Path = ARTIFACTS) -> dict[str, str]:
    """{task: "ok" or why it must not be served}, for every served folder."""
    out = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
        try:
            check(folder)
            out[folder.name] = "ok"
        except Refused as exc:
            out[folder.name] = str(exc)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    p = sub.add_parser("promote")
    p.add_argument("candidates", type=Path)
    p.add_argument("task")
    p.add_argument("--reason", required=True)
    sub.add_parser("rollback").add_argument("task")
    a = ap.parse_args(argv)
    try:
        if a.command == "verify":
            result = verify()
            print(json.dumps(result, indent=2))
            return 0 if set(result.values()) == {"ok"} else 1
        entry = promote(a.candidates, a.task, reason=a.reason) if a.command == "promote" else rollback(a.task)
        print(json.dumps(entry, indent=2))
        return 0
    except Refused as exc:
        print(f"refused: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
