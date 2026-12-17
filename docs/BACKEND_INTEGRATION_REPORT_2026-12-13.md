# Backend transformation and frontend integration: report (13 December 2026)

**Decision: NO-GO for real users.** The code is a release candidate for a *test* environment. Nothing has touched your
live Supabase, Gemini or mail account. Nothing was committed, pushed, deployed, migrated or rotated.

All model results remain **SYNTHETIC / RESEARCH / DEMONSTRATION**. Nothing here is clinically validated.

## Faults found and fixed

| Fault | Effect before | Fix |
|---|---|---|
| With Gemini down or blocked, symptom assessment stopped before the emergency rules ran | "Face drooping, cannot speak" got an error and no warning | Rules run first on everything typed; urgent wording continues without the model (waits at most 8 s for it) |
| Follow-up answers were never scanned by the emergency rules | "I cannot breathe" in a follow-up box could be missed | Answers are scanned |
| Text nobody could interpret was rated **LOW** risk | Read as reassurance | "Not enough information" on screens and in chat context |
| Cumulative history over 5,000 characters crashed the assessment | Server error for long-term users | Whole text is accepted (limit 20,000, clear 422 above it) |
| Access rules let a signed-in user write records they should not | Forged approved actions and acknowledged alerts; patient could delete a clinician's entry or move a record | Migration `phase9` (not applied live) |
| Observations are written with a column the schema file lacked | Assessment failed on a database built from that file | Column added to the schema file and `phase9` |
| SMTP "try again later" treated as permanent refusal | Message never retried | Retried (up to 3 attempts) |
| Expired session often returned to sign-in with no reason (3 of 8 runs) | Confusing | Reason always shown (8 of 8) |
| Patient list made one query per patient | 34 s at 500 patients | 0.4 s (local measurement) |

## 1. Backend architecture and dependencies

FastAPI (`app/api/routes`, 13 routers) → orchestrator with seven agents (`app/orchestrator`, `app/agents`) → action
safety engine (`app/core/actions.py`) → Supabase through PostgREST using the **caller's token**, so row-level security
decides access. The secret key is used only for account creation, the notification outbox and recipient lookup.
External services: Gemini (one module, `app/ai/gemini_service.py`, behind a redaction and consent gate), Supabase Auth,
optional SMTP, optional Redis (rate limits), optional openFDA label text. The frontend talks only to this API
(`frontend/lib/api.ts`).

## 2. API integration matrix

`API_INTEGRATION_MATRIX_2026-12-13.md`: 69 client methods; 63 used by screens, 6 kept but used by no screen
(`addObservations`, `getRisk`, `getExplanations`, `triggerWorkflow`, `agentsStatus`, `triggerSymptomAssessment`), none
missing. 62 returned 2xx in the browser run. The other seven are those six and `runResearchModel` (no real-data model is
installed; the screen says so).

## 3. Database and row-level security

**How it was tested:** real PostgreSQL 16, the repository's schema plus every migration, real PostgREST 12.2.3, the real
API. Sign-in is a **stand-in** for Supabase Auth. Your live schema may differ from the schema file.

* Cross-patient test: every route that takes a patient, workflow, action, alert, medication, link or contact id was
  called by another patient, another clinician and with no token. No data leaked and no row changed.
* Direct database-API calls with those users' tokens returned nothing and could not forge records.
* Expired, wrong-issuer, wrong-key and non-user tokens get 401. Caregiver limits, revocation and leaving are covered in
  the browser and backend tests.

| Migration (not applied live) | Does | Rollback |
|---|---|---|
| `migration_phase9_access_hardening.sql` | Closes the write holes; records who created or changed entries; adds `observations.workflow_id` if missing | `rollback_phase9_access_hardening.sql` (keeps the columns) |
| `migration_phase10_performance.sql` | Indexes and set-based read policies | `rollback_phase10_performance.sql` |

The app runs with or without them. `create index` briefly blocks writes. Earlier migrations and their status on your
project: see `DATABASE.md`; which are applied live is **unknown** until you run the schema check.

**Consent:** by your decision of 24 October, `REQUIRE_PATIENT_CONSENT` is **false**, so text can go to Gemini without a
per-patient consent record. The screen reports the recorded consent and whether it is enforced; it never assumes consent.

