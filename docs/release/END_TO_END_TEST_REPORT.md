# End-to-end test report

Date 22 Dec 2026. All data fictional. No production system used.

## 1. API end-to-end on a disposable stack (no mocks between layers)
- **Command:** `POSTGREST_BIN=<path> python backend/scripts/e2e_local_stack.py --json docs/release/evidence/e2e_local_stack.json`
- **Environment:** real FastAPI app (uvicorn) → real PostgreSQL 16 with every migration and RLS → PostgREST 12.2.3 → Auth stand-in. No model configured: built-in reader, lexical retrieval, rule-based verification.
- **Result:** 12/12 scenarios and 7/7 checks pass (re-run on the sprint's final code, `a5f1c47`).

| Scenario | HTTP | Outcome |
|---|---|---|
| normal (resting hand tremor) | 200 | candidates PD, ET; verification PASS; stored |
| multiple symptoms | 200 | stored; **emergency raised** because "my right foot feels numb" matches a stroke rule (over-alert, safe direction; listed for clinician review) |
| denied symptom | 200 | dizziness and numbness not given to agents |
| historical / hypothetical / family history | 200 | only the current headache used |
| contradictory side | 200 | PASS_WITH_WARNINGS (`attribute_conflicts_with_text`) |
| medication mention | 200 | `ibuprofen` flagged as not on record (levetiracetam matched the record); PASS_WITH_WARNINGS |
| vague single symptom | 200 | fatigue → ET, MS (shared word shown) |
| unrecognised wording | 502 | clear "could not be read … seek care" message, no fake result |
| emergency (status epilepticus wording) | 200 | emergency, escalation action present |
| emergency (meningitis wording; rule fixed today) | 200 | emergency, escalation action present |

| Check | Result |
|---|---|
| Duplicate request (same Idempotency-Key) replayed, not re-run | pass |
| Clinician B cannot assess clinician A's patient | pass (403/404) |
| Clinician B's patient list does not include A's patient | pass |
| No token → refused | pass |
| Consent recorded but no model → AI review "unavailable", never "completed" | pass |
| Stream sends `urgent` before the result | pass |
| Emergency survives a failed observation write | pass |

## 2. Browser journey (real Chrome, production Next.js build, the same disposable stack)
- **Command:** `POSTGREST_BIN=<path> CHROME_PATH=/usr/bin/google-chrome python3 frontend/e2e/fullstack_local.py docs/release/evidence/fullstack_browser.json`
- **Result:** **22/22**. Since the owner decisions it also covers the consent card (all six uses, confirmation, recording, withdrawal), the AI status lines, the fixed template, and chat without consent:
  - login;
  - own patient listed, another clinician's patient not listed;
  - assessment completes through the UI;
  - AI review shown as not run without consent;
  - similarity wording, no probability wording;
  - unassessable risk not shown as "low";
  - emergency shown prominently;
  - another clinician's patient page shows nothing;
  - after sign-out no patient data and no token;
  - no uncaught page errors.

## 3. Mocked UI smoke (existing)
- **Command:** `CHROME_PATH=/usr/bin/google-chrome bash frontend/e2e/run.sh`
- **Result:** 8/8. The API is mocked there; it covers login error states and ML-lab abstention rendering.

## 4. In-process adversarial and fault scenarios
The tests use the real orchestrator, with faults injected at the model boundary:
- Gemini failure, timeout and malformed output;
- verifier crash → NOT_COMPLETED with escalation kept;
- gap-model failure;
- agent crash and timeout (`test_orchestrator`, `test_agent_failure_injection`);
- database outage (`test_database_outage`);
- consent absent or revoked;
- privacy and redaction failure;
- emergency plus model down plus observation-write failure.

These are covered by r6, r7, r8 and the existing suites. All pass in the full run.

## 5. Workflow order verified
original input → emergency pre-scan (checkpoint) → extraction → gap recognition → agents → retrieval → risk and consensus → deterministic verification → escalation action (checkpoint) → AI verification → safety gate → non-emergency actions → persistence → response

Asserted by:
- r6 `test_emergency_is_escalated_and_checkpointed_before_the_model_runs`: order `prescan, emergency_action, model`;
- `test_orchestrator_concurrency`;
- the end-to-end stream check.

## 6. Not covered
- Hosted Supabase, Render, Netlify.
- Gemini, live.
- Email.
- Report upload with real OCR in the browser (covered by API tests only).
- Caregiver flows in the browser.
- Mobile layouts.
