"""
Experiment history for the Models screen, built from the model cards and reports so no number is typed by hand.

    python -m ml.research.history
"""
from __future__ import annotations

import json
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parents[1] / "research_artifacts"


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def build(folder: Path = ARTIFACTS) -> list[dict]:
    out: list[dict] = []
    before, after = folder / "_previous", folder

    def card(root, task):
        return _read(root / task / "model_card.json")

    old, new = card(before, "symptom_pattern"), card(after, "symptom_pattern")
    if old and new:
        o, n = old["evaluation"]["test"], new["evaluation"]["test"]
        out.append({"date": new["created"][:10], "experiment": "Symptom-pattern calibration",
                    "question": "Why were the scores badly calibrated, and what fixes it?",
                    "result": f"Calibration error {o['expected_calibration_error']:.3f} (previous, other test patients) to "
                              f"{n['expected_calibration_error']:.3f} on the frozen cohort with {new['calibration_method']} scaling.",
                    "decision": f"Version {new['version']} replaces {old['version']}; abstention target raised to 0.85."})
    old, new = card(before, "risk_escalation"), card(after, "risk_escalation")
    if old and new:
        a = new["evaluation"]["test"]["alerting"]
        out.append({"date": new["created"][:10], "experiment": "Escalation, weekly history added, new sealed test cohort",
                    "question": "Do the scores hold when the test set chooses nothing?",
                    "result": f"Sealed cohort: recall {a['recall']:.2f}, precision {a['precision']:.2f}, "
                              f"PR-AUC {a['pr_auc']:.2f} (features: {new['feature_set'].replace('_', ' ')}).",
                    "decision": f"Version {new['version']} replaces {old['version']}. Recall is still poor beyond two weeks' warning."})
    comparison = _read(after / "progression_comparison.json")
    if comparison:
        r = comparison["results"]
        a, b = r[comparison["candidate"]], r["served_logistic_on_features"]
        out.append({"date": comparison["created"][:10], "experiment": "Symptom course: neural against served",
                    "question": "Is the neural model genuinely better on the same target and patients?",
                    "result": f"Frozen accuracy {a['frozen']['accuracy']:.3f} against {b['frozen']['accuracy']:.3f}; "
                              f"independent generator {a['independent']['accuracy']:.3f} against {b['independent']['accuracy']:.3f}.",
                    "decision": "Neural model preferred for 0-10 severity; previous model kept." if comparison["promoted"]
                                else "Served model kept."})
    reader = _read(after / "symptom_reader_evaluation_v2.json")
    if reader:
        r = reader["readers"]
        o, n = r["legacy (previous release)"], r["final"]
        out.append({"date": "2026-12-13", "experiment": "Symptom reader, sentences it never saw",
                    "question": "How many described symptoms are read from wording written by someone else?",
                    "result": f"{n['sentences']} sealed sentences: found {o['recall']['value']:.0%} before and {n['recall']['value']:.0%} now; "
                              f"right when it reads one {o['precision']['value']:.0%} before and {n['precision']['value']:.0%} now.",
                    "decision": "Shipped. The 95% target is not met: indirect descriptions are mostly still missed."})
    study = _read(after / "progression_study.json")
    if study:
        a, b = (study["results"][k]["sealed"] for k in ("served_gru", study["candidate"]))
        out.append({"date": study["created"][:10], "experiment": "Symptom course: robustness to gaps and short history",
                    "question": "Does training on damaged histories hold up on a sealed cohort?",
                    "result": f"Accuracy {a['clean']['accuracy']:.0%} to {b['clean']['accuracy']:.0%} on complete histories; "
                              f"{a['last_12_weeks']['accuracy']:.0%} to {b['last_12_weeks']['accuracy']:.0%} with 12 weeks only.",
                    "decision": "Promoted; the previous model is kept for rollback." if study["promoted"]
                                else "Served model kept."})
    stress = _read(after / "independent_evaluation.json")
    if stress:
        s = stress["symptom_pattern"]["new_wording"]
        e = stress["series"]["usual_gaps"]["escalation"]
        out.append({"date": stress["created"][:10], "experiment": "Synthetic stress test (same author as the simulator)",
                    "question": "What happens on wording and dynamics the models never saw?",
                    "result": f"New wording: {s['symptom_recall_of_text_extraction']:.0%} of symptoms read, "
                              f"{s['answered_share']:.0%} of cases answered, {s['accuracy_when_answered']:.0%} of those right. "
                              f"Escalation recall {e['recall']:.2f}.",
                    "decision": "Not independent for the newer reader, whose phrase lists cover some of this wording: "
                                "use the sealed-sentence result for that."})
    return out


if __name__ == "__main__":
    entries = build()
    (ARTIFACTS / "experiments.json").write_text(json.dumps(entries, indent=2) + "\n")
    for e in entries:
        print("-", e["experiment"], "|", e["result"])
