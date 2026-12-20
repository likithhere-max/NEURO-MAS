# Production rollback runbook

Every rollback here is **your decision and your action**. The SQL rollbacks were rehearsed on the local copy of the live schema (18/18 checks, `LIVE_MIGRATION_EXECUTION_PLAN.md` section 4) and not on real Supabase; step T of that plan rehearses them there.

**Order rule:** the database and the backend must always match.
- **Old backend (`329b31c`):** works with the database as it is today or after stage 1. It does **not** work after stage 2: assessments and chat return 500.
- **New backend (`deploy/prep-2026-12-20`):** works after stage 1 and after stage 2.

## Pick the case
| What went wrong | Case |
|---|---|
| A stage file stopped with an error | A |
| Stage 1 is in place and something is wrong, while the old backend is still live | B |
| The new backend fails to build or start on Render | C |
| The new backend is live, but it or stage 2 misbehaves | D |
| The new frontend misbehaves on Netlify | E |
| Data was lost or damaged | F |

### A. A stage file stopped
Nothing from that file was kept, because each file is one transaction.
1. Read the message.
   - "unknown row-level-security policies" means the project changed since 2026-12-20. Run `00_preflight_readonly.sql`, review, and do not edit the package to force it through.
   - "lock timeout" means a table was busy. Wait and run the same file again.
   - "row counts changed" or "STOPPED" means a check caught a problem. Stop and investigate.
2. Run `30_postcheck_readonly.sql` to confirm the stage is unchanged.

### B. Undo stage 1 (old backend still live)
1. Run `backend/scripts/live_package/90_rollback_stage1.sql` in the SQL editor.
2. Run `30_postcheck_readonly.sql`. Expect `stage` to still read "stage 1 applied", because the caregiver table is kept. `profile_update_rules` lists "Users can update own profile" again. The counts are unchanged.

What comes back is exactly the 35 live rules read on 2026-12-20, **including the old holes**: role change and self-assignment.

These stay in place (no data lost, inert for the old backend): the helper functions, consent/idempotency/date/`created_at` columns, `notifications`, `caregiver_links`, `emergency_contacts`, `persist_workflow_atomic`, and the nullable `audit_events.workflow_id`.

### C. New backend fails to build or start
- **If the Docker build fails,** Render keeps the previous version live. Nothing to roll back: read the build log and fix forward.
- **If it starts and then fails** (deploy shows failed, or `/health` is not 200): in Render > `neuro-mas-api` > Events/Deploys, choose the last good deploy (`329b31c`, 23 Oct) > **Rollback**. Render's rollback may switch auto-deploy off; leave it off.
- **Only valid while stage 2 is NOT applied.** If stage 2 is applied, follow D.

### D. Undo stage 2, and optionally go back to the old backend
1. Run `80_rollback_stage2.sql`. Patient writes re-open exactly as after stage 1; the new backend keeps working.
   - It deliberately does **not** give back `TRUNCATE` or any write right to anonymous callers. The live project had them, but nothing used them.
   - It keeps the `actor_id`/`created_by` columns and their values.
2. Only if the old backend is needed again: run step 1 first, then roll Render back as in C. After that, case B is available.
3. Re-apply later with `20_stage2_lockdown.sql`. The rehearsal showed it returns to the identical state.

### E. Frontend
Netlify > site `nuromass` > Deploys > choose the previous published deploy > **Publish deploy**. The frontend holds no data and needs no database step.

If the old frontend talks to the new backend: the routes it uses exist in both (`expected_routes.json`). It is untested as a pair, so prefer rolling both back together.

### F. Data lost or damaged
1. Stop the damage first: in Render, suspend `neuro-mas-api` (Settings > Suspend), so nothing more is written. ⛔ Your call.
2. **Prefer restoring single tables** from the custom-format archive into the live project:
   ```powershell
   pg_restore --list neuro-mas-full-<stamp>.dump | Select-String "TABLE DATA public <table>"
   pg_restore --data-only --table=<table> --dbname "$env:DB_URL" neuro-mas-full-<stamp>.dump
   ```
   Rehearse the same command on the test project first. Restoring a table's data into a table that still has rows adds duplicates or fails on keys: empty or rename the damaged table first, and only with a fresh backup of its current state.
3. **Whole-project rebuild (last resort):**
   - Restore the backup into a new project (backup runbook, step 3) and check its counts.
   - Point Render's `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY` at it.
   - Re-enter the Auth settings recorded in `settings.txt`.
   - Users sign in again.
   - The migrations then need applying to the new project in the normal order.

The migrations themselves delete no row (each stage aborts if a count changes), so F is about mistakes outside this package.

## After any rollback
- Run `30_postcheck_readonly.sql` and save the output.
- Run `40_security_probes_rollback_only.sql` to see which protections are now off. Holes after a rollback are expected; record them.
- Write down what happened and when (`DEPLOYMENT_GO_LIVE_CHECKLIST.md`, section F).
