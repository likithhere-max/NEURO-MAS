# Privacy and consent audit

> **Policy change, evening of 22 Dec 2026 (owner).** The hosted college prototype holds invented patients only and runs AI by default (`REQUIRE_PATIENT_CONSENT=false`, `PROTOTYPE_FICTIONAL_DATA_ONLY=true`). **No consent is recorded, claimed or implied by that.** An explicit "no" is respected, AI can be turned off per patient and for the whole server, and a notice names Google Gemini and says that masked text is not anonymous. The consent-first mode below still exists, is the default in code, and must be used before any real person's data is entered. Two honest gaps: the server cannot tell invented data from real data, and the 35 patients who were never asked are now processed by policy.

Date 22 Dec 2026. All testing used fictional data. Production consent settings were not changed.

## 1. Consent model as implemented (owner decision 1, option B)

| Processing | Consent needed | Re-checked before sending |
|---|---|---|
| Extraction, embeddings, agent summaries, chat, gap recognition, output verification | the patient's own valid consent record | **yes**, before every request and every retry |
| Knowledge-base ingestion | none: no patient data (`system_scope`) | – |
| Drug-label lookup at openFDA (not AI) | none: only the medicine name is sent | – |

- The rules for a valid record are in OWNER_DECISION_AI_CONSENT.md §2 and in one module, `app/core/consent.py`. Every caller uses it.
- `REQUIRE_PATIENT_CONSENT` and `SYMPTOM_READER_FALLBACK` now default to true. The server refuses to start with the first alone, and refuses the first being false in production.
- **Production is unchanged** and still runs the old policy: redacted text of every patient goes to Gemini until the owner deploys this branch or sets the two variables (DEPLOYMENT_RUNBOOK.md §2).

**How it was tested.** `tests/test_consent_matrix.py` and `tests/test_owner_decisions.py` cover the rules. `tests/local_db/test_consent_end_to_end.py` runs the real API, a real local database with row-level security and the real Google SDK against a local stand-in that records every request:

| Situation | Requests that reached the stand-in |
|---|---|
| No consent: assessment and chat | none |
| Consent: assessment and chat | extraction, embedding, summary, verifier and chat, without the patient's name |
| Consent withdrawn while extraction was being answered | extraction only |
| Flag written directly into the database by a clinician naming themselves | none |

**Known remainder: direct database access.** A signed-in clinician can write to their patient's row through the database API, past the application. If they write their own id, the server ignores it. If they forge the **patient's** id, it counts, because the database does not check who wrote it. `scripts/migration_phase13_consent_guard.sql` closes this in the database. It is **prepared and tested locally only, and not applied anywhere**; it needs separate approval.

## 2. Consent-revocation race (fixed)
- **Before:** consent was read once when the run started. A patient who withdrew it during an assessment could still have the verifier's request sent.
- **Now:** `ProcessingContext.consent_probe` re-reads `patients.external_ai_consent` (through the caller's RLS-scoped client) inside `decide()`. That happens immediately before each consent-requiring request, in the worker thread, after any queueing.
- **Revoked:** nothing is sent. The scope is marked not consented, so later calls in the same run are refused without another read. The verifier reports `skipped_consent_revoked`, which does not fail closed because nothing was due.
- **Probe error:** treated as not consented (`patient_consent_recheck_failed`), and nothing is sent.
- **Unavoidable remainder:**
  1. A revocation committed in the milliseconds between the re-read and the HTTP send is not seen.
  2. A request already sent cannot be recalled from the provider.
- **Tests:** r8 `test_consent_is_reread_immediately_before_sending`, `test_revoked_consent_stops_the_send`, `test_unreadable_consent_stops_the_send`, `test_revocation_during_a_workflow_stops_the_ai_verifier`.

## 3. Abandoned model calls (fixed)
The verifier (20 s) and the gap pass (6 s) used to run with the shared 3-attempt retry. A call that missed its deadline kept running in a thread and could send up to two more requests nobody would read. Now:
- There is **one request**, with no retries.
- The per-request HTTP timeout equals the deadline.
- A cancellation flag is checked before authorisation and again just before sending, so a worker that starts late sends nothing.
- The worker returns a value only. It holds no reference to the workflow state, so it cannot change, persist or relabel the result.
- The run is already marked `failed_timeout` → `NOT_COMPLETED` (fail closed) before persistence.
- Consent is re-checked inside the worker.

Tests: r8 `test_verifier_call_is_one_request_even_on_a_transient_error`, `test_per_request_timeout_matches_the_deadline`, `test_cancelled_call_sends_nothing`, `test_timed_out_verifier_worker_cannot_send_later_or_change_the_result`.

## 4. Redaction

Before any external call, all text passes through `privacy.redact_text` (in redacted mode).

**Masked:**
- email addresses and URLs
- SSN-shaped numbers and dates
- phone numbers: including at sentence end (fixed earlier today) and spaced international forms (fixed now)
- long IDs: including spaced or hyphenated 9–16 digit groups such as national ID numbers (fixed now)
- street addresses with a street-type word (fixed now)
- UK-style postcodes and 6-digit Indian PIN codes before punctuation (fixed now)
- the patient's own known name parts

**Not masked (honest limit), tested in r8 `test_known_limit_other_peoples_names_are_not_masked`:**
- other people's names ("my neighbour John Smith")
- employers, towns and free-form addresses without a number and street type
- rare identifiers in unusual formats

Pattern masking is **not de-identification** under any legal standard, and nothing here is a compliance claim. Clinical numbers ("39.5", "200 mg", "120/80", "3 times a day", years) are tested to remain unmasked.

## 5. Data minimisation in model inputs
- The verifier prompt carries clause texts, symptoms as received, agent summaries and findings, candidates, risk, consensus, medication reconciliation and check results.
- It carries no record id, workflow id, name field, date of birth, contact details or account data (r6 `test_prompt_contains_no_identifiers_beyond_the_text`).
- Patient text is cut at 6,000 characters, and the cut is reported.
- The gap pass sends only the uncovered clauses.

## 6. Logs and stored results
- Model calls log model, latency, token counts and error class only. Grep found no prompt or response text in log statements.
- Privacy audit events store counts per redaction type, never text.
- Stored `result_json.verification` holds model findings that quote the patient's words. These sit in the same RLS-protected table as the assessment itself.

## 7. Session isolation and deletion
- **Isolation** was tested on a disposable database with every migration and RLS policy:
  - the RLS matrix: 24 tests
  - the access, server-controlled and feature suites: 82 tests
  - the end-to-end isolation checks: clinician B cannot assess, read or list clinician A's patient
  - the browser journey: no data is shown after sign-out, and no token remains in sessionStorage
- **Patient deletion behaviour** was not exercised against production (not authorised). The local suites cover protected rows that cannot be deleted directly.

## 8. Emergency independence
- The deterministic pre-scan runs on the raw text before any model.
- The escalation action is built and checkpointed before the AI verifier.
- Every AI failure leaves escalation intact. Tests: r6, r7 G17/G18, and the end-to-end runs (emergency with an observation-write failure; meningitis wording).
