# NEURO-MAS release candidate: report after the owner decisions

> **Superseded on the evening of 22 Dec 2026** by the AI-layer release: see FINAL_RELEASE_STATUS.md, AI_ARCHITECTURE.md, AI_FALLBACK_AND_RECOVERY.md and AI_SYNTHESIS_REPORT.md. The text below describes the state before it.

- **Date:** 22 Dec 2026. **Branch:** `research/gap-verification-2026-12-22`, local only. **Tested code:** `ceb54a6`; later commits change documents and evidence only.
- **Production:** `c768b9f`, untouched. Nothing was pushed, merged, deployed or migrated, and no production setting changed. **Production therefore still sends masked patient text to Gemini without consent.**
- All tests used fictional data. Nothing here is a claim of clinical readiness, accuracy or compliance.

## 1. What was implemented

| Decision | Result |
|---|---|
| **1. Consent for all six AI calls** | Implemented. Consent is re-read before every request and every retry. Missing, unreadable, incomplete or old records count as no. Only the patient can agree if they have a login. Without consent the app works offline and says what is weaker |
| **2. Fixed text when AI verification did not complete** | Implemented for every non-completed state and for blocked results. Model text is removed before storing and returning. Emergencies are recorded first and shown first |
| **3. Live evaluation** | Package and PowerShell steps ready (LIVE_EVALUATION.md). **Not run: no live result exists.** It does not cover the gap model pass or the quality of summaries and chat |

Details: OWNER_DECISION_AI_CONSENT.md (including three points I had to interpret), PRIVACY_AND_CONSENT_AUDIT.md §1, AI_OUTPUT_VERIFICATION_REPORT.md third addendum.

## 2. Defects found on the way, and fixed
1. A retry after a failed request did not re-read consent.
2. A clinician could record consent for a patient who has an account.
3. "AI not permitted" was shown when the offline reader had simply recognised nothing.
4. A filler word such as "patient" could be the only reason a condition was listed (RETRIEVAL_EVALUATION_REPORT.md, addendum).
5. The first version of the template showed risk "medium" under an emergency message. No level is shown there now.
6. The new consent card would have crashed against an older backend.

Items 4 and 5 were found by looking at the screens, not by a test. Both now have tests.

## 3. Test results (`scripts/release_check.sh` on `ceb54a6`)

| Suite | Result | Evidence |
|---|---|---|
| Backend, including local-database tests | **1,946 passed, 0 failed, 49 skipped** | backend_full.log |
| RLS and anonymous access, local database | **45 passed** (24 RLS, 18 anonymous, 3 checks of the test guard) | rls_local.log |
| API end to end | 12/12 scenarios, 7/7 checks | e2e_local_stack.json |
| Verifier gold set, offline (in-sample) | 24/24 | gold_offline.json |
| Type check | clean | frontend_tsc.log |
| Frontend tests | 119/119 | frontend_vitest.json |
| Browser journey (Chrome, production build, local API and database) | 22/22 | fullstack_browser.json |
| Production build | OK | frontend_build.log |

- **New for the decisions:** 144 backend tests, 16 frontend tests, 10 browser checks. Nine of the backend tests run the real API, database and Google SDK against a local stand-in for Gemini.
- **Changed tests:** existing tests that assumed "AI always on" now assert the new policy.
- **The 49 skipped:** 42 are the RLS and anonymous tests, which pass in their own run. **7 did not run anywhere:** 4 need live services, 3 need PyTorch.
- **Unchanged:** the rule checks caught the fault in 36 of 80 unseen faulty outputs, and emergency rules alerted on 11 of 18 unseen descriptions. This work did not improve either.

## 4. Status

