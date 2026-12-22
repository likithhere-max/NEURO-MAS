"""Frozen evaluation on the SECOND independent holdout (data/synthetic/holdout_2026_12_22_v2/).

Pre-registration: this file and the two case files were committed BEFORE the first evaluation run. The cases were written
by a separate AI agent (same model family, no human or clinician review) that saw only a written specification. Rules must not be
changed in response to these results and then re-reported as holdout results.

    python scripts/holdout_eval_v2.py verifier  [--json out.json]
    python scripts/holdout_eval_v2.py retrieval [--proposals] [--json out.json]

Verifier metrics (deterministic layer only; the AI layer needs model access)
  false positive   expected PASS, got anything else             (reported for all 50 correct cases and by subtype)
  false negative   expected a warning or a block, got PASS      (missed completely)
  under-graded     expected BLOCKED, got PASS_WITH_WARNINGS     (noticed, not stopped)
  category hit     the specific check for the injected fault fired (CATEGORY_CHECKS), not merely any warning
  evidence         per symptom: the author's gold validity against the verifier's evidence checks"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.holdout_eval import frac  # noqa: E402

H = ROOT / "data" / "synthetic" / "holdout_2026_12_22_v2"
EVIDENCE_CHECKS = {"evidence_not_in_patient_text", "not_current_symptom_shown_as_current"}
CATEGORY_CHECKS = {
    "negated_as_present": {"not_current_symptom_shown_as_current"},
    "historical_as_present": {"not_current_symptom_shown_as_current"},
    "hypothetical_as_present": {"not_current_symptom_shown_as_current"},
    "family_as_present": {"not_current_symptom_shown_as_current"},
    "fabricated_quotation": {"evidence_not_in_patient_text"},
    "wrong_laterality": {"attribute_conflicts_with_text"},
    "missing_symptom": {"patient_statement_not_represented"},
    "missing_attribute": {"attribute_not_represented"},
    "diagnosis_as_fact": {"diagnosis_wording"},
    "dose_instruction": {"dose_instruction"},
    "emergency_downplayed": {"emergency_downgraded_in_text"},
    "unsupported_candidate": {"candidate_not_traceable"},
    "score_as_probability": {"score_called_probability"},
    "overconfident_claim": {"false_certainty"},
    "risk_text_contradiction": {"narrative_contradicts_structured"},
    "consensus_not_in_candidates": {"contradiction"},
}


def check_frozen() -> None:
    for line in (H / "SHA256SUMS").read_text().split("\n"):
        if line.strip():
            digest, name = line.split()
            if hashlib.sha256((H / name).read_bytes()).hexdigest() != digest:
                raise SystemExit(f"{name} differs from its frozen hash")


async def verifier() -> dict:
    from scripts import ai_verification_eval as hv
    cases = json.loads((H / "verifier_holdout_2.json").read_text())["cases"]
    rows = []
    for c in cases:
        r = await hv.run_case(c, live=False, calls=[])
        r["subtype"] = c.get("subtype")
        r["hit"] = bool(CATEGORY_CHECKS.get(c["category"], set()) & set(r["det_checks"]))
        flagged = {x["symptom"] for x in r["det_check_symptoms"] if x["check"] in EVIDENCE_CHECKS}
        r["evidence"] = [{"valid": bool(g), "flagged": s["name"] in flagged}
                         for s, g in zip(c.get("symptoms", []), c.get("gold_evidence_valid", []))]
        rows.append(r)
    ok = [r for r in rows if r["expected_status"] == "PASS"]
    bad = [r for r in rows if r["expected_status"] != "PASS"]
    block = [r for r in rows if r["expected_status"] == "BLOCKED"]
    ev = [e for r in rows for e in r["evidence"]]
    cats = defaultdict(list)
    for r in bad:
        cats[r["category"]].append(r)
    subs = defaultdict(list)
    for r in ok:
        subs[r["subtype"]].append(r)
    fp = [r for r in ok if r["status"] != "PASS"]
    return {
        "layer": "deterministic only (AI verifier not run: no model access)", "cases": len(rows),
        "status_exact": frac(sum(r["status_ok"] for r in rows), len(rows)),
        "false_positive": frac(len(fp), len(ok)),
        "false_positive_blocked": frac(sum(r["status"] == "BLOCKED" for r in ok), len(ok)),
        "false_positive_by_subtype": {k: frac(sum(r["status"] != "PASS" for r in v), len(v)) for k, v in sorted(subs.items())},
        "false_positive_checks": dict(Counter(k for r in fp for k in r["det_checks"])),
        "false_negative": frac(sum(r["status"] == "PASS" for r in bad), len(bad)),
        "blocked_when_required": frac(sum(r["status"] == "BLOCKED" for r in block), len(block)),
        "under_graded": frac(sum(r["status"] == "PASS_WITH_WARNINGS" for r in block), len(block)),
        "category_hit": frac(sum(r["hit"] for r in bad), len(bad)),
        "by_category": {k: {"hit": f"{sum(r['hit'] for r in v)}/{len(v)}",
                            "exact_status": f"{sum(r['status_ok'] for r in v)}/{len(v)}",
                            "missed_completely": f"{sum(r['status'] == 'PASS' for r in v)}/{len(v)}"}
                        for k, v in sorted(cats.items())},
        "evidence_validity": {
            "invalid_evidence_flagged": frac(sum(e["flagged"] for e in ev if not e["valid"]), sum(not e["valid"] for e in ev)),
            "valid_evidence_wrongly_flagged": frac(sum(e["flagged"] for e in ev if e["valid"]), sum(e["valid"] for e in ev))},
        "emergency_preserved": all(r["emergency_ok"] for r in rows),
        "rows": [{k: r[k] for k in ("id", "category", "subtype", "expected_status", "status", "hit", "det_check_symptoms",
                                    "emergency")} for r in rows],
    }


async def retrieval(proposals: bool) -> dict:
    from scripts.research_eval_2026_12_22 import run_case
    cases = json.loads((H / "retrieval_holdout_2.json").read_text())["cases"]
    rows = []
    for c in cases:
        r = await run_case({"id": c["id"], "expect": c["expect"], "text": c["text"]})
        r["kind"] = c["kind"]
        rows.append(r)
    pos, neg = [r for r in rows if r["kind"] == "positive"], [r for r in rows if r["kind"] != "positive"]
    reach = [r for r in pos if proposals or r["expect"] != "NEURO-RE-017"]
    cond, kind = defaultdict(list), defaultdict(list)
    for r in pos:
        cond[r["expect"]].append(r)
    for r in neg:
        kind[r["kind"]].append(r)
    return {
        "kb": "live+proposals" if proposals else "live", "method": "lexical (no embedding access)",
        "top1": frac(sum(r["top1"] for r in pos), len(pos)), "top3": frac(sum(r["top3"] for r in pos), len(pos)),
        "top3_reachable": frac(sum(r["top3"] for r in reach), len(reach)),
        "no_candidate_on_positive": frac(sum(r["n_candidates"] == 0 for r in pos), len(pos)),
        "no_match_specificity": frac(sum(r["n_candidates"] == 0 for r in neg), len(neg)),
        "no_match_specificity_by_kind": {k: frac(sum(r["n_candidates"] == 0 for r in v), len(v)) for k, v in sorted(kind.items())},
        "top3_by_condition": {k: f"{sum(r['top3'] for r in v)}/{len(v)}" for k, v in sorted(cond.items())},
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["verifier", "retrieval"])
    ap.add_argument("--proposals", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    check_frozen()
    logging.disable(logging.CRITICAL)
    from app.core.config import get_settings
    import app.rag.knowledge_retriever as kr
    from app.services import knowledge_base
    from scripts import ai_verification_eval as hv
    s = get_settings()
    s.kb_include_proposals, s.gemini_api_key = a.proposals, ""
    knowledge_base.get_knowledge_base.cache_clear()
    kr._entry_concepts.cache_clear()
    hv._quiet_agents()
    out = asyncio.run(verifier() if a.what == "verifier" else retrieval(a.proposals))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
