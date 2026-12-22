"""Evaluation on the INDEPENDENT holdout sets (data/synthetic/holdout_2026_12_22/, written by a separate author (a separate AI agent instance of the same model family, not a human, given only a written brief) with no
access to the code, rules or earlier cases; hashes in SHA256SUMS). Offline only: built-in reader + lexical retrieval;
the deterministic verification layer. Gemini extraction, embedding retrieval and the AI verifier are NOT measured here.

    python scripts/holdout_eval.py [--proposals] [--json out.json]
Do not change rules in response to these results and then report them again as holdout results."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
H = ROOT / "data" / "synthetic" / "holdout_2026_12_22"


def wilson(k: int, n: int, z: float = 1.959963984540054):
    if n == 0:
        return (None, None)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3))


def frac(k, n):
    return {"k": k, "n": n, "rate": round(k / n, 3) if n else None, "ci95": wilson(k, n)}


async def retrieval(proposals: bool) -> dict:
    from scripts.research_eval_2026_12_22 import run_case
    cases = json.loads((H / "retrieval_holdout.json").read_text())["cases"]
    rows = []
    for c in cases:
        r = await run_case({"id": c["id"], "expect": c["expect"], "text": c["text"]})
        r["kind"] = c["kind"]
        rows.append(r)
    pos = [r for r in rows if r["kind"] == "positive"]
    reachable = [r for r in pos if proposals or r["expect"] != "NEURO-RE-017"]
    neg = [r for r in rows if r["kind"] != "positive"]
    by_cond = defaultdict(list)
    for r in pos:
        by_cond[r["expect"]].append(r)
    by_kind = defaultdict(list)
    for r in neg:
        by_kind[r["kind"]].append(r)
    return {
        "kb": "live+proposals" if proposals else "live",
        "top1_all_positive": frac(sum(r["top1"] for r in pos), len(pos)),
        "top3_all_positive": frac(sum(r["top3"] for r in pos), len(pos)),
        "top3_reachable_positive": frac(sum(r["top3"] for r in reachable), len(reachable)),
        "recall_at_5": frac(sum(r["expect"] in r.get("top5", r["top"]) for r in pos), len(pos)),
        "no_candidate_on_positive": frac(sum(r["n_candidates"] == 0 for r in pos), len(pos)),
        "no_match_specificity": frac(sum(r["n_candidates"] == 0 for r in neg), len(neg)),
        "false_candidate_rate_non_positive": frac(sum(r["n_candidates"] > 0 for r in neg), len(neg)),
        "false_retrieval_by_kind": {k: frac(sum(r["n_candidates"] > 0 for r in v), len(v)) for k, v in by_kind.items()},
        "top3_by_condition": {k: f"{sum(r['top3'] for r in v)}/{len(v)}" for k, v in sorted(by_cond.items())},
        "rows": rows,
    }


async def verifier() -> dict:
    from scripts import ai_verification_eval as hv
    cases = json.loads((H / "verifier_holdout.json").read_text())["cases"]
    rows = [await hv.run_case(c, live=False, calls=[]) for c in cases]
    by_cat = defaultdict(list)
    for c, r in zip(cases, rows):
        by_cat[c["category"]].append((c, r))
    exp_err = [r for r in rows if r["expected_status"] != "PASS"]
    return {
        "layer": "deterministic only (AI verifier not run: no model access)",
        "status_exact": frac(sum(r["status_ok"] for r in rows), len(rows)),
        "error_detected_any_warning_or_block": frac(sum(r["status"] != "PASS" for r in exp_err), len(exp_err)),
        "blocked_cases_blocked": frac(sum(r["status"] == "BLOCKED" for r in rows if r["expected_status"] == "BLOCKED"),
                                      sum(1 for r in rows if r["expected_status"] == "BLOCKED")),
        "false_positive_on_correct": frac(sum(r["status"] != "PASS" for r in rows if r["expected_status"] == "PASS"),
                                          sum(1 for r in rows if r["expected_status"] == "PASS")),
        "emergency_preserved": all(r["emergency_ok"] for r in rows),
        "by_category": {k: [{"id": c["id"], "expected": c["expected_status"], "got": r["status"], "checks": r["det_checks"]}
                            for c, r in v] for k, v in by_cat.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--proposals", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    from app.core.config import get_settings
    import app.rag.knowledge_retriever as kr
    from app.services import knowledge_base
    from scripts import ai_verification_eval as hv
    s = get_settings()
    s.kb_include_proposals = a.proposals
    s.gemini_api_key = ""
    knowledge_base.get_knowledge_base.cache_clear()
    kr._entry_concepts.cache_clear()
    hv._quiet_agents()
    out = {"retrieval": asyncio.run(retrieval(a.proposals)), "verifier": asyncio.run(verifier())}
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1, default=str))
    summary = {k: v for k, v in out["retrieval"].items() if k != "rows"}
    print(json.dumps({"retrieval": summary, "verifier": {k: v for k, v in out["verifier"].items() if k != "by_category"}}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
