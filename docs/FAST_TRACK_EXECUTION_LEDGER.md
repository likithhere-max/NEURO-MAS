# NeuroCare AI: fast-track execution ledger

Rules in force: no production SQL, no push, no Render or Netlify deploy, no credential rotation, no production settings. All database work below is on the TEST project `neuro-mas-deployment-rehearsal` (`rtzpezgkjzsrsouihkhf`), which holds fictional data only.
Owner/model column: who did it in this session (Opus = the assistant running as Claude Opus; Sonnet = earlier Sonnet sessions whose work is the baseline).

Starting state (inspected 2026-12-20 20:15 IST): branch `deploy/prep-2026-12-20` at `60bb1f4`, clean. Backend suite last known 1343 passed / 47 skipped. Test project in legacy (unmigrated) state.

## Batch 1: critical security and data integrity

| # | Task | Status | Owner | Files | Tests run | Evidence | Remaining |
|---|---|---|---|---|---|---|---|
| 1.1 | Security probes on real Supabase, legacy state | **DONE** | Opus | none | `40_security_probes` (hardened) on test project | 9 pass / 13 fail = today's holes, same set as the local rehearsal | none |
| 1.2 | **Fix false-PASS defect in the security probes** (found by 1.1) | **DONE** | Opus | `backend/scripts/live_package/40_security_probes_rollback_only.sql` | real Supabase before/after; `tests/test_live_package.py` 5/5 | Original probe reported P01 and P19 as PASS on this database although patients and clinicians **can** insert forged results: the insert failed on NOT NULL `workflows.id` (no default), not on security. Fixed: (a) every probe insert supplies its own id; (b) "refused" only counts for SQLSTATE 42501 (RLS or privilege), anything else is INCONCLUSIVE = FAIL; (c) update/delete probes now pass only on "no rows changed/deleted" or "refused", never on an error. Re-run shows P01/P19 correctly as FAIL on the legacy state. | Same probe file is what you would run on production; the old version must not be used. |
| 1.3 | Stage 1 on real Supabase | **DONE** | Opus | none (package unchanged) | Stage 1 file as packaged; all in-transaction guards (drift guard, row counts, objects, no widened writes) passed; probes | 12 pass / 10 fail; role escalation (P12) and alert/action tampering (P06, P07) closed; server writes (P21) still work, so the old backend keeps working | none |
| 1.4 | Stage 2 on real Supabase | **DONE** | Opus | none | Stage 2 file as packaged; all guards passed; probes | **22 / 22 pass**: no forged results, risk logs, alerts, actions, audit entries, assessments or assistant replies; no role escalation; no self-assignment as clinician; persist function server-only | Stage 2 must still follow the new backend deploy on production (compatibility matrix unchanged) |
| 1.5 | Data integrity across Stage 1+2 | **DONE** | Opus | `docs/evidence/real_supabase_rehearsal_2026-12-20/compare.py` | row-by-row comparison with the untouched backup export | 16/16 tables: every original row and value identical; only new columns added | none |
| 1.6 | Rollback 2 then Rollback 1 on real Supabase | **BLOCKED (needs you)** | Opus | none | attempted | The Supabase connector asked for confirmation of the destructive rollback; no answer within its time limit, so nothing ran. Probe afterwards: still 22/22 (stage-2 state, consistent). | Approve the prompt next time, or say so; then Rollback 2, probes (expect 10 fail), Rollback 1, probes (expect 13 fail), re-apply both, probes (expect 22). |
| 1.7 | `match_knowledge_chunks` original definition | **BLOCKED (needs your approval)** | Opus | `backend/scripts/backup_rehearsal/production_function_capture_READONLY.sql` (ready, not run) | syntax-checked on test project | not invented | Approval to run the read-only query on production |
| 1.8 | Real CLI backup, Auth and Storage tests | **BLOCKED (needs you to run)** | Sonnet scripts, hardened in 2A.1 | `backend/scripts/backup_rehearsal/*` | 36/36 synthetic | no network path from the assistant to Supabase DB/Auth/Storage | **Before you run it:** the test project is now in the stage-2 state, so `expected_objects.json` (16 tables, 35 policies) is out of date. I will regenerate it from the live test project with one read-only query first. Do not run `run_cli_backup.ps1` until then, or it will correctly report FAIL. |

Regression after Batch 1: backend suite **1343 passed, 47 skipped, 0 failed** (`.venv`, 6 min 36 s), unchanged from baseline. `build_live_package.py --check` OK.

Test project leftovers created by this batch: schema `rehearsal_tmp` with function `probe()` (no access for anon/authenticated). Drop it at the end of rehearsal: `drop schema rehearsal_tmp cascade;`.

