"""One risk category for every screen, the chat, the reviewer and the history (23 Dec 2026, owner requirement).

Categories: EMERGENCY, HIGH, MEDIUM, LOW, UNASSESSABLE ("not enough information").

What was wrong before
  * The number (0-1) was read as the whole answer. It only counts MEASURED inputs (sensor signals, metric trends, recorded
    adherence). A person who only described symptoms scored 0, and one unrelated reading was enough to print that 0 as "LOW".
  * What the patient said, the medication checks and earlier assessments never reached the category.
  * The emergency was shown beside the level, so "Emergency flagged" stood next to "LOW".

How the category is made now. The numerical scores, their weights and their bands (0.25 / 0.5 / 0.75) are UNCHANGED.
  1. EMERGENCY  the deterministic emergency detector fired. The number is not touched.
  2. HIGH       a score band of 0.5 or more; or a finding that an existing rule already grades "high" (a serious medicine
                interaction, an allergy conflict, a dose over the reference limit, a symptom the patient calls severe).
  3. MEDIUM     a score band of 0.25-0.5; an existing "medium" medicine finding; or something the rules look for that the
                patient REPORTS but nobody measured: getting worse (already graded "medium" here), slower walking or falls,
                shaking, seizures. Reported is never counted as measured: it adds no points and cannot reach HIGH by itself.
  4. LOW        only when every input that could lift the level is known and none does. "Known" means measured, on record, or
                answered by the patient ("no shaking").
  5. UNASSESSABLE  everything else. Missing information never becomes LOW.
Step 4 needs no new threshold: each score is recomputed with every unknown input counted at its full weight. If the result
could leave the LOW band, LOW is not claimed.

Similarity scores of possible conditions are not an input. The levels are rules of a college prototype, not a validated scale."""
from __future__ import annotations

from typing import Any

EMERGENCY, HIGH, MEDIUM, LOW, UNASSESSABLE = "EMERGENCY", "HIGH", "MEDIUM", "LOW", "UNASSESSABLE"
CATEGORIES = (EMERGENCY, HIGH, MEDIUM, LOW, UNASSESSABLE)
_ORDER = {LOW: 0, MEDIUM: 1, HIGH: 2}
VERSION = "risk-category-2026-12-23.1"

STATEMENTS = {
    EMERGENCY: "The fixed emergency rules matched what was described. This comes before any score.",
    HIGH: "At least one checked warning sign is graded high. A clinician should look at this promptly.",
    MEDIUM: "At least one checked warning sign needs a clinician's review.",
    LOW: "Every warning sign the rules look for was checked and none was found. This does not explain the symptoms.",
    UNASSESSABLE: "There is not enough information to judge the risk. This does not mean the risk is low.",
}

# input -> (score it feeds, its full weight in that score, what to ask for). The weights are the ones used in agents/risk.py.
INPUTS: dict[str, tuple[str, float, str]] = {
    "walking": ("fall_risk", 0.40, "whether walking has become slower or unsteady, or there were falls"),
    "shaking": ("fall_risk", 0.25, "whether there is any shaking"),
    "trend": ("deterioration_risk", 0.50, "whether things are getting worse, better or staying the same"),
    "missed_checkins": ("fall_risk", 0.10, "missed check-ins"),
    "adherence": ("seizure_risk", 0.35, "how regularly the recorded medicines are taken"),
    "seizures": ("seizure_risk", 0.40, "whether there have been fits, blackouts or seizures"),
}


def band(score: float) -> str:
    """The existing score bands, named for the screens. 0.75 and above ("critical" in the score) is HIGH: only the emergency
    detector can say EMERGENCY."""
    return HIGH if score >= 0.5 else MEDIUM if score >= 0.25 else LOW


def from_severity(severity: Any) -> str | None:
    return {"critical": HIGH, "high": HIGH, "medium": MEDIUM}.get(str(severity or "").lower())


