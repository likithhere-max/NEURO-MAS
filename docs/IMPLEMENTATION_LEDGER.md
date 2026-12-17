# NEURO-MAS implementation ledger (last updated 2026-12-12)

Branch: `build/complete-system` (built on `phase2/advanced-ml-hardening` @ 329b31c).

## Milestone: final acceptance sprint (2026-12-12)
Deployment: **BLOCKED — PRE-DEPLOYMENT ACCEPTANCE NOT YET COMPLETE**. Backend 1083 passed, 44 skipped; frontend 32/32 and
build; browser 8/8; local database rules pass. Details: `COMPLETION_REPORT.md`.

| Task | Status |
|---|---|
| Caregiver minimum-necessary alerts | TESTED (migration not applied) |
| Drift, medication-response builder, model health | TESTED on synthetic data |
| Real-data model training | AWAITING REAL DATA |
| Clinician and pharmacist review | AWAITING HUMAN REVIEW |
| Clinical validation | AWAITING CLINICAL VALIDATION |
| Log, CORS and header hardening; deployment verifier | TESTED |
| Password change, key rotation, live tests, migrations | AWAITING CREDENTIALS (owner) |
| Model status screen | NOT IMPLEMENTED |

## Test results at this point
* Backend: 1060 passed, 44 skipped. Frontend: typecheck clean, 32/32 tests, build passes.
* Browser click-through (`e2e/run.py`, database/sign-in/language model faked): 8/8. `scripts/verify_rls.sh` passes.

## Milestone: security and dependency pass (commit 9aca567)
| Check | Result |
|---|---|
| Secret scan, all 63 commits (`backend/scripts/scan_secrets.py`) | 8 findings, all one old test password in `backend/scripts/test_*.py` (commits 9ae34605, e7a10307; already on GitHub). No API keys, tokens or private keys found. Not in the current files |
| Python lock file | `pip-audit`: 9 vulnerabilities before, none after; full backend suite run from a clean environment built from the lock file (991 passed, 26 skipped) |
| Frontend | Next 16.5.1, Vitest 5: `npm audit` 0 vulnerabilities, typecheck clean, 30/30 tests, build passes, browser click-through (fakes) passes, smoke 8/8 |
| CI workflow | Installs Tesseract and tries to download UCI 174/189. YAML parses; not yet run on GitHub |

Git history was not rewritten. Changing the password is the fix.

## Milestone: live checks without credentials
| Check | Result |
|---|---|
| `https://neuro-mas-api.onrender.com/health` | 200 `{"status":"ok"}` |
| Live route list (`/openapi.json`) | OLD build: no report, monitoring, motor, cohort or streaming routes |
| openFDA label API (from a browser) | selegiline query returns 5 labels; the one used names meperidine under drug interactions; unknown drug returns 404. The app code, given that label text, reports selegiline + meperidine and nothing for selegiline + levodopa. The deployed server's own call is not yet verified |

## Milestone: Agents 1-4 gaps from the completion prompt
The prompt file received stops inside the Treatment Agent section, so later sections are not covered here.
Evidence: full backend suite 1003 passed / 26 skipped; frontend typecheck, 30/30 tests, build; browser click-through (fakes) passes.

| Agent | Added | Tests |
|---|---|---|
| Treatment | Duplicate therapy; 10 drug-vs-condition rules, each citing an FDA label read on 2026-12-12; some Indian brand names; openFDA checks contraindications, boxed warnings and class names | `tests/test_medication_checks.py` |
| Data collection | Allergies and history saved; patient-name mismatch warning; "already recorded" flag; missing-field list | `tests/test_report_intake.py` |
| Diagnosis | `ml/training/diagnosis.py`: calibrated multi-label training, abstention, per-symptom explanation; optional serving (`DIAGNOSIS_MODEL_PATH`, real data only); questions to ask | `tests/test_diagnosis_training.py` (SYNTHETIC) |
| Monitoring | Overdue-reading flag; clinical importance shown only with a clinician-approved threshold | `tests/test_monitoring.py` |

(Gaps listed here earlier for dose checking and medication history are addressed in the next milestone.)

## Milestone: final implementation continuation (2026-12-12)
Evidence: full backend suite (above); frontend typecheck, 30/30, production build; browser click-through (fakes) six
screens pass; `scripts/verify_rls.sh` passes with the new migration on local PostgreSQL.

| Area | Added | Test |
|---|---|---|
| Data collection | Confirmed history lines add the condition; save is refused until a name/age/sex mismatch is confirmed; same results from another file need confirmation; values already on file are not counted twice; read confidence and method kept | `tests/test_history_and_dose.py`, `tests/test_report_intake.py` |
| Treatment | Start/stop dates and history (API + Profile tab); spelling suggestions (never substituted); 4 more label rules; dose check against a reference you supply (`DOSE_REFERENCE_PATH`; none shipped); each check reports found / nothing found / unknown | `tests/test_history_and_dose.py` |
| Database | `scripts/migration_phase7_history.sql`: date columns, medication update policy, delete policies (NOT yet applied to live Supabase) | `scripts/rls_checks.sql` |
| Diagnosis | Adapters for UCI 174, 470, DARWIN, PhysioNet gait; files not matching published counts are refused | `tests/test_dataset_adapters.py` (SYNTHETIC files) |
| Monitoring | Forecast back-test against "no change"; test on later subjects; optional risk/deterioration models (`RISK_MODEL_PATH`, `DETERIORATION_MODEL_PATH`), real data only | `tests/test_trajectory_models.py` (SYNTHETIC) |
| All seven agents | One patient through report, assessment, notifier (real SMTP to a local test server), monitoring and chat; one agent crashing and mail server down | `tests/test_seven_agents_e2e.py` |