| Component | Status | Remaining blocker |
|---|---|---|
| Consent for all patient-data AI calls | PASS on the branch | Not deployed; database guard is a separate migration |
| Offline operation without consent | PASS WITH WARNINGS | Weaker reading and search, stated to the patient |
| Fixed template | PASS WITH WARNINGS | Wording needs clinician review |
| Emergency independence | PASS | – |
| Emergency recognition | **PARTIAL** | 11/18 unseen descriptions; also over-alerts; clinician review |
| Rule-based output checks | **PARTIAL** | Miss about half of naturally worded faults |
| AI output verification | PARTIAL | Never run against the real model |
| Live Gemini: verifier, extraction, embeddings | BLOCKED | Owner's development key |
| Live quality of gap model pass, summaries, chat | NOT COVERED | No evaluation exists |
| Patient data isolation | PASS locally | Hosted policies not tested |
| Clinician and pharmacist approval | REQUIRED | Packages regenerated; earlier hashes are void |
| Deployment readiness | PARTIAL | The blockers in §6 |
| Deployment | NOT AUTHORISED | Owner |

## 5. Deployment settings (Render; prepared, not applied)
```
REQUIRE_PATIENT_CONSENT=true
SYMPTOM_READER_FALLBACK=true
AI_CONSENT_VALID_FROM=<release time, e.g. 2026-12-23T10:00:00+05:30>
EXTERNAL_PROCESSING_MODE=redacted
AI_OUTPUT_VERIFICATION_ENABLED=true
AI_VERIFIER_TIMEOUT_S=20
KB_INCLUDE_PROPOSALS=false
```
Set the first two together, before the new code, and deploy the backend before the website. Exact order and checks: DEPLOYMENT_RUNBOOK.md. No migration is needed.

## 6. Blockers
1. **Owner:** run the live evaluation.
2. **Clinician:** emergency rules, fixed patient text, check severities.
3. **Owner, with legal advice:** the consent wording.
4. **Owner:** whether to apply `migration_phase13_consent_guard.sql`. Without it, a clinician who bypasses the app and calls the database directly can forge a consent record.
5. **Owner:** approval to deploy.

All open points: REMAINING_GAPS.md.

## 7. Changed files
`git diff --name-status 3bff6dd..HEAD` lists all of them.

| Area | Files |
|---|---|
| New backend | `app/core/consent.py`, `app/services/safe_presentation.py` |
| New, not applied | `scripts/migration_phase13_consent_guard.sql`, `scripts/rollback_phase13_consent_guard.sql` |
| Backend | `app/core/config.py`, `app/core/privacy.py`, `app/ai/gemini_service.py`, `app/orchestrator/orchestrator.py`, `app/services/chat_assistant.py`, `app/services/repository.py`, `app/api/routes/{chat,patients,workflows}.py`, `app/rag/knowledge_retriever.py`, eight files in `app/agents/` |
| New frontend | `components/AiStatusNote.tsx`, `components/TemplateResult.tsx` |
| Frontend | `components/{AssessmentSummary,PrivacyControls,VerificationNotice}.tsx`, `lib/api.ts`, patient pages `analysis`, `assessment`, `chat` |
| Configuration | `render.yaml`, `backend/.env.example` |
| New tests | `tests/test_owner_decisions.py`, `tests/local_db/test_consent_end_to_end.py` |
| Changed tests | 12 backend files, 2 frontend files, `e2e/fullstack_local.py`, `scripts/e2e_local_stack.py` |
| Documents | this folder, `docs/review/`, six older documents in `docs/` |

---

# Record of the previous sprint
## Corrections to the previous evidence package
- **Wrong:** "report uploads are kept in Supabase Storage". The files are never stored and the app does not use Storage.
- **Contradictory:** the verifier report said failed calls are retried and consent is read only at the start; its addendum said the opposite. The addendum was right; the body is corrected.
- **Miscounted:** "27 RLS tests" were 24 plus 3 checks of the test's own guard.
- **Misleading:** 30/30 supported a "PASS WITH WARNINGS" for the rule checks. The unseen set does not.
- **Overstated:** the `/agents/status` list included an agent that never ran.
- **Removed:** `rls_local_junit.xml`, left over from an older run.
- **Process:** in this sprint the first full run was started without the database tool and would have skipped 82 tests. It was stopped, and the script now refuses to start without it.

