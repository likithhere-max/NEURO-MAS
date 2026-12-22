# RELEASE_CANDIDATE_REPORT.md: NEURO-MAS, 2026-12-21

## Classification

| Use | Classification |
|---|---|
| Deploying the release candidate tomorrow for a supervised demo or review with **fictional or consenting test users only** | **CONDITIONALLY READY**: ready only after the 8 gates below pass, in order. If gates 1 to 4 cannot be done tomorrow, it is **BLOCKED**. |
| Production as it runs today (October build plus live database rules) | **NOT READY**: the 13 open database holes and the three live test accounts with a public password (verified 2026-12-21) are serious now, independent of the release |
| Use with real patients for clinical decisions | **NOT READY**: no clinical validation, no outbound alerting, research prototype |

## Release candidate
- Branch `deploy/prep-2026-12-20`, base commit `5d7a7fd`, plus this audit's changes (uncommitted, see below). **Not pushed; not deployed.**
- Changes in this audit:
  - `backend/app/main.py`: API reference pages off in production.
  - `backend/tests/test_deployment_hardening.py`: 2 regression tests.
  - `backend/scripts/backup_rehearsal/expected_objects.json`: matches the test project's Stage 2 state.
  - `docs/`: the nine deliverables.
  - These are not committed because the brief forbids committing without authorization. A patch file is on your PC.

## Gates (in order; each needs you)
1. ⛔ Auto Sync and Auto-Deploy off on Render; auto-publish off on Netlify (`DASHBOARD_SAFETY_SWITCHES.md`).
2. ⛔ Check and delete the three public test accounts.
3. ⛔ Production backup taken and verified with `PRODUCTION_BACKUP_VERIFICATION_CHECKLIST.md` (expectations, analyzer, checksums, two copies).
4. ⛔ Supabase Auth: Confirm email on, minimum password 8, URLs set (`SUPABASE_AUTH_HARDENING_CHECKLIST.md`). Leaked-password protection needs the Pro plan.
5. ⛔ Stage 1 → expect 10 probe failures.
6. ⛔ Commit and push the release branch; set the Render variables; deploy; `/health`, `/ready` and `/version` OK.
7. ⛔ Stage 2 → **22/22**.
8. ⛔ Netlify deploy (scan PASS) → smoke tests for patient and clinician → `live_validation.py` 0 FAIL.

Done on 2026-12-22: the full rollback cycle on the real Supabase test project (all as expected). Still recommended before gate 5: the Windows CLI-backup rehearsal.

## Evidence summary
See `FINAL_TEST_REPORT.md` (test numbers), `SECURITY_AUDIT.md`, `DATABASE_MIGRATION_RUNBOOK.md`, `PRODUCTION_DEPLOYMENT_RUNBOOK.md`, `ROLLBACK_RUNBOOK.md`, `ENVIRONMENT_VARIABLES_CHECKLIST.md`, `KNOWN_LIMITATIONS.md`, `PRODUCTION_READINESS_AUDIT.md`.

## Prepared versus done
Prepared: the migration package, runbooks, scripts, variables list, build guard and rollback scripts.
**Done on production: nothing.** No SQL, no settings, no deploy, no push, no credential change.
