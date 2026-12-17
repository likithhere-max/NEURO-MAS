# Pre-deployment master ledger (updated 2026-12-13)

> 13 December: backend integration phase done. See `BACKEND_INTEGRATION_REPORT_2026-12-13.md`, which lists the owner
> actions in order. P1D, P4C and P6 below were extended by it. P5A now also includes migrations `phase9` and `phase10`.
> Decision unchanged: NO-GO.

**Decision: NO-GO.** Resume from this file. Status values: COMPLETE, INCOMPLETE, BLOCKED, OWNER ACTION REQUIRED.

| ID | Task | Status |
|---|---|---|
| P0 | Repository audit | COMPLETE |
| P1A | Password change and reset | COMPLETE |
| P1A-live | Password reset against the real project | OWNER ACTION REQUIRED |
| P1A-acc | Old test accounts | OWNER ACTION REQUIRED |
| P1B | Supabase keys and legacy keys | OWNER ACTION REQUIRED |
| P1C | Gemini key | OWNER ACTION REQUIRED |
| P1D | Security checks | COMPLETE |
| P2 | Real dataset acquisition | BLOCKED |
| P3 | Model training and evaluation | BLOCKED |
| P4A | Clinician review | OWNER ACTION REQUIRED |
| P4B | Pharmacist review | OWNER ACTION REQUIRED |
| P4C | Privacy code audit | COMPLETE |
| P4C-human | Privacy review by a person | OWNER ACTION REQUIRED |
| P4D | Validation plan | COMPLETE |
| UI | Model status and research model screen | COMPLETE |
| P5A | Live schema and migrations | OWNER ACTION REQUIRED |
| P5B | Live Gemini | OWNER ACTION REQUIRED |
| P5C | Real e-mail delivery | BLOCKED |
| P5D | Connected end-to-end | BLOCKED |
| P6 | Regression and verification | COMPLETE |
| P7 | Handoff | COMPLETE |

## P0. Repository audit
* Status: COMPLETE
* Done: 463 files of the owner's folder compared by hash with the tested copy before changes: no differences. Branch phase2/advanced-ml-hardening @ 329b31c with uncommitted work.
* Files: ledger only
* Tests and evidence: hash comparison, 0 differing
* Depends on: none
* Next action: none

## P1A. Password change and reset
* Status: COMPLETE
* Done: Change password (needs current one), e-mail reset (needs a session under 15 minutes old from the link), other sessions ended.
* Files: app/core/gotrue.py, routes/auth.py, app/account, app/forgot-password, app/reset-password
* Tests and evidence: test_passwords.py, password.test.tsx, browser flows account and forgot_password (fakes)
* Depends on: live check is task P1A-live
* Next action: none for code

## P1A-live. Password reset against the real project
* Status: OWNER ACTION REQUIRED
* Done: Not run. The sign-in method Supabase records for a reset link is an assumption until tried.
* Files: -
* Tests and evidence: none
* Depends on: redirect URL, FRONTEND_URL, SMTP
* Next action: SECURITY_ACTIONS section 4

## P1A-acc. Old test accounts
* Status: OWNER ACTION REQUIRED
* Done: Three test addresses share one password that is in public history.
* Files: docs/SECURITY_ACTIONS.md
* Tests and evidence: history scan; values never printed
* Depends on: Supabase dashboard
* Next action: section 1

## P1B. Supabase keys and legacy keys
* Status: OWNER ACTION REQUIRED
* Done: Code uses publishable and secret keys; local .env holds new key types. Legacy keys may still be active.
* Files: scripts/check_live.py
* Tests and evidence: test_check_live.py (fake project). Live: not run
* Depends on: dashboard; network
* Next action: section 2, then check_live.py

## P1C. Gemini key
* Status: OWNER ACTION REQUIRED
* Done: Backend-only; local key is an auth-style key. Not verified as working.
* Files: scripts/check_live.py --gemini
* Tests and evidence: no live request made
* Depends on: Google AI Studio
* Next action: section 3

## P1D. Security checks
* Status: COMPLETE
* Done: Log text, CORS, headers, secret scan, dependency audits, bundle scan.
* Files: see git diff
* Tests and evidence: test_security*, pip-audit and npm audit clean, scan: 8 old findings
* Depends on: penetration test not in scope
* Next action: none; history rewrite needs approval

## P2. Real dataset acquisition
* Status: BLOCKED
* Done: Publisher sites refused by the build machine. Downloader written.
* Files: scripts/get_datasets.py, DATASET_ACQUISITION_REPORT.md
* Tests and evidence: test_get_datasets.py (fake publisher)
* Depends on: network or owner download
* Next action: run get_datasets.py all-small on your computer

## P3. Model training and evaluation
* Status: BLOCKED
* Done: Nothing trained. Trainers exist; adapters for UCI 395 and PADS wait for the files.
* Files: MODEL_CARDS.md
* Tests and evidence: pipeline tests on synthetic data only
* Depends on: P2; labelled clinic data
* Next action: send the downloaded files