## 4. Missing functionality

| Item | Result |
|---|---|
| Read allergies | Added, with screen |
| Read external-AI consent | Added, with screen; says "unavailable" without the privacy migration |
| Pending-review feed | Added for clinicians; approving now records **approved**, not "executed" |
| Patient data export | Added: rate limited, audited, not cached, no invite secrets |
| Creation time and newest-first ordering | Added |
| Access status | `/whoami` returns the role |
| Audit history | Per patient in the timeline, now readable instead of raw JSON |
| All-patient reports | Not built: no screen or user need identified |
| Cross-patient activity feed | Not built: same reason |
| User management | Not built: there is no administrator role; that is your decision |

## 5. Gemini

**Not tested against the real service: this workspace cannot reach it.** Tested with a replaced client (clearly labelled
mocks): 30 s network timeout, 3 attempts only for temporary errors, one attempt for bad key or bad request, schema
mismatch is an error, redaction before sending, no typed text or provider message in logs, consent gate blocks before
the client is called. To test for real (invented text only):

```
cd backend
python scripts/check_live.py --gemini
```

Limits: redaction is pattern matching, not de-identification. A non-urgent assessment still fails if Gemini is down (no
local extraction fallback) and can take about 90 s to say so. Knowledge search sends the query for embedding.

## 6. E-mail and notifications

Tested with the whole app sending real SMTP to a local mail catcher: one message, to the treating clinician, with no
patient name or symptom; status `sent_unconfirmed`, never "executed"; a repeated request sends nothing more; a refusal
raises a critical alert; temporary failures retry three times; no address or password in logs.

**Not tested: delivery to a real inbox, and password-reset e-mail** (Supabase sends it). `NOTIFICATION_CHANNEL` is
`none` by default, so nothing is sent until you set it.

```
python scripts/check_live.py --email your-address@example.com
```

Gaps: no background worker, so a message left `queued` by a crash is never retried; sending happens during the request;
the duplicate guard between two simultaneous identical requests is per process.

## 7. Agent reliability

* Each agent is isolated with a timeout; a failed agent is reported and the others continue (existing fault tests).
* Deterministic emergency rules are unchanged; only their reach grew. No model can lower risk or suppress an alert.
* `insufficient_information` keeps the old bucket value for compatibility and tells every screen not to show it.
* An urgent warning appears on the streaming screen before the agents finish. The final result can still wait for
  agents that call Gemini.
* The rules miss indirect wording. Their accuracy on real people is unknown.

**Clinical workflows, checked in the browser** (real database and API, Gemini replaced, synthetic inputs):

| Workflow | What was checked | Not checked |
|---|---|---|
| Symptom assessment, diagnosis support, evidence | Runs end to end; urgent and uninterpretable input behave as above | Real Gemini wording and extraction |
| Risk | Screen loads; "not enough information" state | Clinical correctness |
| Monitoring, readings, medication records and response | Logged, saved and compared | |
| Report upload | A synthetic scan is read and ticked values saved | Real scans and layouts |
| Voice and motion | A recording and a motion file are analysed | Real microphones and sensors |
| Patient chat, caregiver access | Flows pass; limits and revocation tested | Real model answers |
| Alert acknowledgement, action approval | The write reaches the database | Delivery outside the app |
| Timeline | Readable sentences, no raw JSON | |

## 8. ML evaluation

**No model was trained or re-scored in this phase.** The figures are from `QUALITY_REPORT_2026-12-13.md`, all on
synthetic data or agent-written sentences: symptom reading recall 55% (indirect descriptions 10%), precision 85%;
escalation recall 66%, precision 57%; course model 91.1%. The targets of 90–95% are **not met**. The symptom sentence
set has now been seen, so another score on it would not be independent. `python -m ml.research.registry verify`
passes; `promote` and `rollback` exist; out-of-range inputs and unreadable recordings are declined. Gemini extraction
has never been scored. No GPU script was added: nothing in this phase trains a model (`backend/scripts/run_gpu_training.bat` remains).

## 9. Security and privacy

**Assets:** health records, account credentials, the secret database key, the Gemini key.
**Actors considered:** anonymous visitor, another patient or clinician, removed caregiver, stolen session token, someone
reading logs.

