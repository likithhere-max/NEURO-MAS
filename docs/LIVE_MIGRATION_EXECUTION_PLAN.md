# Live migration execution plan: `neuro-mas` (Supabase), `neuro-mas-api` (Render), `nuromass` (Netlify)

**Status: PREPARED, NOT EXECUTED.** No SQL has run against the live project; the only queries there were read-only, on 2026-12-20. Nothing has been pushed or deployed.
Everything below was rehearsed on a **schema-only copy of the live project**, rebuilt from that read-only inspection with fictional rows. It was not rehearsed on a real Supabase project. Step T below closes that gap.

## 1. The sequence, checked against the actual files
All files are in `backend/scripts/` on branch `deploy/prep-2026-12-20`.

| # | Step | File (verified to exist) | Needs | Provides |
|---|---|---|---|---|
| 1 | Verified backup | `docs/PRODUCTION_BACKUP_RUNBOOK.md` | n/a | a restore point |
| 2 | Alignment | `migration_live_baseline_alignment.sql` | live schema as read on 2026-12-20 | `can_access()`, `is_treating_clinician()`, baseline-named rules; closes the profile-role hole |
| 3 | Consent columns | `migration_phase2_privacy.sql` | `patients` | `external_ai_consent*` columns |
| 4 | Idempotency + atomic save | `migration_phase2_persistence.sql` | `workflows` and child tables | `workflows.idempotency_key` + unique index, `persist_workflow_atomic()` |
| 5 | Notification outbox | `migration_phase2_notifications.sql` | none | table `notifications` (server only) |
| 6 | Medication history | `migration_phase7_history.sql` | `can_access()` (step 2) | medication dates; update/delete rules on 4 record tables |
| 7 | Caregivers | `migration_phase8_caregivers.sql` | `can_access()`, `audit_events.workflow_id` nullable (step 2) | `caregiver_links`, `emergency_contacts`, `owns_patient()`, caregiver functions |
| 8 | Performance | `migration_phase10_performance.sql` | tables only | 12 indexes; the same read rule in a faster form |
| 9 | **Deploy the new backend** | Render, branch `deploy/prep-2026-12-20` | steps 2-8 | writes results with its own key |
| 10 | Access hardening | `migration_phase9_access_hardening.sql` | steps 2, 6; new backend live | guard on `patients.user_id/clinician_id`, actor stamping, tighter inserts and deletes |
| 11 | Server-controlled results | `migration_phase12_server_controlled_results.sql` | steps 2, 4, 10 | no direct writes to the 7 result tables; clinician-only approve/acknowledge |

**Verdict: the sequence is correct.** Three notes:
- **Phases 9 and 10 run in reverse number order on purpose.** Phase 10 only touches read rules and indexes, while phase 9 must wait for the new backend. The rehearsal ran both orders and both are fine.
- **Phase 12 must follow phase 9 in the same sitting.** Phase 9 re-creates two insert rules that phase 12 then removes. Never run phase 9 alone afterwards.
- **The file `migration_symptom_assessments_chat_messages.sql` is already applied on live (14/14) and is not in the package.**

**Change since the earlier plan:** the alignment no longer creates `workflows_update`, `agent_event_log_delete` or `actions_delete`. The live project never had them, the new backend doesn't need them, and between stage 1 and stage 2 they would have let a signed-in user change or remove assessment rows. Stage 1 now never widens write access to the assessment tables, and the package checks this before it commits.

## 2. The execution package (`backend/scripts/live_package/`)
It is generated from the files above by `build_live_package.py`. The test `tests/test_live_package.py` fails if the package and its sources ever drift apart.

| File | Kind | Contents |
|---|---|---|
| `00_preflight_readonly.sql` | read-only | counts, stage, rules, write rights, Storage, `persist_state` values, busy sessions |
| `10_stage1_alignment_additive.sql` | **one transaction** | steps 2-8 |
| `20_stage2_lockdown.sql` | **one transaction** | steps 10-11 |
| `30_postcheck_readonly.sql` | read-only | same as 00, run after each stage |
| `40_security_probes_rollback_only.sql` | always rolled back | 22 probes (`SQL_SECURITY_VALIDATION.md`) |
| `80_rollback_stage2.sql` | one transaction | back to the exact state after stage 1 |
| `90_rollback_stage1.sql` | one transaction | back to the live rules as read on 2026-12-20 |