One older property test now draws inputs with 3 decimals: values such as 3e-11 beside 0 failed on floating-point
rounding. The pass tolerance is unchanged.

Live check 2026-12-12: the Render backend answers but still serves the OLD route list.

## Milestone: remaining-gaps sprint (2026-12-12, after ab0b6e1)
| Area | Main files | Tests |
|---|---|---|
| Risk models in the Risk Agent | `agents/risk.py`, `services/trajectory_models.py` | `test_risk_agent_models.py` |
| Modality-specific models | `ml/training/modalities.py`, `services/research_models.py` | `test_research_models.py` |
| Caregivers | `migration_phase8_caregivers.sql`, `api/routes/caregivers.py`, `/caregiver` page | `test_caregivers.py`, `rls_checks_caregivers.sql` |
| Database comparison | `scripts/check_schema.py`, `db_introspect.sql` | `test_schema_check.py`, `test_live_database.py` |
| Medication data | `services/medication_files.py`, `dose_check.py` | `test_medication_files.py` |
| Data readiness and registry | `ml/readiness.py`, `ml/registry.py` | `test_readiness_and_registry.py` |
| Database outage handling | `app/main.py` | `test_database_outage.py` |

Full results and per-requirement status: `docs/COMPLETION_REPORT.md`.

## Built and tested locally
| Item | Where |
|---|---|
| Report upload, local OCR/PDF extraction, review, save values, medicines, symptoms, allergies and history | `services/report_*.py`, `api/routes/reports.py`, Reports tab |
| Live agent progress (Server-Sent Events) | `core/progress.py`, `POST /workflows/symptom-assessment/{id}/stream` |
| Forecast, Isolation Forest, before/after medication analysis | `ml/monitoring.py`, Longitudinal tab |
| Tremor, gait, voice, spiral (handwriting) measurements | `ml/signals.py`, Motor & Voice tab |
| Patient grouping (K-Means, abstains when unclear) | `ml/clustering.py`, /cohort |
| Interaction check with openFDA labels (off unless `OPENFDA_ENABLED`) | `services/openfda.py` |
| Email delivery, tested against a local SMTP server | `services/notification_dispatch.py` |
| Chat citations from stored sources; invented links removed; retrieval check (16 hand-written questions, recall@2 >= 0.9) | `services/chat_assistant.py` |
| Training pipeline for labelled risk / deterioration / response data | `ml/training/labelled.py` |
| Reconstructed base schema + row-level security | `scripts/schema_reconstructed.sql` |

## NOT done, and why
| Item | Blocker |
|---|---|
| Validate / improve the two UCI models on real data | Dataset files not retrievable from the build workspace. Download UCI 174 and 189, then run the commands in `docs/phase6/FINAL_READINESS_REPORT.md` section 8 |
| A trained risk / deterioration / response model | No labelled patient dataset. The pipeline is tested on SYNTHETIC data only |
| Trained ML diagnosis | The diagnosis agent ranks a curated knowledge base (semantic search with lexical fallback). It is not a trained diagnostic classifier |
| Live Supabase persistence and RLS | No credentials here. The schema is rebuilt from code, not compared with the live database |
| Live Gemini behaviour | No key here |
| openFDA called by the deployed server | New code is not deployed yet |
| Real email to a real inbox | Needs SMTP credentials |
| Docker image build | Docker Hub not reachable from the workspace; Render builds it on deploy |
| Frontend deployment (Netlify) | Not deployed; the dashboard shows a sign-in page |
| Push to GitHub | Refused: the Claude GitHub App has no access to the repository |
| Backend redeploy | Needs the push; the Render dashboard shows a sign-in page |
| Key rotation | Only the account owner can create and revoke keys |
| Clinical validation of any output | Needs clinicians and a study |

## Known limits
* Voice/tremor/gait/spiral numbers are uncalibrated research measurements.
* Only history lines that name a condition in the 16-condition knowledge base reach the condition list.
* Public dataset models need inputs in their own format, which the app does not record. UCI 174 has too few healthy
  subjects to train a served model.
* openFDA class-name matching covers only a few classes; many Indian brand names are not found. Silence never means safe.
* Old test-account passwords are in public git history; change them. Rotate the Supabase and Gemini keys.

## Next tasks
1. Rotate the Supabase and Gemini keys and change the old test password.
2. Push, check the GitHub Actions run (including the UCI validation step).
3. Deploy this branch, then run `backend/scripts/smoke_deployed.py` and click through once.
4. Collect or obtain labelled data, then `python -m ml.training.labelled ...`.
