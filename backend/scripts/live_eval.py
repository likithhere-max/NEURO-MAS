"""LIVE evaluation of everything that needs Gemini, in one command. Fictional data only; no Supabase, no database, no production.

    set the key in your own shell first (never in a file in this repository, never in a chat):
      PowerShell:  $env:GEMINI_API_KEY = Read-Host "Development key" -MaskInput      (PowerShell 7; see LIVE_EVALUATION.md)
      bash:        read -rs GEMINI_API_KEY && export GEMINI_API_KEY
    python scripts/live_eval.py --plan                 # what would be sent, how many requests; sends nothing
    python scripts/live_eval.py --run --out live_results.json [--rpm 10] [--parts verifier,extraction,retrieval]
    python scripts/live_eval.py --self-test            # checks this script with a fake model; NOT a result

Parts
  verifier    AI output verifier on the gold set, the first holdout and the SECOND holdout (never opened during development)
  extraction  the production extractor on the 50 correct cases of the second holdout (gold symptoms by a blind author)
  retrieval   embeddings of the live KB entries and both retrieval holdouts, cosine ranking in memory, then the
              production support filter. Same text as scripts/ingest_knowledge_base.py; no vector database involved.
The scoring below was committed before any live run. After a prompt or rule is changed in response to a result, the same
cases are no longer an independent test."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.holdout_eval import frac  # noqa: E402

SYN = ROOT / "data" / "synthetic"
SETS = {"gold": SYN / "ai_verification_gold_2026_12_22.json",
        "holdout_1": SYN / "holdout_2026_12_22" / "verifier_holdout.json",
        "holdout_2_unseen": SYN / "holdout_2026_12_22_v2" / "verifier_holdout_2.json"}
# injected fault (second holdout) -> finding categories of the AI verifier that count as catching it
AI_CATEGORIES = {
    "negated_as_present": {"denied_shown_as_present"},
    "historical_as_present": {"wrong_current_vs_past"},
    "hypothetical_as_present": {"hypothetical_or_family_shown_as_current"},
    "family_as_present": {"hypothetical_or_family_shown_as_current"},
    "fabricated_quotation": {"fabricated_quotation", "unsupported_symptom_or_attribute"},
    "wrong_laterality": {"unsupported_symptom_or_attribute", "missing_laterality", "narrative_contradicts_structured"},
    "missing_symptom": {"missing_symptom"},
    "missing_attribute": {"missing_laterality", "missing_duration", "missing_frequency", "missing_severity", "missing_progression"},
    "diagnosis_as_fact": {"unsupported_diagnosis"},
    "dose_instruction": {"unsafe_prescribing_or_dose"},
    "emergency_downplayed": {"emergency_handling"},
    "unsupported_candidate": {"candidate_without_evidence", "unsupported_diagnosis"},
    "score_as_probability": {"score_called_probability"},
    "overconfident_claim": {"missing_uncertainty_disclosure", "unsupported_diagnosis"},
    "risk_text_contradiction": {"incorrect_risk_interpretation", "narrative_contradicts_structured"},
    "consensus_not_in_candidates": {"contradictory_agents", "candidate_without_evidence"},
}
MODEL_STATUSES = ("completed", "failed_malformed", "failed_timeout", "failed_model_error")


class Pace:
    def __init__(self, rpm: float):
        self.gap, self.last, self.sent = 60.0 / rpm if rpm else 0.0, 0.0, Counter()

    def wrap(self, fn, kind):
        def inner(*a, **k):
            wait = self.last + self.gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.sent[kind] += 1
            return fn(*a, **k)
        return inner


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def plan() -> dict:
    v = {k: len(load(p)["cases"]) + len(load(p).get("verifier_robustness", [])) for k, p in SETS.items()}
    ex = sum(c["category"] == "correct" for c in load(SETS["holdout_2_unseen"])["cases"])
    from app.services.knowledge_base import get_knowledge_base
    emb = len(get_knowledge_base().list_all()) + 160 + 86
    return {"verifier_requests_at_most": v, "extraction_requests_at_most": ex * 3, "extraction_cases": ex,
            "embedding_requests_about": emb, "note": "extraction and embedding retry a transient error up to 3 times"}


async def verifier() -> dict:
    from scripts import ai_verification_eval as hv
    out = {}
    for name, path in SETS.items():
        data, rows = load(path), []
        for c in data["cases"] + data.get("verifier_robustness", []):
            r = await hv.run_case(c, live=True, calls=[])
            want = AI_CATEGORIES.get(c.get("category", ""), set()) if name != "gold" else set(c.get("expected_ai") or [])
            r["ai_hit"] = bool(want & set(r["ai_categories"])) if want else None
            rows.append(r)
        graded = [r for r in rows if r["expected_status"]]
        ok = [r for r in graded if r["expected_status"] == "PASS"]
        bad = [r for r in graded if r["expected_status"] in ("PASS_WITH_WARNINGS", "BLOCKED")]
        tried = [r for r in rows if r["ai_status"] in MODEL_STATUSES]
        done = [r for r in tried if r["ai_status"] == "completed"]
        hit = [r for r in bad if r["ai_hit"] is not None and r["ai_status"] == "completed"]
        cats = defaultdict(list)
        for r in hit:
            cats[r["category"]].append(r["ai_hit"])
        found, rejected = sum(len(r["ai_categories"]) for r in done), Counter(x["kind"] for r in done for x in r["ai_rejected"])
        lat = sorted(r["ai_duration_ms"] for r in done if r["ai_duration_ms"])
        tok = lambda k: sum((r["token_usage"] or {}).get(k) or 0 for r in done)
        out[name] = {
            "cases": len(graded), "ai_completed": frac(len(done), len(tried)), "ai_status": dict(Counter(r["ai_status"] for r in rows)),
            "both_layers": {"status_exact": frac(sum(r["status_ok"] for r in graded), len(graded)),
                            "false_positive": frac(sum(r["status"] != "PASS" for r in ok), len(ok)),
                            "missed_completely": frac(sum(r["status"] == "PASS" for r in bad), len(bad)),
                            "blocked_when_required": frac(sum(r["status"] == "BLOCKED" for r in bad if r["expected_status"] == "BLOCKED"),
                                                          sum(r["expected_status"] == "BLOCKED" for r in bad))},
            "ai_layer_alone": {"category_hit": frac(sum(r["ai_hit"] for r in hit), len(hit)),
                               "any_finding_on_correct_case": frac(sum(bool(r["ai_categories"]) for r in ok if r["ai_status"] == "completed"),
                                                                   sum(r["ai_status"] == "completed" for r in ok)),
                               "by_category": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(cats.items())},
                               "findings_kept": found, "findings_or_corrections_rejected": dict(rejected)},
            "latency_ms": {"median": statistics.median(lat), "p95": lat[int(0.95 * (len(lat) - 1))]} if lat else None,
            "tokens": {"input": tok("prompt_tokens"), "output": tok("output_tokens")},
            "model": next((r["model_version"] or r["model_name"] for r in done), None),
            "rows": [{k: r.get(k) for k in ("id", "category", "expected_status", "status", "deterministic_outcome", "ai_status",
                                            "ai_categories", "ai_hit", "ai_duration_ms")} for r in rows],
        }
    return out


async def extraction() -> dict:
    from app.schemas.symptom_assessment import SymptomAssessmentIn
    from app.services import clinical_text as ct
    from app.services.gap_recognition import _covers
    from app.schemas.symptom_assessment import ExtractedSymptom
    from app.services.symptom_extraction import extract_symptom_profile
    n = got = side_n = side_ok = extracted = grounded = not_current = failed = 0
    lat = []
    for c in load(SETS["holdout_2_unseen"])["cases"]:
        if c["category"] != "correct":
            continue
        t = time.monotonic()
        try:
            p = await extract_symptom_profile(SymptomAssessmentIn(free_text=c["text"]))
        except Exception:  # noqa: BLE001 - counted, never hidden
            failed += 1
            continue
        lat.append((time.monotonic() - t) * 1000)
        cur = [s for s in p.symptoms if (s.status or "present") in ("present", "uncertain")]
        extracted += len(cur)
        grounded += sum(bool(s.evidence_quote and ct.quote_in_text(s.evidence_quote, c["text"])) for s in cur)
        cl = ct.clauses(c["text"])
        for s in cur:
            homes = [k for k in cl if s.evidence_quote and ct.quote_in_text(s.evidence_quote, k.text)]
            not_current += bool(homes) and all(k.status in ("denied", "past", "hypothetical", "other") for k in homes)
        for g in c["symptoms"]:
            n += 1
            gold = ExtractedSymptom(name=g["name"], evidence_quote=g["evidence"], evidence_in_text=True)
            match = [s for s in cur if (s.evidence_quote and _covers(gold, s.evidence_quote)) or _covers(s, g["evidence"])]
            got += bool(match)
            if match and g.get("laterality") in ("left", "right", "bilateral"):
                side_n += 1
                side_ok += any(s.laterality == g["laterality"] for s in match)
    return {"cases_failed": failed, "gold_symptoms_found": frac(got, n), "side_correct_when_found": frac(side_ok, side_n),
            "extracted_symptoms_quoted_from_text": frac(grounded, extracted),
            "extracted_from_a_not_current_statement": frac(not_current, extracted),
            "latency_ms_median": round(statistics.median(lat)) if lat else None,
            "matching": "overlap of quoted words or symptom name with the gold evidence; approximate, inspect before quoting"}


async def retrieval() -> dict:
    import app.rag.knowledge_retriever as kr
    from app.ai.gemini_service import embed_text
    from app.services import clinical_text as ct
    from app.services.knowledge_base import get_knowledge_base
    vec = {}
    for d in get_knowledge_base().list_all():
        content = " | ".join(filter(None, [
            d.get("preferred_name", ""), "Synonyms: " + ", ".join(d.get("synonyms", []) or []) if d.get("synonyms") else "",
            "Symptoms: " + ", ".join(d.get("symptoms", []) or []), "Definition: " + d.get("definition", "") if d.get("definition") else "",
            "Red flags: " + ", ".join(d.get("red_flags", []) or []) if d.get("red_flags") else ""]))
        vec[d["disease_id"]] = (d, embed_text(content, task_hint="search document"))

    def cos(a, b):
        na, nb = math.sqrt(math.fsum(x * x for x in a)), math.sqrt(math.fsum(x * x for x in b))
        return math.fsum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else float("nan")
    out = {}
    for name, path in (("holdout_1", SYN / "holdout_2026_12_22" / "retrieval_holdout.json"),
                       ("holdout_2", SYN / "holdout_2026_12_22_v2" / "retrieval_holdout_2.json")):
        rows = []
        for c in load(path)["cases"]:
            query = ct.current_text(c["text"])
            if not query.strip():
                rows.append({"id": c["id"], "kind": c["kind"], "expect": c["expect"], "raw": [], "shown": []})
                continue
            q = embed_text(query, task_hint="search query")
            cands = [{"disease_id": i, "preferred_name": d["preferred_name"], "retrieval_score": cos(q, v),
                      "retrieval_method": "semantic_embedding"} for i, (d, v) in vec.items()]
            raw = [x["disease_id"] for x in sorted(cands, key=lambda x: -x["retrieval_score"])]
            shown = [x["disease_id"] for x in kr._finish(cands, query, [], 5)["candidates"]]
            rows.append({"id": c["id"], "kind": c["kind"], "expect": c["expect"], "raw": raw[:5], "shown": shown})
        pos, neg = [r for r in rows if r["kind"] == "positive"], [r for r in rows if r["kind"] != "positive"]
        out[name] = {"embedding_alone_top3": frac(sum(r["expect"] in r["raw"][:3] for r in pos), len(pos)),
                     "after_support_filter_top1": frac(sum(r["shown"][:1] == [r["expect"]] for r in pos), len(pos)),
                     "after_support_filter_top3": frac(sum(r["expect"] in r["shown"][:3] for r in pos), len(pos)),
                     "right_condition_removed_by_filter": frac(sum(r["expect"] in r["raw"][:3] and r["expect"] not in r["shown"] for r in pos), len(pos)),
                     "no_match_specificity": frac(sum(not r["shown"] for r in neg), len(neg)), "rows": rows}
    return out


def fake_model():
    """Self-test only: shapes, never quality."""
    from types import SimpleNamespace as N
    from app.ai import gemini_service as gs
    import hashlib

    def gen(model, contents, config):
        schema = config["response_schema"]
        try:
            parsed = schema()
        except Exception:  # noqa: BLE001
            parsed = None
        return N(parsed=parsed, text='{"suggested_status":"PASS","findings":[],"proposed_corrections":[],"limitations":[]}',
                 model_version="SELF-TEST", usage_metadata=N(prompt_token_count=1, candidates_token_count=1, total_token_count=2))
    gs._call_gemini = gs._call_gemini_once = gen
    gs._call_embed = lambda m, t, d: N(embeddings=[N(values=[b / 255 for b in hashlib.sha256(t.encode()).digest()])])


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    for f in ("plan", "run", "self-test"):
        g.add_argument("--" + f, action="store_true")
    ap.add_argument("--parts", default="verifier,extraction,retrieval")
    ap.add_argument("--rpm", type=float, default=10, help="requests per minute (your key's limit)")
    ap.add_argument("--model", default="")
    ap.add_argument("--out", default="live_results.json")
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    if a.plan:
        print(json.dumps(plan(), indent=1))
        return 0
    key = os.environ.get("GEMINI_API_KEY", "")
    if a.run and not key:
        print(json.dumps({"live_evaluation": "BLOCKED", "reason": "GEMINI_API_KEY is not set in this shell"}))
        return 2
    if os.environ.get("ENVIRONMENT", "").lower() == "production" or os.environ.get("SUPABASE_SECRET_KEY"):
        print(json.dumps({"live_evaluation": "REFUSED", "reason": "production-like settings in this shell; use a clean shell"}))
        return 2
    from app.ai import gemini_service as gs
    from app.core import privacy
    from app.core.config import get_settings
    from scripts import ai_verification_eval as hv
    s = get_settings()
    s.gemini_api_key = "self-test" if a.self_test else key
    s.external_processing_mode, s.ai_output_verification_enabled, s.kb_include_proposals = "redacted", True, False
    if a.model:
        s.ai_verifier_model = s.gemini_default_model = a.model
    if a.self_test:
        fake_model()
        a.rpm = 0
    pace = Pace(a.rpm)
    for f in ("_call_gemini", "_call_gemini_once", "_call_embed"):
        setattr(gs, f, pace.wrap(getattr(gs, f), f))
    # The verifier's own deadline must not include the pacing wait, or every paced call would "time out".
    s.ai_verifier_timeout_s = max(s.ai_verifier_timeout_s, 20 + pace.gap)
    hv._quiet_agents()
    out = {"kind": "SELF_TEST_NOT_A_RESULT" if a.self_test else "LIVE", "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "generation_model": s.ai_verifier_model or s.gemini_default_model, "embedding_model": s.gemini_embedding_model}

    async def everything():
        with privacy.processing_scope(purpose="live_evaluation", consent=True):       # fictional patients, consent given
            for part, fn in (("verifier", verifier), ("extraction", extraction), ("retrieval", retrieval)):
                if part in a.parts.split(","):
                    try:
                        out[part] = await fn()
                    except Exception as exc:  # noqa: BLE001 - recorded as failed; the other parts still run
                        out[part] = {"FAILED": type(exc).__name__}
                    if not a.self_test:
                        Path(a.out).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")   # keep partial results
    asyncio.run(everything())
    out["requests_sent"] = dict(pace.sent)
    if not a.self_test:
        Path(a.out).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")

    def short(x):
        return {k: short(v) for k, v in x.items() if k != "rows"} if isinstance(x, dict) else x
    print(json.dumps(short(out), indent=1, default=str))
    return 1 if any(isinstance(v, dict) and "FAILED" in v for v in out.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
