# NEURO-MAS final acceptance report (2026-12-12)

> Later status: `FINAL_ACCEPTANCE_REPORT.md` and `PRE_DEPLOYMENT_MASTER_LEDGER.md`.

**Deployment status: BLOCKED — PRE-DEPLOYMENT ACCEPTANCE NOT YET COMPLETE**

Nothing was pushed, committed to your repository, deployed or applied to a live database. No key was rotated.
No model was trained. Nothing is clinically reviewed or validated.

## What was done
| Area | Change | State |
|---|---|---|
| Caregiver privacy | Alerts share the minimum by default (`minimal`, `summary`, `full`; `full` needs records permission); generic message text; revocation stops retries; audit entry | implemented, tested locally; migration not applied |
| ML tooling | Medication-response table builder, input drift check, model-health endpoint, baseline score in model cards | implemented, tested on synthetic data; not trained |
| Review | Clinician and pharmacist packs generated from the code; draft validation plan | awaiting human review |
| Security | Exception text removed from logs; wildcard CORS and CORS credentials removed; security headers; secret scan; dependency audit | implemented, tested locally |
| Deployment preparation | `/version`, deployment verifier, checklist with rollback, Render auto-deploy off | implemented; never run against a deployment |

## Test results (cloud copy of your working tree, plus these changes)
| Check | Result |
|---|---|
| Backend `pytest` | 1083 passed, 44 skipped (live Supabase/Gemini/database credentials needed), 0 failed. Before changes: 1060 passed, 44 skipped |
| Frontend | type check clean, 32/32 tests, production build passes |
| Browser flows (`e2e/run.py`; database, sign-in, language model faked) | 8/8, no page errors |
| Database rules on local PostgreSQL 16 | pass |
| Dependencies | `pip-audit` (lock file): no known vulnerabilities; `npm audit`: 0 |
| Secret scan | 8 findings, all an old test password in two old commits; none in the changes |
| Built frontend | no server key pattern found |

Tests use synthetic data and fakes. They show the software behaves as written, not that it is clinically right.

## Models
None trained in this sprint: dataset sites were blocked from the build machine and there is no project patient data.
Dataset files were not downloaded or validated; licences and published counts were checked on publisher pages
(`DATA_READINESS.md`). The two demo models that already existed, their metrics (not reproduced here) and every model
not trained with what it needs are in `MODEL_CARDS.md`. Note the demo classifier's specificity of about 0.44.

## The 14 workflows
Checked offline only, with fakes. None was run against live services.
| Workflow | Covered by |
|---|---|
| 1 Registration | backend tests (`test_security`); no browser flow |
| 2-5 Upload, OCR, human review, saving | `test_report_intake`, browser flow `report` |
| 6 Symptom assessment | `test_workflow_routes`, browser `assessment` |
| 7 Risk | `test_risk_agent_models`, browser `risk` |
| 8 Model inference | synthetic-model tests and the two demo models; no patient model exists |
| 9 Medication checks | `test_medication_checks`, `test_ddi` |
| 10 Monitoring | `test_monitoring`, browser `monitoring` |
| 11 Chat and citations | `test_chat_assistant`; browser `chat` covers only the model-unreachable path |
| 12 Caregiver permissions | `test_caregivers`, database rules, browser `caregiver` |
| 13 Audit logging | `test_caregivers`, database rules; not a full audit of every action |
| 14 Workflow history | `test_workflow_routes`, `test_seven_agents_e2e` |

## Not implemented
* No screen for model status (`/api/v1/model-health` is API only) or for research models.
* Interaction and contraindication rules were not widened: none were invented.

## What only you (or another person) can do
| Blocker | Needs | Next action |
|---|---|---|
| Old test password public in Git history | account owner | `SECURITY_ACTIONS.md` section 1, today |
| Supabase and Gemini keys not rotated; old key types are being retired | account owner | `SECURITY_ACTIONS.md` sections 2-3 |
| Migrations not applied | account owner | `DEPLOYMENT_CHECKLIST.md` A |
| No live tests | your credentials | `smoke_deployed.py`, `verify_deployment.py`, `check_schema.py` |
| No trained models | data | download the UCI files (`DATA_READINESS.md`); collect consented, labelled data for app features |
| Rules unreviewed | clinician, pharmacist | give them `docs/review/` |
| Not validated | study, ethics and regulatory approval | `CLINICAL_VALIDATION_PLAN.md` |

## Other documents
`SECURITY_ACTIONS.md`, `DEPLOYMENT_CHECKLIST.md`, `MODEL_CARDS.md`, `SIGNAL_FEATURES.md`,
`CLINICAL_VALIDATION_PLAN.md`, `review/`.

## Files changed on 2026-12-12 in this sprint
Modified:
- .gitignore
- backend/app/agents/diagnostic.py
- backend/app/agents/risk.py
- backend/app/ai/gemini_service.py
- backend/app/api/routes/auth.py
- backend/app/api/routes/caregivers.py
- backend/app/api/routes/research_models.py
- backend/app/api/routes/workflows.py
- backend/app/core/config.py
- backend/app/main.py
- backend/app/rag/knowledge_retriever.py
- backend/app/services/chat_assistant.py
- backend/app/services/notification_dispatch.py
- backend/app/services/notification_service.py
- backend/app/services/symptom_extraction.py
- backend/app/services/trajectory_models.py
- backend/ml/training/labelled.py
- backend/scripts/expected_schema.json
- backend/scripts/migration_phase8_caregivers.sql
- backend/scripts/rls_checks_caregivers.sql
- backend/tests/test_caregivers.py
- docs/COMPLETION_REPORT.md
- docs/DATABASE.md
- docs/DATA_READINESS.md
- docs/DEPLOYMENT.md
- docs/IMPLEMENTATION_LEDGER.md
- frontend/app/caregiver/page.tsx
- frontend/components/CaregiverManager.tsx
- frontend/lib/api.ts
- frontend/next.config.js
- render.yaml

Created:
- backend/ml/drift.py
- backend/ml/training/response.py
- backend/scripts/build_review_packages.py
- backend/scripts/expected_routes.json
- backend/scripts/verify_deployment.py
- backend/tests/test_deployment_and_security.py
- backend/tests/test_response_and_drift.py
- backend/tests/test_review_packages.py
- docs/CLINICAL_VALIDATION_PLAN.md
- docs/DEPLOYMENT_CHECKLIST.md
- docs/MODEL_CARDS.md
- docs/SECURITY_ACTIONS.md
- docs/SIGNAL_FEATURES.md
- docs/review/CLINICIAN_REVIEW.md
- docs/review/PHARMACIST_REVIEW.md
- docs/review/clinician_decisions.csv
- docs/review/pharmacist_decisions.csv
