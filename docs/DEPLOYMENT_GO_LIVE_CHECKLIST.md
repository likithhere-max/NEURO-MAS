# Go-live checklist: existing Supabase `neuro-mas`, Render `neuro-mas-api`, Netlify `nuromass`

⛔ marks a step that needs your approval: a live change, a push, a deploy or a settings change. Nothing on this list has been done yet.
Detail is in `PRODUCTION_BACKUP_RUNBOOK.md`, `LIVE_MIGRATION_EXECUTION_PLAN.md`, `SQL_SECURITY_VALIDATION.md` and `PRODUCTION_ROLLBACK_RUNBOOK.md`.

## A. Before anything changes
- [ ] ⛔ Backup made, checked and restored into a test project with equal counts (backup runbook, "Done when").
- [ ] Dress rehearsal on that test project: 00 → 40 → 10 → 30 → 20 → 30 → 40 (22/22) → 80 → 90 (execution plan, step T).
- [ ] Three **fictional** accounts exist on live: patient A, patient B, and clinician C created with the invite code. No real person's account is used for testing.
- [ ] Their passwords live only in your password manager, not in a file or chat.

## B. Render: existing service `neuro-mas-api` (do these in the dashboard)
Current state, read-only on 2026-12-20:
- Docker build from `./backend/Dockerfile`, health check `/health`, free plan, Oregon.
- Branch `phase2/advanced-ml-hardening`, **auto-deploy on every commit**, live deploy `329b31c` (23 Oct).
- **Managed by blueprint `nuromassbend` with Auto Sync ON**, reading `render.yaml` from that same branch.

1. [ ] ⛔ **Before any push:** Blueprints > `nuromassbend` > turn **Auto Sync off**. Otherwise a sync can apply that branch's `render.yaml` again and move the service back to its branch.
2. [ ] ⛔ **Before any push:** `neuro-mas-api` > Settings > Build & Deploy > **Auto-Deploy: Off**.
3. [ ] ⛔ After stage 1 and the push, open Environment and set exactly the values below. Choose "Save" without deploying if Render offers it.

| Variable | Value | Present now? |
|---|---|---|
| `ENVIRONMENT` | `production` | present (value set by the blueprint; confirm) |
| `TRUSTED_PROXY_COUNT` | `1` | present (confirm) |
| `FRONTEND_URL` | `https://nuromass.netlify.app` | **missing** |
| `CORS_ORIGINS` | `["https://nuromass.netlify.app"]` (JSON list, https, no trailing slash) | present (value not readable; confirm) |
| `SERVER_CONTROLLED_RESULTS` | `true` | **missing** |
| `LOG_LEVEL` | `INFO` | missing (optional) |
| `OPENFDA_ENABLED` | `true` | missing (optional; in the new `render.yaml`) |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `CLINICIAN_INVITE_CODE` | unchanged | present (values never read) |

These were checked by starting the new backend in production mode with placeholder secrets:
- The target values start, and CORS allows only `https://nuromass.netlify.app`.
- The backend **refuses to start** if `FRONTEND_URL` is missing, if `CORS_ORIGINS` is not a JSON list, or if an origin is `*`, uses http, or has a trailing slash. The trailing-slash check was added today; before, it started and silently blocked the site.

4. [ ] ⛔ Settings > Branch: `deploy/prep-2026-12-20`. Then Manual Deploy > Deploy latest commit.
5. [ ] Read the build log. **The Docker image has never been built outside Render**, so this is its first build (python 3.13-slim + tesseract). If the build fails, the old version stays live.
6. [ ] Check the service:
   - `https://neuro-mas-api.onrender.com/health` returns 200;
   - `/ready` returns 200 (it can reach Supabase);
   - `/version` shows the new commit;
   - `python backend/scripts/verify_deployment.py` reports the expected routes;
   - the Logs show the startup line `environment=production server_controlled_results=True cors_origins=1`.

## C. Supabase (live project)
- [ ] ⛔ Stage 1 (`10_…`), then the post-check, **before** B3/B4.
- [ ] ⛔ Stage 2 (`20_…`) **after** B6 and a smoke test, then the post-check and probes (22/22).
- [ ] ⛔ Authentication > URL Configuration: Site URL `https://nuromass.netlify.app`, redirect URL exactly `https://nuromass.netlify.app/reset-password` (details: `SUPABASE_AUTH_HARDENING_CHECKLIST.md`).
- [ ] ⛔ Authentication > Providers > Email: **Confirm email ON**. Its current value is NOT TESTED; it couldn't be read with the tools available.
- [ ] ⛔ Leaked-password protection: OFF; it needs the Pro plan (Supabase docs), so on free set minimum password length 8 instead.

## D. Netlify: existing site `nuromass`
Current state: Next.js, Git-linked, production branch `phase2/advanced-ml-hardening` (`329b31c`).

A dragged folder does not work for this app, because it has server-rendered pages. Use the CLI below, on your PC in PowerShell. You sign in yourself.
```powershell
cd <repo>\frontend
git switch deploy/prep-2026-12-20
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = "https://neuro-mas-api.onrender.com/api/v1"
npx netlify-cli login                      # opens your browser; you sign in
npx netlify-cli link --id 2bcdd608-c6f6-47e1-b4b3-b828fabcc611   # the nuromass site
npx netlify-cli build                      # produces frontend\.netlify (and .next)
python ..\backend\scripts\scan_frontend_build.py .netlify .next --env ..\backend\.env
npx netlify-cli deploy --no-build --prod   # ⛔ publishes
```
- [ ] In Netlify > Site configuration > Environment variables, set **only** `NEXT_PUBLIC_API_BASE_URL = https://neuro-mas-api.onrender.com/api/v1`, so that CLI and Git builds agree. Nothing else, and **no Supabase or Gemini key**: the browser code reads only that variable.
- [ ] The scan must print PASS twice: the API address is built in, and no secret values, key-shaped strings or localhost addresses were found. It compares against every secret value in `backend/.env` and prints names only.
  - Verified here: the same build with the production URL passed, a deliberately planted fake secret was caught, and a localhost build is refused by `next.config.js`.
- [ ] ⛔ Because the site is Git-linked, a later push to `phase2/advanced-ml-hardening` would build and publish over your manual deploy. After deploying, either use Deploys > **Stop auto publishing**, or switch the production branch to `deploy/prep-2026-12-20` (Build & deploy > Branches).
- [ ] What to upload: **not** the source folder. The CLI uploads `frontend\.netlify` (about 95 MB, built output and functions) from the `deploy --no-build` command.
- [ ] A real Netlify deploy of this build is NOT TESTED. Check the site in a browser: sign in, open a patient, and look at the browser console for CSP errors.

## E. After go-live
- [ ] `live_validation.py` with the three fictional accounts. Expect 0 FAIL. Note any NOT TESTED steps, such as clinician approval of an assigned patient, which needs that patient set up in the app.
- [ ] The chat check confirms Gemini answered, not the fallback.
- [ ] Delete the test project from step A once you no longer need it.
- [ ] Still open: rotate the old keys and the test password exposed in Git history (⛔), decide on `/docs` exposure, clinical review of content, and the consent policy.

## F. Log (fill in)
| Step | Date/time (IST) | Who | Result / output saved as |
|---|---|---|---|
| Backup verified | | | |
| Stage 1 | | | |
| Render deploy | | | |
| Stage 2 | | | |
| Probes 22/22 | | | |
| Netlify deploy | | | |
| live_validation | | | |
