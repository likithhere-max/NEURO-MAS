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