Every stage and rollback file does the following:
- **It stops before changing anything** if the project has a policy the package doesn't know, which would mean someone changed live since the inspection.
- It refuses to run out of order: stage 2 before stage 1, or rollback 1 while stage 2 is in place.
- It sets `lock_timeout = 5s` and `statement_timeout = 120s`, so a busy table makes it give up instead of queueing behind other work.
- It counts every row of the 16 original tables before and after, and **aborts if any count changed**.
- It checks its own result (functions, columns, rules and rights) before `COMMIT`.

A failure anywhere rolls back the whole file. The files are plain SQL and work both in the dashboard SQL editor and with `psql -v ON_ERROR_STOP=1 -f <file>`.

## 3. Review of every migration
"Locks" refers to the brief exclusive lock that changing a rule or column takes on a table. The tables are tens of rows, so each lock lasts milliseconds, and the 5 s limit turns a busy table into a clean abort.

| Migration | What changes | Tables / rules / functions | Lock & downtime risk | Existing rows | Idempotent | Rollback |
|---|---|---|---|---|---|---|
| Alignment | Two helper functions. 30 legacy rules are replaced by name with equivalent ones covering the same people. Profile UPDATE and clinician-profile INSERT by users are removed. A clinician-created patient now needs a clinician profile. Patients' updates to approval-gated actions and to alerts are removed. `medications.created_at` and `observations.created_at` are added; `audit_events.workflow_id` becomes nullable. | profiles, patients, the 11 clinical tables; `can_access`, `is_treating_clinician` | brief lock on 13 tables; columns added with a fast default (no rewrite) | kept; new timestamps get the migration time | yes | `90_` (verbatim legacy rules) |
| phase2 privacy | 3 columns, default false/null | patients | fast add | kept | `if not exists` | kept (harmless) |
| phase2 persistence | 1 column, partial unique index (existing rows are NULL, so no conflict), 1 function | workflows; `persist_workflow_atomic` | index build blocks writes on `workflows` for milliseconds | kept | yes | kept; stage-2 rollback re-grants the function |
| phase2 notifications | new table, RLS on, no rules (server only) | `notifications` | none (new table) | n/a | yes | kept (empty) |
| phase7 history | 2 date columns, a date check, update/delete rules | medications, allergies, conditions, metric_readings | the check scans `medications` (a few rows) | kept | drop-then-create | `90_` drops the rules, keeps the columns |
| phase8 caregivers | 2 tables, their rules, audit triggers, 5 functions | `caregiver_links`, `emergency_contacts`; `owns_patient`, `caregiver_*` | none on existing tables | n/a | drop-then-create | kept (tables and data) |
| phase10 performance | 12 indexes; same read rule, evaluated once per query | 11 clinical tables, patients | index builds: milliseconds | kept | yes | `90_` includes `rollback_phase10_performance` |
| phase9 hardening | guard trigger on patients, actor/created_by stamping (new nullable columns), tighter inserts on actions/alerts, delete only by the treating clinician or the author | patients, audit_events, 4 record tables, actions, alerts; 3 functions | brief locks | kept; new columns NULL for old rows | yes | `80_` |
| phase12 server-controlled | all write rules on 7 result tables removed; insert/delete/truncate revoked from anon and authenticated; clinician-only approve/acknowledge rules; save function locked to the server | workflows, agent_event_log, audit_events, symptom_assessments, chat_messages, actions, alerts | brief locks; **an old backend would be broken** (see section 4) | kept | yes | `80_` (to the stage-1 state, not to the repository baseline) |

None of the files drops a table or column or deletes a row; a test checks this.

## 4. Rehearsal results (local copy of the live schema, fictional data)
**Package (`rehearse_package.py`): 18 of 18 checks pass.**
- pre-flight is read-only and reports "not migrated";
- stage 2 before stage 1 is refused, and rollback 1 is refused before stage 1 and while stage 2 is in place, each changing nothing;
- with another session holding a lock, stage 1 gives up at the 5 s limit and changes nothing;
- stage 1 and stage 2 each apply, and running either again changes nothing;
- rollback 1 restores the 35 live rules exactly on the 16 original tables, and stage 1 re-applies to the identical state;
- rollback 2 restores the stage-1 rules exactly, and stage 2 re-applies to the identical state;
- every row is kept through all of this;
- an unknown policy on the project stops stage 1 before it changes anything.

**Applications against each database state (`compat.py`), with the real old backend (`329b31c`, currently on Render) and the new one:**