def classify_rules(scores: dict[str, float], inputs: dict[str, dict], evidence: list[dict]) -> dict:
    """`inputs`: name -> {"known": bool, "source": "measured"|"record"|"patient"|"not_applicable"|None}.
    `evidence`: [{"level": HIGH|MEDIUM, "text", "source"}] from existing graded findings and reported warning signs."""
    reasons = [e for e in evidence if e.get("level") in (HIGH, MEDIUM)]
    level = max([band(v) for v in scores.values()] + [e["level"] for e in reasons] or [LOW], key=_ORDER.get)
    missing = [{"input": k, "text": INPUTS[k][2]} for k in INPUTS if not (inputs.get(k) or {}).get("known")
               and k != "missed_checkins"]                       # its full weight (0.1) can never leave the LOW band
    if level != LOW:
        return {"rule_category": level, "reasons": reasons, "missing": missing}
    ceiling = dict(scores)
    for name, (score, weight, _) in INPUTS.items():
        if not (inputs.get(name) or {}).get("known"):
            ceiling[score] = min(1.0, ceiling.get(score, 0.0) + weight)
    sure = all(band(round(v, 6)) == LOW for v in ceiling.values())
    return {"rule_category": LOW if sure else UNASSESSABLE, "reasons": [], "missing": missing}


def _from_old_payload(raw: dict) -> dict:
    """Assessments stored before this rule existed. Only what was stored is used; LOW is kept only if every input was there."""
    scores = {k: v for k, v in (raw.get("heuristic_scores") or {}).items() if isinstance(v, (int, float))}
    evidence = []
    if raw.get("reported_worsening"):
        evidence.append({"level": MEDIUM, "source": "patient's words",
                         "text": "The patient describes these as getting worse: " + ", ".join(map(str, raw["reported_worsening"]))})
    for k, v in scores.items():
        if band(v) != LOW:
            evidence.append({"level": band(v), "source": "measured score", "text": f"{k.replace('_', ' ')} score {v}"})
    if str(raw.get("overall_bucket")) == "high" and raw.get("level_raised_by_model"):
        evidence.append({"level": HIGH, "source": "research model", "text": "raised by a research model"})
    all_known = bool(raw.get("inputs_available")) and all(raw["inputs_available"].values())
    out = classify_rules(scores, {k: {"known": all_known} for k in INPUTS}, evidence)
    if not all_known and out["rule_category"] == LOW:
        out["rule_category"] = UNASSESSABLE
    return {**out, "missing": [] if all_known else out["missing"], "contradictions": []}


def classify(is_emergency: bool, risk_payload: dict | None, risk_completed: bool = True) -> dict:
    """The final record: what every screen shows. Never changes a score."""
    raw = risk_payload or {}
    if not raw or not risk_completed:
        rules = {"rule_category": UNASSESSABLE, "reasons": [], "missing": [], "contradictions": []}
        note = "The risk step did not finish." if not risk_completed else None
    else:
        rules, note = (raw.get("classification") or _from_old_payload(raw)), None
    category = EMERGENCY if is_emergency else rules["rule_category"]
    return {
        "category": category,
        "rule_category": rules["rule_category"],
        "is_emergency": bool(is_emergency),
        "scores": dict(raw.get("heuristic_scores") or {}),
        "reasons": list(rules.get("reasons") or []),
        "missing": list(rules.get("missing") or []),
        "contradictions": list(rules.get("contradictions") or []),
        "statement": (note + " " if note and category == UNASSESSABLE else "") + STATEMENTS[category],
        "version": VERSION,
    }


def stored(workflow: dict, risk_payload: dict | None, risk_status: str = "completed") -> dict:
    """For a stored workflow row: the category saved with it, or the same rules applied to what was saved."""
    saved = (workflow.get("result_json") or {}).get("risk")
    if isinstance(saved, dict) and saved.get("category") in CATEGORIES:
        return saved
    return classify(bool(workflow.get("is_emergency")), risk_payload, str(risk_status or "completed") == "completed")
