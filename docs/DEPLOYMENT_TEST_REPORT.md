# Deployment test report

Date: 2026-12-20. Branch `deploy/prep-2026-12-20` (from `expo/ready-2026-12-23` at `4858dfe`). Workspace: Linux cloud sandbox,
2 CPUs, no GPU, no Docker, no Windows. **No live service (Netlify, Render, Supabase, Gemini) was contacted.**
"PASS" means the command was run in this workspace and succeeded. Anything else is said plainly.

## Results

| # | Area | Result | What was run |
|---|---|---|---|
| 1 | Backend unit and integration suite | **PASS** | `pytest tests`: **1418 passed, 0 failed, 47 skipped** (8 min). The skips need things this workspace lacks: live Supabase credentials, PyTorch, a few optional tools. |
| 2 | Real database rules (PostgREST + Postgres) | **PASS** | Included in 1: `tests/local_db` (patient/clinician/caregiver isolation, consent, export, approval, migration re-run and rollback, 28 direct-insert refusals, update and delete refusals). |
| 3 | RLS SQL checks on a throw-away Postgres | **PASS** | `scripts/verify_rls.sh`: "RLS CHECKS PASSED". **Negative control:** without phase 12 the new check fails ("direct write was allowed"), with it passes. This proves the hole was real and is closed. |
| 4 | Assessment integrity | **PASS** | Assessment through the API saves a result and agent log with the lock-down applied; a patient's direct write of a result or a log row is refused; another patient's record is not reachable through the API (`test_server_controlled.py`). |
| 5 | Auth and clinician authorization | **PASS** (local) | Included in 1 and 2: anonymous refused, wrong-issuer and expired tokens refused, clinician only sees own patients, patient cannot approve actions. Against a **live** Supabase project: **NOT TESTED**. |
| 6 | Production start-up guard | **PASS** | 27 tests in `test_deployment_hardening.py`; by hand: production start with placeholder values answered `/health` 200, `/ready` 503 (cannot reach a fake Supabase, as intended), `/version` 200, anonymous patient list 401; wildcard CORS refused at start with the variable named. |
| 7 | CORS | **PASS** (local) | Listed origin gets the header, another origin does not; narrow preview pattern accepted, loose patterns refused. |
| 8 | Rate limiting, upload limits, report intake | **PASS** (local) | Existing suites `test_ratelimit.py`, `test_integrations_hardening.py`, `test_report_intake.py` inside 1. In-memory limiter only; Redis path not run against a real Redis. |
| 9 | Gemini failure handling | **PASS** (mocked) | `test_gemini_integration_mocked.py`, `test_seven_agents_e2e.py`, and the browser run with the language model switched off. A real Gemini call: **NOT TESTED**. |
| 10 | Agent pipeline | **PASS** (local) | `test_seven_agents_e2e.py`; per-agent timeouts, failure degrade, heuristic labelling covered in 1. |
| 11 | Frontend type check and unit tests | **PASS** | `npm run typecheck` clean; `npm test` 90 passed. |
| 12 | Frontend production build with the Netlify guard | **PASS** | `NETLIFY=true` with an https API address: build succeeds. With `http://localhost:8000/api/v1`: build refuses with a clear message. Seven guard cases checked by hand earlier. Bundle contains the chosen API host and no localhost API address. |
| 13 | Browser workflows with the security policy on | **PASS** | `e2e/run.py` against a production build with the policy on and the locked-down local database: **40 of 40 checks passed, 0 page errors, 0 blocked requests** (sign-in, register, assessment, report upload, voice, motion upload, chat, alerts, approvals, caregiver, export, consent, password reset/change). |
| 14 | Expo demo unaffected | **PASS** for web tests, build, start, walkthrough; see note | `demo/validate.py` offline: web unit tests, type check, demo start (twice), browser walkthrough (9 steps), 10 repeated assessments, sign-in, per-patient isolation: all PASS. Its own backend-test step reported 12 failures at that time; they were **my edits to two files landing during the run (2) and git commit signing not being switched off in that environment (10 secret-scanner tests)**. All 12 pass when re-run (46 passed), and test 1 later passed in full. The demo was **not** re-run end to end after that last fix. |
| 15 | Dependency vulnerabilities | **PASS** | `pip-audit` on 89 pinned packages and `npm audit --omit=dev`: no known vulnerabilities (2026-12-20). |
| 16 | Secrets in the change | **PASS** | `scripts/scan_secrets.py`: only the 8 old findings in history (the known shared test password); a pattern search over the whole diff and all new files found only a test's regular expression. |
| 17 | Docker image build and container run | **NOT TESTED** | No Docker in this workspace. The start command was run directly instead (row 6). |
| 18 | Netlify build and deploy | **NOT TESTED** | |
| 19 | Render deploy, memory under load | **NOT TESTED** | Import alone peaks at about 222 MB. |
| 20 | Live Supabase (RLS on the real project, email confirmation, redirect URLs, SMTP) | **NOT TESTED / NEEDS APPROVAL** | Live tests are skipped without credentials, and no credentials were used. |
| 21 | Live Gemini | **NOT TESTED** | |
| 22 | Windows | **NOT TESTED** | |
| 23 | Deployed-site CORS and sign-in over the internet | **NOT TESTED** | `verify_deployment.py` and `smoke_deployed.py` are ready for the day. |

## Failures found along the way (and fixed)

* Three tests failed after the new migration: two expected a patient's direct write to succeed (now refused on purpose,
  tests updated), one flagged "revoke ... truncate" as destructive (checker corrected to ignore `GRANT/REVOKE ... TRUNCATE ON`).
* The phase 12 rollback script failed when run on its own; made repeatable, then tested.
* The read-only schema comparison (`check_schema.py`) did not know phase 12 and would have called a correctly migrated
  database "partly applied"; fixed and covered by a new test.
* New finding while running the migrations: re-running phase 9 alone re-opens patient writes; documented, and phase 12 is repeatable.

## Not claimed
No clinical accuracy, no live integration, no Docker, Netlify, Render, Windows or real-Gemini result.