## Batch 2: backend and agent reliability
Not started. Next, in order: (a) `persisting` workflows left by the old backend `329b31c` (known data issue: decide a one-off repair that the new backend's idempotent replay already handles, verify with a test); (b) orchestration failure paths and emergency detection tests already in the suite are green; only add tests where a gap is found.

## Batch 3: frontend and integration
Not started.

## Batch 4: full regression
Not started (backend suite already re-run after Batch 1).

## Batch 5: release-candidate preparation
Not started. Render/Netlify configuration and rollback docs exist from earlier stages; deployment stays blocked until approval.

## 2026-12-21: final pre-deployment audit (Opus)
| # | Task | Status | Files | Tests | Evidence | Remaining |
|---|---|---|---|---|---|---|
| A1 | Git state | DONE | none | — | PC: 0 real changes (690 entries are file-mode/CRLF noise); both copies at `5d7a7fd` | none |
| A2 | Live services read-only | DONE | none | — | Render still `329b31c`, auto-deploy and Auto Sync ON, `FRONTEND_URL` and `SERVER_CONTROLLED_RESULTS` missing; Supabase advisors: 3 warnings | owner settings |
| A3 | Test accounts on production | BLOCKED | none | — | read-only query blocked by auto mode | your approval |
| A4 | API reference pages off in production | DONE | `backend/app/main.py`, `backend/tests/test_deployment_hardening.py` | 2 new tests pass; fail on old code | `SECURITY_AUDIT.md` | none |
| A5 | Backup analyzer expectations for the Stage 2 test project | DONE | `backup_rehearsal/expected_objects.json` | 36/36 self-tests | read-only query: 19 tables, 37 policies | you run the CLI backup |
| A6 | Dependency scans | DONE | none | npm audit, pip-audit | 0 known vulnerabilities | none |
| A7 | Frontend tests, typecheck, build, Netlify guard, secret scan | DONE | none | 90/90; tsc clean; builds | guard refuses a URL without `/api/v1` (checked) | real Netlify deploy |
| A8 | Memory on the free plan | DONE (local) | none | — | about 225 MB peak with all models | in-container measurement |
| A9 | Deliverables | DONE | 9 documents in `docs/` | — | — | — |
| A3 | Test accounts on production (read-only query, approved 2026-12-21 23:54) | DONE | none | — | **all 3 exist, none banned**: apitest (patient, last sign-in 2026-09-09), neuromas.test.user (patient, 2026-08-23), neuromas.test.user2 (no profile, 2026-08-23). Nothing changed. | ⛔ delete or re-password before go-live |
| A10 | Rollback rehearsal on test project | PREPARED, NOT RUN | `docs/evidence/real_supabase_rehearsal_2026-12-20/ROLLBACK_REHEARSAL_PLAN.md` | — | files identical to package | your approval of each Supabase prompt |
| A10 | Rollback rehearsal on real Supabase test project (approved 2026-12-21 23:56) | **DONE, all as expected** | evidence `probe_reports.txt` [5]-[9], two compare files | probes after each step | Rollback 2: 10 fail; Rollback 1: 13 fail (P22 matches the file); data identical; Stage 1 re-applied: 10 fail; Stage 2 re-applied: **22/22**; data identical; helper dropped | none |

## 2026-12-22: operational preparation (no production change)
| # | Task | Status | Files | Tests / checks | Evidence | Remaining |
|---|---|---|---|---|---|---|
| B1 | Patch verification | DONE | — | 18 expected files present; applies cleanly to a fresh checkout of `5d7a7fd` and to the PC's `deploy/prep-2026-12-20` (scratch extract; sha256 `0ec36d51...` before this round's additions) | this ledger | re-check after this round (new files added) |
| B2 | Regression on the patched tree | DONE | — | targeted 58 + 36 passed; package check OK; real-PostgreSQL suite 82/82; full main suite: see B9 | logs | — |
| B3 | Production backup expectations | DONE | `backup_rehearsal/backup_expectations_READONLY.sql`, `make_expectations.py`, fixture, 3 tests | run read-only on the TEST project; generated expectations equal the hand-checked files; requiring an absent function is refused; 39/39 self-tests | fixture `test_project_backup_expectations_2026-12-22.json` | production run (⛔) |
| B4 | Windows CLI backup rehearsal | PREPARED | `WINDOWS_TEST_PROJECT_RUN_INSTRUCTIONS.md` (updated; §4b dress rehearsal) | — | — | you run it |
| B5 | Production backup verification checklist | PREPARED | `PRODUCTION_BACKUP_VERIFICATION_CHECKLIST.md` | — | — | ⛔ |
| B6 | Dashboard safety switches | PREPARED | `DASHBOARD_SAFETY_SWITCHES.md` | wording checked against Render and Netlify docs | — | ⛔ |
| B7 | Supabase Auth hardening checklist | PREPARED | `SUPABASE_AUTH_HARDENING_CHECKLIST.md` | **finding: leaked-password protection is a Pro-plan feature (Supabase docs)**; earlier documents corrected | — | ⛔ |
| B8 | Production account findings preserved | DONE | `docs/evidence/production_findings_2026-12-21.md` | — | 3 of 3 accounts remain, none banned | ⛔ deletion |
| B9 | Full regression on the clean patched tree | DONE | — | main suite **1345 passed, 47 skipped, 0 failed** (10 min 9 s); real-PostgreSQL 82/82 | `/tmp` logs of this session | — |
