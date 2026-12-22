"""Offline evaluation for the 2026-12-22 research branch. Fictional cases only; no network.

What it runs: the real pipeline from free text to verified result, with the two network parts replaced by their
offline counterparts -- the built-in reader instead of the Gemini extractor, and the lexical matcher instead of
embedding retrieval (the semantic search is made to fail, so the production fallback is what is measured).
So these numbers describe the OFFLINE path only. The Gemini extractor, the gap model pass and embedding retrieval are
not measured here (no API access from this environment).

Usage:  python scripts/research_eval_2026_12_22.py [--proposals] [--json out.json]"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CASES = ROOT / "data" / "synthetic" / "research_eval_2026_12_22.json"


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


async def run_case(case: dict) -> dict:
    from app.orchestrator.orchestrator import run_workflow
    from app.schemas.patient_state import PatientState
    from app.schemas.symptom_assessment import ExtractedSymptomProfile, SymptomAssessmentIn
    from app.services.gap_recognition import recognize_gaps
    from app.services.symptom_extraction import (extract_with_built_in_reader, extracted_profile_to_symptom_ins,
                                                 narrative_context, patient_text)
    payload = SymptomAssessmentIn(free_text=case["text"])
    profile = extract_with_built_in_reader(payload) or ExtractedSymptomProfile()
    gaps = await recognize_gaps(patient_text(payload), profile, model_permitted=False, urgent=False)
    ins = extracted_profile_to_symptom_ins(payload.free_text, profile)
    state = await run_workflow(patient_id="eval", trigger_reason="research_eval", patient_state=PatientState(patient_id="eval"),
                               input_payload={"symptoms": [s.model_dump() for s in ins],
                                              "narrative_context": {**narrative_context(profile), "gap_recognition": gaps.as_dict()}})
    diag = state.agent_results["neuro_diagnostic_agent"].raw_payload
    removed = {c["disease_id"] for c in state.verification.get("removed_candidates", [])}
    cands = [c for c in diag.get("candidate_conditions", []) if c["disease_id"] not in removed]
    obs = state.agent_results["data_intake_agent"].raw_payload.get("observations", [])
    sides = sorted({o.get("laterality") for o in obs if o.get("laterality")})
    ranked = [c["disease_id"] for c in cands]
    exp = case.get("expect")
    return {
        "id": case["id"], "expect": exp, "top": ranked[:3], "top5": ranked[:5],
        "top1": bool(exp) and ranked[:1] == [exp], "top3": bool(exp) and exp in ranked[:3],
        "no_match": diag.get("no_match"), "n_candidates": len(cands),
        "symptoms_read": [s.name for s in profile.symptoms], "gap_status": gaps.status,
        "unresolved": gaps.unresolved_statements, "sides": sides, "side_ok": (case.get("expect_side") in sides) if case.get("expect_side") else None,
        "emergency": state.is_emergency, "verification": state.verification["outcome"],
        "checks": [c["check"] for c in state.verification["checks"]],
        "risk_bucket": state.agent_results["risk_stratification_agent"].raw_payload.get("overall_bucket"),
        "risk_insufficient": state.agent_results["risk_stratification_agent"].raw_payload.get("insufficient_information"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--proposals", action="store_true", help="include the unreviewed KB proposals")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    logging.disable(logging.CRITICAL)

    from app.core.config import get_settings
    import app.rag.knowledge_retriever as kr
    from app.services import knowledge_base
    settings = get_settings()
    settings.kb_include_proposals = args.proposals
    knowledge_base.get_knowledge_base.cache_clear()
    kr._entry_concepts.cache_clear()

    def offline(*a, **k):
        raise RuntimeError("offline evaluation: semantic retrieval not available")
    kr._semantic_search_sync = offline

    cases = json.loads(CASES.read_text())["cases"]
    rows = [asyncio.run(run_case(c)) for c in cases]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["id"].rstrip("0123456789"), []).append(r)
    summary = {}
    pos = [r for r in rows if r["expect"]]
    for name, sel in [("ALL_EXPECTED", pos)] + [(g, v) for g, v in groups.items() if v[0]["expect"]]:
        k1, k3, n = sum(r["top1"] for r in sel), sum(r["top3"] for r in sel), len(sel)
        summary[name] = {"n": n, "top1": k1, "top1_ci95": [round(x, 3) for x in wilson(k1, n)],
                         "top3": k3, "top3_ci95": [round(x, 3) for x in wilson(k3, n)]}
    neg = groups.get("NEG", [])
    summary["NEG_no_candidate"] = {"n": len(neg), "no_candidate": sum(r["n_candidates"] == 0 for r in neg)}
    summary["verification_outcomes"] = {o: sum(r["verification"] == o for r in rows) for o in sorted({r["verification"] for r in rows})}
    summary["nothing_read_by_offline_reader"] = sum(not r["symptoms_read"] for r in rows)
    out = {"kb": "live+proposals" if args.proposals else "live", "summary": summary, "rows": rows}
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
