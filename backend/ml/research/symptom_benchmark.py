"""
Scores a symptom reader on labelled sentences (one JSON object per line: id, category, text, labels{symptom: status}).

    python -m ml.research.symptom_benchmark data/benchmarks/symptom_dev.jsonl [--show-errors]

A symptom counts as detected when the reader says `present` for a symptom labelled `present`. Intervals are 95%
bootstrap intervals over sentences (not over symptoms), so sentences with several symptoms stay together.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from app.services import symptom_language


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def current(text: str) -> dict[str, str]:
    return {m.symptom: m.status for m in symptom_language.analyse(text)}


def _ratio(num: np.ndarray, den: np.ndarray, draws: np.ndarray) -> dict:
    value = float(num.sum() / den.sum()) if den.sum() else None
    d = den[draws].sum(axis=1)
    boot = num[draws].sum(axis=1)[d > 0] / d[d > 0]
    interval = [float(np.quantile(boot, q)) for q in (0.025, 0.975)] if len(boot) else None
    return {"value": value, "interval_95": interval, "of": int(den.sum())}


def score(cases: list[dict], reader=current, *, seed: int = 0, boot: int = 2000) -> dict:
    n = len(cases)
    tp, fp, fn, status_ok, status_n, any_fp, silent = (np.zeros(n) for _ in range(7))
    by_symptom: dict[str, list[int]] = {}
    for i, case in enumerate(cases):
        got = reader(case["text"])
        gold = case["labels"]
        want = {s for s, v in gold.items() if v == "present"}
        said = {s for s, v in got.items() if v == "present"}
        tp[i], fp[i], fn[i] = len(want & said), len(said - want), len(want - said)
        any_fp[i] = bool(said - want)
        silent[i] = not said
        for s, status in gold.items():
            if status != "present":
                status_n[i] += 1
                status_ok[i] += got.get(s) == status or (status != "denied" and got.get(s) != "present")
        for s in want | said:
            row = by_symptom.setdefault(s, [0, 0, 0])
            row[0] += s in want and s in said
            row[1] += s in said and s not in want
            row[2] += s in want and s not in said
    draws = np.random.default_rng(seed).integers(0, n, (boot, n))
    empty = np.array([not any(v == "present" for v in c["labels"].values()) for c in cases])
    out = {"sentences": n,
           "recall": _ratio(tp, tp + fn, draws), "precision": _ratio(tp, tp + fp, draws),
           "f1": None,
           "non_present_not_taken_as_present": _ratio(status_ok, status_n, draws),
           "false_alarm_on_sentences_with_no_current_symptom": _ratio(any_fp * empty, empty.astype(float), draws),
           "no_symptom_read_share": float(silent.mean()),
           "no_symptom_read_when_one_was_there": _ratio(silent * ~empty, (~empty).astype(float), draws),
           "by_symptom": {s: {"recall": r[0] / (r[0] + r[2]) if r[0] + r[2] else None,
                              "precision": r[0] / (r[0] + r[1]) if r[0] + r[1] else None,
                              "support": r[0] + r[2]} for s, r in sorted(by_symptom.items())}}
    p, r = out["precision"]["value"], out["recall"]["value"]
    out["f1"] = 2 * p * r / (p + r) if p and r else 0.0
    categories = sorted({c.get("category") for c in cases if c.get("category")})
    if categories:
        out["by_category"] = {}
        for cat in categories:
            m = np.array([c.get("category") == cat for c in cases])
            out["by_category"][cat] = {
                "sentences": int(m.sum()),
                "recall": float(tp[m].sum() / (tp[m] + fn[m]).sum()) if (tp[m] + fn[m]).sum() else None,
                "precision": float(tp[m].sum() / (tp[m] + fp[m]).sum()) if (tp[m] + fp[m]).sum() else None,
                "sentences_with_a_false_symptom": float(any_fp[m].mean())}
    return out


def summary(result: dict) -> str:
    def one(k):
        v = result[k]
        if v["value"] is None:
            return "n/a"
        return f"{v['value']:.3f} [{v['interval_95'][0]:.3f}, {v['interval_95'][1]:.3f}] of {v['of']}"
    return "\n".join(f"{k:55s} {one(k)}" for k in (
        "recall", "precision", "non_present_not_taken_as_present",
        "false_alarm_on_sentences_with_no_current_symptom", "no_symptom_read_when_one_was_there"))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path)
    ap.add_argument("--show-errors", action="store_true", help="development sets only; never on the sealed test set")
    a = ap.parse_args(argv)
    cases = load(a.path)
    print(summary(score(cases)))
    if a.show_errors:
        if "sealed" in str(a.path):
            raise SystemExit("errors of the sealed set are not shown")
        for c in cases:
            got = current(c["text"])
            want = {s for s, v in c["labels"].items() if v == "present"}
            said = {s for s, v in got.items() if v == "present"}
            if want != said:
                print(f"{c['id']} {c['text']!r} missed={sorted(want - said)} extra={sorted(said - want)} got={got}")


if __name__ == "__main__":
    main()
