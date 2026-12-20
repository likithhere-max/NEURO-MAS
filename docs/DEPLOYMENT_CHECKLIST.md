> **2026-12-20 update:** deployment is now described by `DEPLOYMENT_AUDIT.md`, `NETLIFY_DEPLOYMENT.md`, `RENDER_DEPLOYMENT.md`, `SUPABASE_PRODUCTION_CHECKLIST.md`, `PRODUCTION_ENV_TEMPLATE.md`, `DEPLOYMENT_TEST_REPORT.md` and `ROLLBACK_PLAN.md`. Where this older file disagrees (branch names, test counts, the database migration list), the newer files win. Left unchanged below so nothing is lost.

# Deployment checklist

**Status: BLOCKED — PRE-DEPLOYMENT ACCEPTANCE NOT YET COMPLETE**

Do not deploy until every box in A is ticked. How to deploy is in `DEPLOYMENT.md`.

## A. Before deploying
- [ ] `SECURITY_ACTIONS.md` sections 1-4 done and verified
- [ ] `python scripts/check_live.py --gemini` all PASS (after the migrations)
- [ ] Code committed and pushed; note the full commit SHA: `git rev-parse HEAD`
- [ ] CI green on that SHA (backend tests, frontend type check, tests, build)
- [ ] Database backup taken; `python scripts/check_schema.py` run against the live project
- [ ] Migrations reviewed, tried on a test project, then applied in this order (only the missing ones):
      `migration_symptom_assessments_chat_messages`, `phase2_privacy`, `phase2_persistence`, `phase2_notifications`,
      `phase7_history`, `phase8_caregivers` (phase8 changed twice on 2026-12-12: run it even if applied before)
- [ ] Clinician and pharmacist review (`docs/review/`): not done. Until then use **fictional patients only**

## B. Environment variables
| Where | Required | Optional |
|---|---|---|
| Render | `ENVIRONMENT=production`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `CLINICIAN_INVITE_CODE`, `FRONTEND_URL`, `CORS_ORIGINS` (exact Netlify address, JSON list, never `*`), `TRUSTED_PROXY_COUNT=1` | `OPENFDA_ENABLED`, mail settings, `*_MODEL_PATH`, medicine data paths |
| Netlify | `NEXT_PUBLIC_API_BASE_URL` (public; no secrets in any `NEXT_PUBLIC_` variable) | |

## C. After deploying
- [ ] `python scripts/verify_deployment.py https://<api> --commit <SHA> --origin https://<site>` — all PASS
      (checks `/health`, `/version`, the route list, anonymous refusal and CORS)
- [ ] `python scripts/smoke_deployed.py` with a fictional account — all PASS
- [ ] Password reset e-mail arrives, the link works, and the old password no longer signs in
- [ ] Sign in as patient, clinician and caregiver; confirm the caregiver sees no clinical detail by default
- [ ] Read the Render log: no errors, no patient text

## D. Rollback
1. Render > service > Events/Deploys: roll back to the last good deploy. Netlify > Deploys: publish the previous one.
2. Run `verify_deployment.py` with the old SHA (builds older than 2026-12-12 have no `/version`; check the dashboard).
3. Migrations only add things; old code ignores them. Do not drop columns. Restore from backup only for data damage.
4. If a key leaked during the incident, follow `SECURITY_ACTIONS.md`.

## E. Health
`/health` = the process answers (Render uses it). `/version` = which code. `/api/v1/model-health` (signed in) = models.
`/health` does not test Supabase or Gemini; the smoke test does.
