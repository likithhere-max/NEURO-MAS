# Gemini evaluation — status: BLOCKED (external)

> **Update, evening of 22 Dec 2026.** No development key exists here and the API host is blocked, so the systematic live evaluation is still **NOT RUN**. What was observed on the hosted service with invented patients is in FINAL_RELEASE_STATUS.md; a handful of assessments is a smoke test, not an evaluation. The new requests (search help, explanation) are not covered by `scripts/live_eval.py` yet.

> **Use LIVE_EVALUATION.md for the current commands.** One script (`scripts/live_eval.py`) now covers the verifier, extraction and embedding retrieval and replaces the table of commands below. Rechecked in the validation sprint: still blocked.

Date 22 Dec 2026. **No live Gemini call was made in this mission.** Every model-dependent result in this release package comes from offline runs or mocked or faked responses, and is labelled as such.

## Blocker, checked today
1. No development `GEMINI_API_KEY` exists in this environment: `backend/.env` is absent and the variable is unset. The harness reports `{"live_evaluation": "BLOCKED", "reason": "GEMINI_API_KEY is not set in this environment"}` (exit code 2).
2. The network policy of this environment refuses the API host. A request with a placeholder key returned `403 request blocked: no rule allows host "generativelanguage.googleapis.com"` from the egress proxy.
3. The production key (on Render) must not be used for development evaluation, and the deployment is not authorised.

Either one alone blocks the evaluation.

## What is ready to run (one command each, on a machine that can reach the API, with a development key in your own shell)

| Evaluation | Command (from `backend/`) | Measures |
|---|---|---|
| AI output verifier, gold set (24 categories + 8 probes) | `GEMINI_API_KEY=… python scripts/ai_verification_eval.py --live --json live_gold.json --price-in <USD/1M in> --price-out <USD/1M out>` | detection per category, false positives, evidence-reference validity, rejected-correction rate, schema-valid rate, latency, tokens, cost, failure rate |
| AI verifier on the **independent holdout** (30 cases) | `... ai_verification_eval.py --live --cases data/synthetic/holdout_2026_12_22/verifier_holdout.json --json live_holdout.json` | the same, on unseen cases |
| Gemini extraction | `GEMINI_API_KEY=… SYMPTOM_READER_FALLBACK=false python -m ml.research.symptom_ablation data/benchmarks/symptom_sealed_v2.jsonl` (superseded: extraction is measured by `scripts/live_eval.py`) | recall and precision against 873 labelled sentences |
| Embedding retrieval | `scripts/test_semantic_search.py` against the **test** Supabase project after `scripts/ingest_knowledge_base.py` | top-k on the holdout set |

Pricing: no price is assumed in code. Pass the current published price for the model you configure.


## What was verified without the model (and how)

| Property | Evidence | Kind |
|---|---|---|
| Every external call goes through `gemini_service` → `privacy.authorize_external_call` | grep inventory (SYSTEM_INVENTORY.md §3); no other module imports the SDK | static |
| Verifier and gap pass need **patient** consent, re-read immediately before sending | r8 consent tests, r6, the workflow revocation test | offline; network replaced at `_call_gemini_once` |
| Redaction happens before sending; a name, phone and sentence-end number are masked | r6 `test_real_privacy_path_redacts…`, r7 | offline |
| Redaction or authorisation failure → nothing sent, fail closed | r6, r7 G24, r8 | offline |
| Verifier and gap calls are one request with a per-request timeout equal to the deadline; a worker that starts late sends nothing | r8 | offline |
| Strict JSON validation: unknown fields, enums, sizes; evidence references; correction safety rules | r6 (55 tests) | offline |
| Timeout, malformed output, provider error, empty output → NOT_COMPLETED (verifier) or a template fallback (narratives) | r6, r7, existing test_gemini_integration_mocked | mocked |
| Token and latency fields are read from the SDK response | r6 with a fake response object | mocked |
| Invalid credentials and rate limits | existing `is_transient_error` tests: 429 retried for narratives; 401/400 not retried; verifier never retries | mocked |

## Not known until the live run
- Whether the configured model follows the response schema.
- How often its findings survive evidence validation.
- What it detects per category, and its latency, token use and cost.
- Extraction recall.
- Embedding retrieval quality.
