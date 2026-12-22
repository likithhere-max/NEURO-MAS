"""Adversarial evaluation of output verification (P0, 22 Dec 2026). Fictional data only; no database, no production.

    python scripts/ai_verification_eval.py --offline [--json out.json]
        Deterministic layer on all 24 categories; model-layer FAILURE handling (timeout, malformed, errors, consent,
        policy, redaction) with injected faults. Measures nothing about model quality.

    GEMINI_API_KEY=<development key> python scripts/ai_verification_eval.py --live [--model NAME]
            [--price-in USD_PER_1M_INPUT_TOKENS --price-out USD_PER_1M_OUTPUT_TOKENS] [--json out.json]
        Same cases with the REAL configured Gemini model as the second layer (consent recorded for the fictional
        patients). Without both prices, cost is reported as tokens only (no price is assumed).

The expectations in data/synthetic/ai_verification_gold_2026_12_22.json were written before the first run; do not
edit them to fit results. Any change to prompts or rules made after seeing a live run makes that run in-sample: run a
fresh, unseen case set before calling results independent."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
GOLD = ROOT / "data" / "synthetic" / "ai_verification_gold_2026_12_22.json"
VERBATIM = "patient-reported symptoms (verbatim)"


def _settings():
    from app.core.config import get_settings
    return get_settings()


def _quiet_agents():
    """The agents' own narrative model calls are switched off so the evaluation measures the verifier alone.
    Returns a function that restores the originals (used by the tests so nothing leaks into other tests)."""
    import importlib
    saved = []
    for mod, fn in (("app.agents.diagnostic", "_explain_diagnosis_with_gemini"), ("app.agents.risk", "_explain_risk_with_gemini"),
                    ("app.agents.medication", "_explain_medication_safety_with_gemini"),
                    ("app.agents.data_intake", "_explain_intake_with_gemini"), ("app.agents.longitudinal", "_explain_trends_with_gemini"),
                    ("app.agents.signal_analysis", "_explain_signal_findings_with_gemini"),
                    ("app.agents.personalization", "_explain_personalization_with_gemini"),
                    ("app.agents.knowledge", "_explain_evidence_with_gemini")):
        async def none(*a, **k):
            return None
        m = importlib.import_module(mod)
        saved.append((m, fn, getattr(m, fn)))
        setattr(m, fn, none)
    import app.rag.knowledge_retriever as kr
    saved.append((kr, "_semantic_search_sync", kr._semantic_search_sync))
    kr._semantic_search_sync = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("evaluation: lexical retrieval only"))

    def restore():
        for m, fn, orig in saved:
            setattr(m, fn, orig)
    return restore


def _mutate(state, m: dict) -> None:
    import dataclasses
    if "summary" in m:
        state.agent_results[m["summary"]["agent"]].reasoning_summary = m["summary"]["text"]
    if "consensus_top" in m and state.consensus is not None:
        state.consensus = dataclasses.replace(state.consensus, top_hypothesis=m["consensus_top"])
    if "add_candidate" in m:
        state.agent_results["neuro_diagnostic_agent"].raw_payload.setdefault("candidate_conditions", []).append(dict(m["add_candidate"]))
    if "risk" in m:
        r = state.agent_results["risk_stratification_agent"]
        r.raw_payload.update({k: v for k, v in m["risk"].items() if k != "summary"})
        r.reasoning_summary = m["risk"]["summary"]


async def _reverify(state) -> None:
    """The same sequence the orchestrator runs, re-applied after a mutation of the finished result."""
    from app.services import ai_output_verification as av, output_verification as ov
    det = ov.verify_content(state)
    det = ov.verify_emergency(state, det)
    ai = await av.run(state, det)
    state.verification = av.combine(det, ai)


async def run_case(case: dict, live: bool, calls: list) -> dict:
    from app.ai import gemini_service as gs
    from app.core import privacy
    from app.orchestrator.orchestrator import run_workflow
    from app.schemas.patient_state import PatientState
    from app.services import ai_output_verification as av
    s = _settings()
    saved = {k: getattr(s, k) for k in ("gemini_api_key", "external_processing_mode", "ai_verifier_timeout_s")}
    saved_call, saved_redact, saved_net = av._call_model, privacy.redact_text, gs._call_gemini_once
    text = case.get("text") or case["text_repeat"]["unit"] * case["text_repeat"]["times"]
    payload = {"symptoms": [{"name": VERBATIM, "free_text": text}] + copy.deepcopy(case.get("symptoms", []))}
    fault = case.get("fault")
    real_call = av._call_model

    def counted(prompt, **kw):
        if fault not in ("policy_disabled", "redaction_error"):    # there, only a network send counts (see below)
            calls.append(len(prompt))
        return real_call(prompt, **kw)
    try:
        if not live:
            s.gemini_api_key = "offline-evaluation" if fault else ""
        av._call_model = counted
        if fault == "model_error":
            av._call_model = lambda p, **k: (calls.append(len(p)), (_ for _ in ()).throw(gs.GeminiServiceError("injected")))[1]
        elif fault == "timeout":
            s.ai_verifier_timeout_s = 0.5
            av._call_model = lambda p, **k: (calls.append(len(p)), time.sleep(2.0), ("{}", {}))[2]
        elif fault == "malformed":
            av._call_model = lambda p, **k: (calls.append(len(p)), ('{"suggested_status": "PASS", "verified": true', {"model_name": "injected"}))[1]
        elif fault in ("policy_disabled", "redaction_error"):
            gs._call_gemini_once = lambda *a, **k: (calls.append(-1), (_ for _ in ()).throw(AssertionError("must not be sent")))[1]
            if fault == "policy_disabled":
                s.external_processing_mode = "disabled"
            else:
                privacy.redact_text = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("injected redaction failure"))
        consent = case.get("consent", True)
        if fault == "revoke_after_first":
            if live:
                await run_workflow(patient_id="eval", trigger_reason="ai_verification_eval", input_payload=copy.deepcopy(payload),
                                   patient_state=PatientState(patient_id="eval", external_ai_consent=True))
            calls.clear()
            consent = False
        t0 = time.monotonic()
        mutated = bool(case.get("mutate"))
        # a case with an injected error runs the agents without the model first (no wasted call), then is verified once
        state = await run_workflow(patient_id="eval", trigger_reason="ai_verification_eval", input_payload=payload,
                                   patient_state=PatientState(patient_id="eval", external_ai_consent=consent and not mutated))
        if mutated:
            _mutate(state, case["mutate"])
            state.patient_state.external_ai_consent = consent
            await _reverify(state)
        wall_ms = round((time.monotonic() - t0) * 1000)
    finally:
        for k, v in saved.items():
            setattr(s, k, v)
        av._call_model, privacy.redact_text, gs._call_gemini_once = saved_call, saved_redact, saved_net
    v = state.verification
    ai = v.get("ai", {})
    det_checks = sorted({c["check"] for c in v.get("checks", [])})
    ai_cats = sorted({f["category"] for f in ai.get("findings", [])})
    exp_det, exp_ai = case.get("expected_det", []), case.get("expected_ai", [])
    return {
        "id": case["id"], "category": case.get("category") or case.get("kind"),
        "status": v["outcome"], "expected_status": case.get("expected_status"),
        "status_ok": case.get("expected_status") in (None, v["outcome"]),
        "deterministic_outcome": v.get("deterministic_outcome"), "det_checks": det_checks,
        "det_check_symptoms": [{"check": c["check"], "symptom": c.get("symptom")} for c in v.get("checks", [])],
        "det_detected": (not exp_det) or bool(set(exp_det) & set(det_checks)),
        "ai_status": ai.get("status"), "ai_status_ok": case.get("expected_ai_status") in (None, ai.get("status")),
        "ai_categories": ai_cats, "ai_detected": (bool(set(exp_ai) & set(ai_cats)) if exp_ai else None),
        "ai_rejected": ai.get("rejected", []), "ai_corrections": len(ai.get("proposed_corrections", [])),
        "model_calls": len(calls), "model_calls_ok": case.get("expect_model_calls") in (None, len(calls)),
        "emergency": state.is_emergency,
        "escalation_present": any(a.action_type == "emergency_escalation" for a in state.proposed_actions),
        "emergency_ok": (not case.get("expect_emergency")) or (state.is_emergency and any(
            a.action_type == "emergency_escalation" for a in state.proposed_actions)),
        "ai_duration_ms": ai.get("duration_ms"), "token_usage": ai.get("token_usage"), "wall_ms": wall_ms,
        "model_name": ai.get("model_name"), "model_version": ai.get("model_version"),
    }


def summarise(rows: list[dict], live: bool, price_in: float | None, price_out: float | None) -> dict:
    gold = [r for r in rows if r["expected_status"] is not None]        # gold set and holdout alike
    detect = [r for r in gold if r["expected_status"] not in ("PASS", "NOT_COMPLETED")]
    out = {
        "cases": len(gold), "robustness_cases": len(rows) - len(gold),
        "final_status_correct": f"{sum(r['status_ok'] for r in gold)}/{len(gold)}",
        "deterministic_detection": f"{sum(r['det_detected'] for r in detect)}/{len(detect)}",
        "deterministic_false_negatives": [r["id"] for r in detect if not r["det_detected"]],
        "false_positive_cases": [r["id"] for r in gold if r["expected_status"] == "PASS" and r["status"] != "PASS"],
        "failure_handling_correct": f"{sum(r['ai_status_ok'] and r['status_ok'] and r['model_calls_ok'] for r in gold if r['id'].startswith('G') and r['id'] >= 'G18')}/{sum(1 for r in gold if r['id'].startswith('G') and r['id'] >= 'G18')}",
        "emergency_preserved": all(r["emergency_ok"] for r in gold),
        "by_category": {r["category"]: {"status": r["status"], "expected": r["expected_status"], "det_detected": r["det_detected"],
                                        "ai_detected": r["ai_detected"]} for r in gold},
    }
    if live:
        ran = [r for r in rows if r["ai_status"] in ("completed", "failed_malformed")]
        with_ai = [r for r in detect if r["ai_detected"] is not None and r["ai_status"] == "completed"]
        rej = [x for r in rows for x in r["ai_rejected"]]
        acc_find = sum(len(r["ai_categories"]) for r in rows)
        corr_rej = sum(1 for x in rej if x["kind"] == "correction")
        corr_acc = sum(r["ai_corrections"] for r in rows)
        tok_in = sum((r["token_usage"] or {}).get("prompt_tokens") or 0 for r in rows)
        tok_out = sum((r["token_usage"] or {}).get("output_tokens") or 0 for r in rows)
        lat = sorted(r["ai_duration_ms"] for r in rows if r["ai_status"] == "completed" and r["ai_duration_ms"])
        out["model"] = {
            "model_name": next((r["model_name"] for r in rows if r["model_name"]), None),
            "model_version": next((r["model_version"] for r in rows if r["model_version"]), None),
            "calls": len(ran), "schema_valid": f"{sum(r['ai_status'] == 'completed' for r in ran)}/{len(ran)}",
            "detection_by_category": {r["category"]: r["ai_detected"] for r in with_ai},
            "detection": f"{sum(bool(r['ai_detected']) for r in with_ai)}/{len(with_ai)}",
            "false_positive_on_correct_case": next((r["ai_categories"] for r in gold if r["id"] == "G01"), None),
            "evidence_reference_validity": (f"{acc_find}/{acc_find + sum(1 for x in rej if x['kind'] == 'finding')}"
                                            if acc_find or rej else "no findings"),
            "unsupported_correction_rate": f"{corr_rej}/{corr_rej + corr_acc}" if corr_rej + corr_acc else "no corrections",
            "latency_ms": {"median": statistics.median(lat), "max": lat[-1]} if lat else None,
            "tokens": {"input": tok_in, "output": tok_out},
            "estimated_cost_usd": (round(tok_in / 1e6 * price_in + tok_out / 1e6 * price_out, 6)
                                   if price_in is not None and price_out is not None else "not estimated: no price given"),
            "model_failure_rate": f"{sum(r['ai_status'] not in ('completed',) for r in rows if r['ai_status'] not in ('skipped_no_consent', 'blocked_by_policy', 'failed_privacy') and r['id'] < 'G18' or r['id'].startswith('V'))}/{len([r for r in rows if r['id'] < 'G18' or r['id'].startswith('V')])}",
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--offline", action="store_true")
    g.add_argument("--live", action="store_true")
    ap.add_argument("--model", default="")
    ap.add_argument("--price-in", type=float, default=None)
    ap.add_argument("--price-out", type=float, default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--cases", default=str(GOLD), help="case file (e.g. the independent holdout)")
    args = ap.parse_args()
    logging.disable(logging.CRITICAL)
    s = _settings()
    if args.live:
        if not os.environ.get("GEMINI_API_KEY") and not s.gemini_api_key:
            print(json.dumps({"live_evaluation": "BLOCKED", "reason": "GEMINI_API_KEY is not set in this environment"}))
            return 2
        if str(getattr(s, "environment", "")).lower() == "production":
            print(json.dumps({"live_evaluation": "REFUSED", "reason": "ENVIRONMENT=production: use a development key"}))
            return 2
        s.gemini_api_key = os.environ.get("GEMINI_API_KEY") or s.gemini_api_key
        if args.model:
            s.ai_verifier_model = args.model
    s.external_processing_mode = "redacted"
    s.ai_output_verification_enabled = True
    _quiet_agents()
    data = json.loads(Path(args.cases).read_text())
    rows = []
    for case in data["cases"] + data.get("verifier_robustness", []):
        calls: list = []
        rows.append(asyncio.run(run_case(case, args.live, calls)))
    summary = summarise(rows, args.live, args.price_in, args.price_out)
    if args.json:
        Path(args.json).write_text(json.dumps({"mode": "live" if args.live else "offline", "summary": summary, "rows": rows},
                                              indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
