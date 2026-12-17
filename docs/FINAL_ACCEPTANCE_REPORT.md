# NEURO-MAS final acceptance report (updated 2026-12-13)

## Decision: NO-GO
The latest model and test results are in `QUALITY_REPORT_2026-12-13.md` (1236 backend tests passed, 47 skipped).
The evidence and model tables below are from the earlier sprint of the same day.
Required gates are open: credentials and test accounts, live database verification, model evidence, clinician and
pharmacist review, human privacy review and live integrations.

## Code state
Branch `phase2/advanced-ml-hardening`, commit `329b31c`, plus uncommitted changes (`git status` lists them; this
includes the sprints of 2026-12-12 and 2026-12-13, the latest being model quality and agent research views). Nothing committed, pushed, deployed, migrated or rotated.

## Actually completed
* Password change and e-mail password reset, with screens.
* Model status screen with a form for research models.
* Audit records for emergency-contact changes.
* Tools for you: `scripts/get_datasets.py` (datasets), `scripts/check_live.py` (your keys and access rules).
* Synthetic data engine and 11 research models, with a clinician-only research channel that is off by default.
* Model-quality sprint: calibration fixed, escalation re-evaluated on a frozen cohort, neural course model promoted,
  independent stress test, research views for the Diagnosis, Monitoring and Orchestrator agents, Models page detail.
* Review packs extended; privacy checklist; validation plan completed as a draft.
* Earlier the same day: minimal caregiver alerts, log and CORS hardening, deployment verifier, drift and
  medication-response tooling (`COMPLETION_REPORT.md`).

## Verified test evidence (2026-12-13; local, synthetic data and fakes)
| Check | Result |
|---|---|
| Backend `pytest` | 1145 passed, 47 skipped, 0 failed (cloud workspace); 1144 passed, 48 skipped, 0 failed on a copy of your folder in your laptop's Linux shell |
| Model tests with PyTorch (`test_model_quality`, synthetic engine and research) | 47 passed |
| Frontend | type check clean, 43/43 tests, production build passes |
| Browser flows | 14/14 on a freshly started test server, no page errors (database, sign-in, e-mail, language model faked) |
| GPU scripts | run end to end on CPU; shipped artifacts unchanged by the check runs |

Browser note: on two earlier runs the forgotten-password flow failed (the screenshot showed an empty e-mail field,
probably filled before the page was ready), and reusing the same test server for a second run also failed two other
flows because it keeps state. The third run, on a restarted server, passed 14/14. The sign-in pages were not changed.

**Skipped (47 in the cloud):** 44 need live Supabase, Gemini or a test project; 3 need PyTorch (run separately above).

**Not tested:** anything on a GPU; the GPU batch file on Windows; live Supabase, Gemini or e-mail.

Not re-run on 2026-12-13 (from 2026-12-12; no database, dependency or header change since): access rules on local
PostgreSQL 16, production-mode `verify_deployment.py` server, security headers, `pip-audit`, `npm audit`, secret scan.

## Research model findings to know (SYNTHETIC)
| Item | Result |
|---|---|
| Symptom calibration error | 0.234 before, 0.027 now; 0.073 from free text |
| Escalation alerts | recall 0.61, precision 0.41; not better than the previous model at ranking |
| Neural course model | accuracy 0.862 against 0.777 for the previous one |
| Unfamiliar wording | only about 15% of symptoms read; answered cases right less than half the time |

## The seven agents
| Agent | Code | Covered by |
|---|---|---|
| Data Collection | `data_intake`, report intake and OCR | `test_report_intake`, `test_seven_agents_e2e` |
| Diagnosis | `neuro_diagnostic`, `knowledge` | `test_agents`, seven-agent test |
| Monitoring | `longitudinal`, `signal_analysis` | `test_monitoring`, longitudinal tests |
| Treatment | `medication_safety`, `personalization` | `test_medication_checks`, seven-agent test |
| Notifier | `emergency`, actions, notification dispatch | `test_notification_dispatch`, seven-agent test |
| Orchestrator | dependency graph, consensus, streaming | `test_orchestrator*` |
| Patient Chat | `copilot`, chat assistant | `test_chat_assistant`, seven-agent test |
`test_seven_agents_e2e` runs them together on a fake database and mail server. Research-model views on the Diagnosis, Monitoring and Orchestrator agents are separate from the agents' work and
are covered by `test_model_quality` and `test_synthetic_research`. No agent was verified against live services.

## Status by area
| Area | Status |
|---|---|
| Security engineering | done locally; account actions open |
| Datasets | none acquired (blocked) |
| Models | 11 trained on SYNTHETIC data (research only, CPU); none on real data; two earlier demos, not for patients |
| Clinician / pharmacist review | not started |
| Privacy | code audit done; human review open |
| Live database | not checked; migrations not applied |
| Integrations | not verified |

## Owner actions, in order
1. Delete or re-password the three test accounts; deactivate legacy Supabase keys (`SECURITY_ACTIONS.md`).
2. Download the datasets: `python scripts/get_datasets.py all-small`, or zips into a folder you share.
3. Back up, apply migrations, run `check_live.py --gemini` (`DEPLOYMENT_CHECKLIST.md`).
4. Set up password-reset redirect and SMTP; try a reset and a test notification to yourself.
5. Review the changes, then commit and push.
6. Have a clinician re-review `review/CLINICIAN_REVIEW.md` (two agent files changed).
7. Decide whether research-model use needs its own consent before the channel is enabled on real records.

## Professional reviews required
Clinician, pharmacist (`review/`), privacy (`PRIVACY_REVIEW.md`), ethics and regulatory opinion before any study.

## Blocked by external dependencies
Dataset downloads; labelled and consented data for app features and outcomes; SMTP provider; live network access.

## Deployment blockers
`PRE_DEPLOYMENT_MASTER_LEDGER.md`: every row that is not COMPLETE.

## Rollback
Render and Netlify: republish the previous deploy. Migrations only add objects; leave them in place. Restore the
database from backup only for data damage. Details: `DEPLOYMENT_CHECKLIST.md` section D.