| Threat | Control | Left over |
|---|---|---|
| Reading another person's data | Row-level security with the caller's token; 404/403; tests above | Live policies unverified |
| Writing records one should not | `phase9` | Not applied live. A patient can still set the status of their own non-approval actions, and can choose any clinician when creating a record |
| Anonymous use of endpoints | `/agents/status` and `/knowledge/*` now need sign-in: they expose internals, spend Gemini quota and no signed-out screen needs them | `/`, `/health`, `/version` stay public for monitoring. `/docs` is public: your choice |
| Cached or sniffed responses | `no-store`, `nosniff`, `no-referrer` on the API | TLS and HSTS come from the host |
| Password attacks and cost abuse | Rate limits on sign-in, assessment, chat, search, export | Per process unless Redis is set |
| Leaks through logs or errors | Error classes only; tested | Host access logs are outside the app |
| Secrets in the repository | Scan of the 7 commits: 0 findings. New files: 2 matches, both dummy test passwords | Rotating old keys is yours |
| Vulnerable packages | `pip-audit` and `npm audit --omit=dev`: none known | Point in time |
| Data sent to Google | Redaction and policy gate | Consent not required by default; see section 3 |

OWASP ASVS 5.0 was used as a checklist of areas (authorisation, sessions, validation, data protection, logging,
configuration). This is **not** an ASVS verification or a penetration test.

## 10. Performance

Local database, 2 CPU cores, 20,500 patients of which 500 belong to one clinician:

| Request | Before | After |
|---|---|---|
| Patient list | 34,148 ms | 434 ms |
| Patient list, first 50 | (no paging) | 116 ms |
| Alerts | 395 ms | 58 ms |

The code change removes the per-patient query; the rest needs `phase10`. The API now accepts `q`, `limit`, `offset`.
The screen still filters in the browser, and Supabase returns at most 1,000 rows by default, so a clinician with more
patients would not see them all. No load test with concurrent users was run.

## 11. Regression results

| Tier | What is real | Result |
|---|---|---|
| Backend unit and mocked | code only | included below |
| Backend local database | PostgreSQL, PostgREST, API, SMTP protocol | 37 tests, passed |
| **Backend total** | | **1,295 passed, 47 skipped, 0 failed** |
| Database rule script | PostgreSQL | passed |
| Frontend | | type check clean, 81/81, build passes |
| Browser, local database | database and API; sign-in stand-in, language model stubbed | 40/40, no page errors |
| Browser, fake database | frontend and routes | 23/23 |
| Smoke | frontend, API mocked | 8/8 |
| Live Supabase, live Gemini, real e-mail | | **not run** |

Skipped, not passed: 44 need a live project, a test project or a Gemini key; 3 need PyTorch.

## 12. Your actions, in order

A copy of the 42 files as they were before this phase is in
`_claude_transfer/backend-2026-12-13/backend-before.tar.gz` (beside the repository). The other 28 files are new.

1. Read the diff. Commit when you are satisfied.
2. Check your live schema (read only): run `scripts/db_introspect.sql` in the Supabase SQL editor, save the result as
   `live_schema.json`, then `python scripts/check_schema.py --live live_schema.json`.
3. In the SQL editor, check nothing forbids the new action status:
   `select conname, pg_get_constraintdef(oid) from pg_constraint where conrelid='public.actions'::regclass and contype='c';`
4. On a **separate test project**, apply the migrations including `phase9` and `phase10`, and run
   `tests/rls_live` (needs `NEUROMAS_TEST_PROJECT=yes`, the three `NEUROMAS_RLS_TEST_*` values and
   `NEUROMAS_TEST_PASSWORD`; see the top of the test file).
5. Run the two live checks in sections 5 and 6, and one password reset.
6. Decide: require patient consent for Gemini (recommended before real users), and whether `/docs` stays public.
7. Still open from before: old test accounts, legacy Supabase keys, Gemini key, clinician, pharmacist and privacy
   review. The clinician pack gained two questions (`review/CLINICIAN_REVIEW.md`).
8. Approve production migrations and deployment separately, after the above.

## 13. Deployment readiness

**NO-GO.** Blocking: live schema and access rules unverified, `phase9` not applied, live Gemini, e-mail and sign-in
untested, clinician, pharmacist and privacy reviews outstanding, no clinical validation. Ready for: your own local use
and a test project.
