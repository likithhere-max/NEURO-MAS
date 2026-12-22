# ROLLBACK_RUNBOOK.md

Full procedure, case by case: `PRODUCTION_ROLLBACK_RUNBOOK.md` (cases A to F). This page adds the decision table and today's verification status.

| Situation | Action | Data risk | Verified |
|---|---|---|---|
| Stage 1 or 2 prints `STOPPED` | Nothing to undo: the transaction rolled back. Send the message. | none | guards fired correctly in the local rehearsal; on real Supabase both stages passed their guards |
| New backend build or start fails (step 9) | Leave it: Render keeps the old deploy live. Optionally set the branch back to `phase2/advanced-ml-hardening`. Stage 1 is compatible with the old backend. | none | compatibility matrix (local) |
| New backend misbehaves after Stage 2 | Render > Deploys > previous deploy > **Rollback** ⛔, then **`80_rollback_stage2.sql`** ⛔ (the old backend needs the stage-1 rules) | none to rows; only rules change | local: PASS. **Real Supabase: PASS** (2026-12-22, probes 22 → 10 failures, data identical) |
| Need the pre-migration rules back | `80_rollback_stage2.sql`, then `90_rollback_stage1.sql` ⛔ | none to rows; added columns and tables stay (empty or defaulted) | local: PASS. **Real Supabase: PASS** (13 failures = original state; every original row identical; re-applying both stages afterwards gave 22/22) |
| Frontend broken | Netlify > Deploys > previous published deploy > **Publish deploy** ⛔ | none | standard Netlify feature; not exercised |
| Data lost or damaged | Restore from the step-5 backup into a NEW project (`PRODUCTION_BACKUP_RUNBOOK.md` restore section), switch URL and keys on Render and Netlify | users must sign in again; Storage files are not in the backup (the app uses none) | restore of content verified on the test project via SQL interface; CLI route not executed |

Rules: one rollback step at a time; re-run the probes after each (expected results are in the table in `DATABASE_MIGRATION_RUNBOOK.md`). Never delete the backup or the old Render deploy during release day.

**Rehearsed on real Supabase on 2026-12-22:** Rollback 2 → Rollback 1 → Stage 1 → Stage 2 on the test project, every step as expected (`docs/evidence/real_supabase_rehearsal_2026-12-20/probe_reports.txt` [5] to [9]). Note: rollbacks keep the added columns and tables (by design) and keep `persist_workflow_atomic`; after Rollback 1 signed-in users can call it, exactly as before the migration window.