| flow | old backend, today | old, after stage 1 | new, after stage 1 | new, after stage 2 | old, after stage 2 |
|---|---|---|---|---|---|
| sign-in (patient, clinician) | ok | ok | ok | ok | ok |
| sign-up | 202 | 202 | 202 | 202 | 202 |
| patient / clinician create a record | 200 / 200 | 200 / 200 | 200 / 200 | 200 / 200 | 200 / 200 |
| assessment (9 agents logged) | 200, stored as `persisting` | 200, `persisting` | 200, `complete` | 200, `complete` | **500** |
| read assessment | 200 | 200 | 200 | 200 | n/a |
| chat | 200 | 200 | 200 | 200 | **500** |
| add medication | 200 | 200 | 200 | 200 | 200 |
| clinician approves an action | 200 | 200 | 200 | 200 | 200 |
| clinician acknowledges an alert | 200 | 200 | 200 | 200 | 200 |
| an old `persisting` run still opens | 200 | 200 | 200 | 200 | 200 |

What the table shows:
- **Stage 1 causes no outage:** the old backend behaves the same before and after it.
- **Running stage 2 while the old backend is live breaks assessments and chat.** That is why step 9 comes first.
- **Probes:** 13 holes on the live copy today, 10 after stage 1, 0 after stage 2. Clinician access and server writes work at every stage (`SQL_SECURITY_VALIDATION.md`).

**Data finding:** the old backend saves each assessment as `persisting` and then tries to mark it `complete`. The live project has no rule that lets it make that change, so existing live assessments are most likely all still marked `persisting`. They display normally in the new backend; only an exact retry of the same run would treat them as unfinished. The pre-flight shows the real numbers (`workflow_persist_states`). Nothing in this package changes them.

## 5. Execution, step by step (each ⛔ is your approval)
**T. Dress rehearsal on a real Supabase project (strongly recommended).** Restore the backup into a test project (`PRODUCTION_BACKUP_RUNBOOK.md`, step 3). Then run there: 00, 40 (expect FAILs), 10, 30, 20, 30, 40 (expect 22 PASS), 80, 90, 10, 20. Every file must behave as in the local rehearsal. This is the only test on real Supabase before live.

1. ⛔ **Backup verified** (runbook "Done when").
2. **Before any push:** in Render, turn off Auto Sync on blueprint `nuromassbend` and Auto-Deploy on `neuro-mas-api`. In Netlify, decide how the site is published (`DEPLOYMENT_GO_LIVE_CHECKLIST.md`, sections B and D). ⛔ These are settings changes.
3. Run `00_preflight_readonly.sql` on live and save the output. Continue only if `unknown_policies` is `[]`, `stage` is `not migrated`, `other_sessions_in_transaction` is 0 and `longest_running_query_seconds` is low.
4. ⛔ Optional: run `40_security_probes_rollback_only.sql` on live with your three fictional accounts, which records the "before" state. It keeps nothing.
5. ⛔ **Run `10_stage1_alignment_additive.sql` on live.** Expect "Success". On an error, nothing was kept: read the message and stop.
6. Run `30_postcheck_readonly.sql`. Expect `stage` = `stage 1 applied` and the same `row_counts` as in step 3.
7. ⛔ Push branch `deploy/prep-2026-12-20` to GitHub.
8. ⛔ Set the Render variables and switch the branch, then **Manual Deploy** (checklist section B). Check `/health`, `/ready` and `/version` (which must show the new commit), then run `verify_deployment.py`. Keep this gap short: until step 10, the 10 remaining holes are still open, as they are today.
9. Smoke test with fictional accounts: sign in, run an assessment, chat.
10. ⛔ **Run `20_stage2_lockdown.sql`** straight after a passing step 9.
11. Run `30_postcheck_readonly.sql`: `stage 2 applied`, the only write rules are `actions_update_clinician` and `alerts_update_clinician`, `signed_in_write_rights` lists only UPDATE on actions and alerts, and the counts are unchanged.
12. ⛔ Run `40_` again; expect **22 passed, 0 failed**.
13. ⛔ Netlify deploy (checklist section D), then run `live_validation.py` with your fictional accounts.

## 6. Downtime summary
| Step | Expected interruption |
|---|---|
| Stage 1 | none measured; under a second of table locks; aborts cleanly if a table is busy |
| Render deploy | Render normally starts the new version and switches over once `/health` passes (not verified for this free service). If the Docker build fails, the old version stays live. A sleeping free instance takes 30-60 s to wake. |
| Stage 2 | none with the new backend; **assessments and chat break if the old backend is still live** |
| Netlify deploy | atomic switch; the previous deploy stays available to republish |
| Docker image | **never built in this environment.** The first build happens on Render; read its log. |
