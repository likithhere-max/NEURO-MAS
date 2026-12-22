# DATABASE_MIGRATION_RUNBOOK.md: production Supabase `neuro-mas` (ref `cnopzywbjkhkcgqyunpu`)

Every step marked ⛔ needs your explicit approval. Nothing here has been run on production.
The detailed plan, with each migration's review, is `LIVE_MIGRATION_EXECUTION_PLAN.md`. This runbook is the short operational version with the latest evidence.

## 0. What is validated, and how far
| Item | Status | Evidence |
|---|---|---|
| Order of the 9 migration files (baseline alignment, phase 2 privacy, persistence, notifications, phase 7, 8, 10 into Stage 1; phase 9 and phase 12 into Stage 2) | Verified against the files | `LIVE_MIGRATION_EXECUTION_PLAN.md` §1; `build_live_package.py --check` OK |
| Stage 1 and Stage 2 on a **real Supabase** project with the production-shaped schema and fictional data | **PASS** (2026-12-20) | Guards passed; probes 13 → 10 → 0 failures; every original row unchanged (`docs/evidence/real_supabase_rehearsal_2026-12-20/`) |
| Rollback 2 and Rollback 1, then re-applying Stage 1 and 2 | **PASS on real Supabase** (2026-12-22): 10 → 13 → 10 → 0 failures; every original row identical after rollback and after re-apply | `probe_reports.txt` [5] to [9] |
| Idempotency | re-applying both stages after a full rollback works on real Supabase | `probe_reports.txt` [7], [8] |
| `match_knowledge_chunks` | Exists on production (advisor), **definition never captured**; not touched by any stage | §1 below |
| Backup of production | **Not taken** | §2 |

Production differs from the test project in two ways that matter. Its real column defaults were never captured, and it has a function the test project lacks. Running `00_preflight_readonly.sql` first is therefore mandatory: Stage 1's drift guard stops if production has an unknown policy.

## 1. Read-only captures (⛔ approval: these read production)
1. `backend/scripts/live_package/00_preflight_readonly.sql`: SQL Editor; save the result as `preflight-before.json`.
2. `backend/scripts/backup_rehearsal/production_function_capture_READONLY.sql`: definition, grants and dependencies of `match_knowledge_chunks`; save as `functions-before.json`.
3. Test accounts (security finding C2), read-only:
```sql
select u.email, u.banned_until is not null as banned, u.last_sign_in_at::date as last_sign_in, p.role
from auth.users u left join public.profiles p on p.id = u.id
where u.email in ('apitest@example.com','neuromas.test.user@example.com','neuromas.test.user2@example.com');
```
If any row comes back: delete those users in Authentication > Users (⛔), then re-run the query and expect 0 rows.

## 2. Backup (⛔ you run it; release gate)
Follow `PRODUCTION_BACKUP_RUNBOOK.md`, route A (Supabase CLI) or route B (`pg_dump`). First rehearse on the TEST project with `backend/scripts/backup_rehearsal/run_cli_backup.ps1` (`WINDOWS_TEST_PROJECT_RUN_INSTRUCTIONS.md`). Its expectations were updated on 2026-12-21 to the test project's current Stage 2 state (19 tables, 37 policies).
**Do not run Stage 1 until** the production dump exists, its checksums are recorded, `data.sql` has COPY blocks for `auth.users`, `auth.identities` and every public table, and `schema.sql` contains `match_knowledge_chunks`.

## 3. Stage 1 (⛔) before the backend deploy
- File: `backend/scripts/live_package/10_stage1_alignment_additive.sql`, whole file, one run. It is one transaction: either everything or nothing.
- Expected: no error. Then `30_postcheck_readonly.sql`, and the probes file with three fictional account ids filled in. Expect **10 failures** (P01, P04, P05, P08, P09, P10, P11, P13, P19, P22). That is the correct intermediate state; the old backend still works.
- Any `STAGE 1: STOPPED ...` message means nothing changed. Stop and send the message.

## 4. Deploy the new backend (`PRODUCTION_DEPLOYMENT_RUNBOOK.md` §3)

## 5. Stage 2 (⛔) straight after the new backend is healthy
- File: `20_stage2_lockdown.sql`, whole file. Then postcheck and probes: **expect 22/22**.
- Do not run Stage 2 while the OLD backend serves traffic: it would return errors on assessments and chat (compatibility matrix, `LIVE_MIGRATION_EXECUTION_PLAN.md`).

## 6. Rollback
`ROLLBACK_RUNBOOK.md`.

## 7. Afterwards (low priority)
- Set `search_path` on `match_knowledge_chunks`, only after its definition is captured (`alter function public.match_knowledge_chunks(vector, integer) set search_path = public, extensions;`, adjusted to the real signature and extension schema). ⛔
- Old workflows left in `persisting` by the October backend: the new backend's idempotent replay handles new ones; old rows stay visible with that state. Leave them, or repair them one-off after review.
