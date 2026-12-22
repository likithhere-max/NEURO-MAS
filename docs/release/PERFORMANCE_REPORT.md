# Performance report

> **Update, evening of 22 Dec 2026.** The hosted assessment now makes up to six AI requests instead of up to eleven. Upper limits: review 20 s, explanation 25 s, search help 10 s. Real hosted times: FINAL_RELEASE_STATUS.md once measured.

Date 22 Dec 2026.
- **Environment:** this container (2 vCPU), disposable local stack (one uvicorn process, PostgREST, PostgreSQL 16), no model.
- **Workload:** the same synthetic "resting tremor" assessment.
- **Evidence:** `docs/release/evidence/e2e_local_stack.json` holds the latest run (final code `a5f1c47`): sequential median 930 ms (p95 964); 5 concurrent median 1,194 ms (p95 1,279); 0 errors in 60. The tables in §1 and §2 are from the earlier run in which the first fix was measured.

These numbers describe this machine and the offline path. They are **not** production latency: Render, network distance to Supabase, and Gemini calls are all absent.

## 1. Defect found and fixed: blocking database calls on the event loop
- **Before:** the async symptom-assessment endpoint made blocking Supabase calls (patient read, replay check, patient-state build, persistence, observations, assessment row) directly on the event loop. With the single uvicorn process the Dockerfile starts, concurrent requests were **fully serialised**: 5 concurrent requests each took about 5× a single one. While one assessment was writing, every other request waited, including emergency streams and health checks.
- **Fix:** these calls now run in worker threads (`asyncio.to_thread`).

| Measure (n = 30 each) | Before fix | After fix |
|---|---|---|
| Sequential end-to-end median / p90 / p95 | 924 / 948 / 962 ms | 976 / 1,002 / 1,064 ms |
| 5 concurrent, median / p90 / p95 | **4,448 / 5,209 / 5,440 ms** | **1,531 / 1,692 / 1,711 ms** |
| Errors | 0 / 60 | 0 / 60 |

The remaining routes were measured and fixed in the validation sprint: §6.

## 2. Where the time goes (after the fix, sequential)

| Stage | Median |
|---|---|
| All nine agents together (from `agent_completed.duration_ms`) | about 21 ms: intake 6, diagnostic 6.5, medication 5, others ≤ 1 |
| Gap recognition (deterministic) | 1.3 ms (max 2.8) |
| Deterministic verification | 0.8 ms (max 1.4) |
| AI verification | not run (no model); bounded at 20 s when it runs |
| Remainder (database round trips through PostgREST and the gateway, serialisation) | about 950 ms |

The database share is dominated by sequential round trips on this local stack. The hosted latency is unknown.

## 3. Model cost and latency
Not measured: there was no model access. The harness reports tokens per call, and cost only when you pass current prices; no price is assumed. Prompt size is about 5,400 characters median and 12,000 maximum for the verifier.

## 4. Timeouts (not increased)

| Setting | Value |
|---|---|
| Per-request model timeout | 30 s (agents and extraction, up to 3 attempts, transient errors only) |
| Gap model pass | 6 s, 1 attempt |
| AI verifier | 20 s, 1 attempt |
| Urgent-text extraction budget | 8 s |
| Agent timeouts and workflow deadline | unchanged |

**Trade-off:** a consented, non-emergency assessment can wait up to 20 s longer for the AI review. Emergency escalation is recorded before it.

## 5. Not measured
- Render CPU and memory.
- Production database latency.
- Model latency, tokens and rate limits.
- Behaviour above 5 concurrent requests.

## 6. Event-loop audit of every route (validation sprint)
**Method.** All 11 route files were read. Plain `def` routes (patients, history, monitoring, alerts, caregivers, auth, cohort, research models, report saving, tremor, gait, spiral) already run in worker threads and never block the loop. Only `async def` handlers can. Four still did: chat, structured assessment, report extraction and voice. Two smaller places also did: building the clients in the symptom assessment, and the urgent pre-check of its stream.

**Measurement.** `scripts/route_blocking_bench.py`: real API, PostgreSQL and PostgREST on this machine, 5 concurrent requests, 15 per route. Each database request is delayed by a **simulated** 40 ms to stand in for network time (an assumption, not the hosted latency). `/health` needs no database, so its slowest answer shows how long the whole server was blocked. The extraction and voice files are tiny.

| Route (before → after) | Median, 5 concurrent (ms) | Slowest `/health` meanwhile (ms) |
|---|---|---|
| chat | 3,577 → 914 | 3,316 → 17 |
| structured assessment | 6,784 → 1,722 | 3,610 → 261 |
| report extraction | 1,310 → 379 | 975 → 19 |
| voice (save) | 754 → 368 | 710 → 78 |
| symptom assessment | 1,878 → 2,047 | 391 → 54 |
| symptom assessment stream, urgent | 2,552 → 2,827 | 394 → 82 |
| patients list (control, unchanged) | 246 → 291 | 31 → 39 |

The control route was also 18% slower in the "after" run, because other work was running on the machine. The two symptom rows are therefore no evidence of a slowdown, nor of a speed-up. The 261 ms left in the structured assessment is agent computation, not database waiting.

**Guard.** `tests/test_no_blocking_calls_in_async_routes.py` reads every route and fails if an `async def` handler calls the database directly.
Evidence: `evidence/route_blocking_before.json`, `route_blocking_after.json`.