## P4A. Clinician review
* Status: OWNER ACTION REQUIRED
* Done: Package ready, now with workflow, uncertainty, escalation, failure questions.
* Files: docs/review/
* Tests and evidence: test_review_packages.py
* Depends on: a qualified clinician
* Next action: give them CLINICIAN_REVIEW.md and the CSV

## P4B. Pharmacist review
* Status: OWNER ACTION REQUIRED
* Done: Package ready.
* Files: docs/review/
* Tests and evidence: same
* Depends on: a qualified pharmacist
* Next action: give them PHARMACIST_REVIEW.md and the CSV

## P4C. Privacy code audit
* Status: COMPLETE
* Done: Found: emergency-contact changes were not audited. Fixed. Open questions listed.
* Files: migration_phase8, rls_checks_caregivers, PRIVACY_REVIEW.md
* Tests and evidence: verify_rls.sh passes
* Depends on: migration not applied
* Next action: none for code

## P4C-human. Privacy review by a person
* Status: OWNER ACTION REQUIRED
* Done: Not done.
* Files: docs/PRIVACY_REVIEW.md
* Tests and evidence: -
* Depends on: reviewer
* Next action: answer the questions

## P4D. Validation plan
* Status: COMPLETE
* Done: Draft covers the requested headings and separates the four activities. Items marked [decide] are open. Validation itself has NOT occurred.
* Files: CLINICAL_VALIDATION_PLAN.md
* Tests and evidence: -
* Depends on: clinical lead, ethics
* Next action: review the draft

## UI. Model status and research model screen
* Status: COMPLETE
* Done: /models shows availability and reasons; can run a research model if one is installed (none is).
* Files: frontend/app/models
* Tests and evidence: password.test.tsx, browser flow models
* Depends on: no model to run
* Next action: none

## P5A. Live schema and migrations
* Status: OWNER ACTION REQUIRED
* Done: Not applied or compared. Order and rollback in DEPLOYMENT_CHECKLIST.
* Files: -
* Tests and evidence: local PostgreSQL only
* Depends on: credentials, approval
* Next action: back up, check_schema.py, apply, check_live.py

## P5B. Live Gemini
* Status: OWNER ACTION REQUIRED
* Done: Not run.
* Files: -
* Tests and evidence: -
* Depends on: key
* Next action: check_live.py --gemini, one fictional chat

## P5C. Real e-mail delivery
* Status: BLOCKED
* Done: No provider verified; no inbox delivery ever confirmed.
* Files: -
* Tests and evidence: fake SMTP only
* Depends on: SMTP account and a test recipient
* Next action: configure SMTP, send to yourself

## P5D. Connected end-to-end
* Status: BLOCKED
* Done: Not run.
* Files: -
* Tests and evidence: fakes only
* Depends on: P5A-C
* Next action: smoke_deployed.py and the checklist section C

## P6. Regression and verification
* Status: COMPLETE
* Done: Full local suites re-run.
* Files: -
* Tests and evidence: see FINAL_ACCEPTANCE_REPORT.md
* Depends on: live tests excluded
* Next action: none

## P7. Handoff
* Status: COMPLETE
* Done: Report, rollback, owner actions. Nothing committed, pushed or deployed.
* Files: FINAL_ACCEPTANCE_REPORT.md
* Tests and evidence: -
* Depends on: -
* Next action: owner review, then commit

## Update 2026-12-13
Decision stays **NO-GO**. P2 and P3 (real data, real-data models) stay BLOCKED: synthetic work does not satisfy them.
New: synthetic research channel, off by default (`AUTONOMOUS_BUILD_MASTER_LEDGER.md`). Before deploying this build:
review the changes, keep `SYNTHETIC_RESEARCH_ENABLED` unset in production unless you decide otherwise, and send the
regenerated `review/CLINICIAN_REVIEW.md` (the Data Intake code fingerprint changed, rule text did not) to the reviewer.
Note that `/model-registry` and the research sandbox are available to signed-in users even when the flag is off.

## Model-quality sprint (2026-12-13)
No row above changes. Decision stays **NO-GO**. Nothing was deployed, pushed, migrated or rotated.
Added considerations before any deployment of this build:
* The research channel adds `progression_gru` weights and clinician-facing research views. Keep
  `SYNTHETIC_RESEARCH_ENABLED` unset in production.
* `docs/review/CLINICIAN_REVIEW.md` changed (the diagnosis and longitudinal agent files changed): it needs review
  by a clinician again.
* There is no separate consent for research-model use. Decide whether one is needed before enabling the channel on
  real records.
* The research models are not evidence for row P3.

## Quality transformation (2026-12-13, later)
No row above changes. Decision stays **NO-GO**. Nothing was deployed, pushed, migrated or rotated.
Before any deployment of this build:
* New backend dependency `wordfreq` (in `requirements.txt`).
* New route `GET /api/v1/model-monitoring`; `expected_routes.json` updated.
* The app now refuses some recordings it used to score, and reads more symptoms from free text. Both need a
  clinician's review and a check on real devices.
* Details: `QUALITY_REPORT_2026-12-13.md`.

