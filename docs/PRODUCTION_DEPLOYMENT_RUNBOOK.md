# PRODUCTION_DEPLOYMENT_RUNBOOK.md: exact sequence for 22 December 2026

Targets: Supabase `neuro-mas` (ap-south-1), Render `neuro-mas-api` (`srv-dbdskfrncjis73dca9f0`, Oregon, free plan), Netlify `nuromass` (`2bcdd608-c6f6-47e1-b4b3-b828fabcc611`).
⛔ = your explicit approval. Click-level detail for Render and Netlify: `DEPLOYMENT_GO_LIVE_CHECKLIST.md` (re-verified read-only on 2026-12-21: still accurate).
Nothing in this runbook has been executed.

## State on 2026-12-21 (read-only)
- Render: live deploy `329b31c` (23 Oct), branch `phase2/advanced-ml-hardening`, **auto-deploy ON (on commit)**; blueprint `nuromassbend` **Auto Sync ON** on the same branch. Health check `/health`. Variables present: `CLINICIAN_INVITE_CODE, CORS_ORIGINS, ENVIRONMENT, GEMINI_API_KEY, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, SUPABASE_URL, TRUSTED_PROXY_COUNT`. **Missing: `FRONTEND_URL`, `SERVER_CONTROLLED_RESULTS`.**
- Netlify: Git-linked, production branch `phase2/advanced-ml-hardening`, current deploy ready.
- Release branch `deploy/prep-2026-12-20` exists **only locally** (your PC and the assistant's copy), not on GitHub.

## Allow about 2.5 hours. Order matters.

| # | Step | Who | Gate to continue |
|---|---|---|---|
| 0 | Run the security tests and build once more on the final commit (`FINAL_TEST_REPORT.md` commands) | you or me | all pass |
| 1 | ⛔ Turn **Auto Sync OFF** (blueprint `nuromassbend`) and **Auto-Deploy OFF** (`neuro-mas-api`): `DASHBOARD_SAFETY_SWITCHES.md` §1-2 | you, dashboard | both show off |
| 2 | ⛔ Netlify: Deploys > **Stop auto publishing** (`DASHBOARD_SAFETY_SWITCHES.md` §3) | you | shows "locked" |
| 3 | ⛔ Supabase Auth: `SUPABASE_AUTH_HARDENING_CHECKLIST.md` §2-5 (Confirm email ON, minimum password 8, Site URL `https://nuromass.netlify.app`, redirect URL exactly `https://nuromass.netlify.app/reset-password`; leaked-password protection needs the Pro plan) | you | checklist §6 ticked |
| 4 | ⛔ Delete the three public test accounts (`SUPABASE_AUTH_HARDENING_CHECKLIST.md` §1; finding in `evidence/production_findings_2026-12-21.md`) | you | query returns 0 rows |
| 5 | ⛔ Production backup and check: `PRODUCTION_BACKUP_VERIFICATION_CHECKLIST.md` A to F | you | checklist F says go |
| 6 | ⛔ **Stage 1** SQL, postcheck, probes (expect 10 failures) | you or me with approval | no STOPPED message |
| 7 | ⛔ **Commit and push** `deploy/prep-2026-12-20` to GitHub (the commit includes this audit's changes) | you approve, I or you push | branch visible on GitHub |
| 8 | ⛔ Render: set `FRONTEND_URL=https://nuromass.netlify.app`, `SERVER_CONTROLLED_RESULTS=true`, confirm `CORS_ORIGINS=["https://nuromass.netlify.app"]`, `ENVIRONMENT=production`, `TRUSTED_PROXY_COUNT=1` | you | saved |
| 9 | ⛔ Render: branch `deploy/prep-2026-12-20`, Manual Deploy | you | build log green; `/health` 200, `/ready` 200, `/version` shows the new commit, startup log `environment=production server_controlled_results=True` |
| 10 | ⛔ **Stage 2** SQL, postcheck, probes | you or me with approval | **22/22** |
| 11 | ⛔ Netlify: build with `NEXT_PUBLIC_API_BASE_URL=https://neuro-mas-api.onrender.com/api/v1`, scan, `deploy --no-build --prod` | you (CLI) | scan PASS twice |
| 12 | Smoke test with a **new fictional** account: sign up (confirmation mail), sign in, create patient, run one assessment, open result, chat once, sign out | you | all work; no console CSP errors |
| 13 | Clinician path: register with the invite code, see only the assigned patient, approve one pending action | you | works |
| 14 | `python backend/scripts/live_validation.py` against production with fictional accounts | you | 0 FAIL |

If a step fails: `ROLLBACK_RUNBOOK.md`, case by case. If step 9 fails, the old backend stays live and Stage 1 is compatible with it: stop there.

## Health checks
- `GET /health` (Render health check): process alive.
- `GET /ready`: reaches Supabase.
- `GET /version`: commit and environment.
- Free plan: the service sleeps after about 15 minutes idle, and the first request takes 30 to 60 s. For a review day, consider the Starter plan (⛔ billing).

## Monitoring after go-live
Render Logs (startup line, 5xx), Supabase > Logs (auth, API), Supabase advisors (security). There is no paging or alerting service: someone must watch these.
