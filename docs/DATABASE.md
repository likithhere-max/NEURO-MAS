# Database: check it, then change it safely

Nothing in this project applies SQL to your database by itself.

## 1. Check what your live database has (read only, no password needed)
1. Supabase dashboard -> SQL Editor -> paste all of `backend/scripts/db_introspect.sql` -> Run.
2. Copy the one result cell into a file `backend/live_schema.json` (do not commit it).
3. In `backend`: `python scripts/check_schema.py --live live_schema.json`

It lists each script as applied / partly applied / not applied, then anything missing, different or extra. A policy
that is not in this repository is reported under "different", because it could give someone more access.
`scripts/schema_reconstructed.sql` was rebuilt from the application code, so small differences from your real tables
(names of constraints, extra defaults) are expected: read each line before acting on it.

## 2. Apply a change
1. Take a backup first (Supabase -> Database -> Backups, or `pg_dump`).
2. Try it on a separate test project first.
3. Apply only the scripts reported as not applied, one at a time, in this order:
   `migration_symptom_assessments_chat_messages.sql` (run once only: it fails if repeated),
   `migration_phase2_privacy.sql`, `migration_phase2_persistence.sql`, `migration_phase2_notifications.sql`,
   `migration_phase7_history.sql`, `migration_phase8_caregivers.sql`, `migration_phase9_access_hardening.sql`,
   `migration_phase10_performance.sql`.
4. **Never run `schema_reconstructed.sql` on the live project.** It is for a new or test project.
5. Run step 1 again.

`migration_phase7_history.sql` gives patients and clinicians the right to update medicines and delete some rows.
Read it and agree before running it. No migration drops a table or a column (a test checks this).

## Added 13 December 2026 (neither has been run on a live project)
* `migration_phase9_access_hardening.sql`: a user can no longer create an already approved action or acknowledged
  alert, move a patient record to another account, or delete entries someone else made. Records creator and actor
  ids, and adds `observations.workflow_id` if missing. Safe to repeat.
  Undo: `rollback_phase9_access_hardening.sql` (reopens those holes; keeps the new columns).
* `migration_phase10_performance.sql`: indexes and faster read policies with the same meaning. Creating an index
  blocks writes to that table briefly, so run it at a quiet time. Undo: `rollback_phase10_performance.sql`.

The schema check does not list triggers, so after `phase9` confirm the trigger exists:
`select tgname from pg_trigger where tgrelid='public.patients'::regclass and not tgisinternal;`

## 3. Test the live rules (optional)
Set `LIVE_SUPABASE_URL` and `LIVE_SUPABASE_ANON_KEY` in your terminal, then
`python -m pytest tests/test_live_database.py`. It only reads, and checks that a signed-out caller sees nothing.

## Offline tests
`bash scripts/verify_rls.sh` runs the access rules on a throwaway local PostgreSQL.
`tests/local_db` (Linux only) runs the API against PostgreSQL and PostgREST; set `POSTGREST_BIN` to a PostgREST
binary. Without it those tests are skipped.
After editing any SQL file run `python scripts/build_expected_schema.py`.

## Caregiver alert detail (changed 2026-12-12)
`migration_phase8_caregivers.sql` adds `alert_detail` (`minimal` default, `summary`, `full`). `full` is honoured only
with the `records` permission. Run the file again if you applied an earlier version; it is safe to repeat.

## Not created by any script here
`knowledge_chunks` (used only by `scripts/ingest_knowledge_base.py`) has no migration in this repository.
