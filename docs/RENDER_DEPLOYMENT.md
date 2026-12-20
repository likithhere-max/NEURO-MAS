# Render deployment (backend)

Status: **prepared, not deployed, not tested on Render. The Docker image was not built here (no Docker in the workspace).**
Do not start until you approve.

## What is already in the repository
* `render.yaml` (Blueprint): Docker service `neuro-mas-api`, `healthCheckPath: /health`, `autoDeploy: false`,
  `ENVIRONMENT=production`, `TRUSTED_PROXY_COUNT=1`, `SERVER_CONTROLLED_RESULTS=true`, `LOG_LEVEL=INFO`.
  Secrets are `sync: false`, so Render asks for them and they are never stored in Git.
* `backend/Dockerfile`: Python 3.13 slim, Tesseract (for scanned reports), non-root user, binds `0.0.0.0:$PORT`.
* The application **refuses to start** in production with unsafe settings and prints only the variable names.

## Plan
`render.yaml` says `plan: free`. A free instance sleeps after about 15 minutes idle (first request 30 to 60 seconds), has 512 MB
memory and loses in-memory rate-limit counters on restart. Fine for a rehearsal with fictional data; use a paid plan for anything
more. Choosing a paid plan is your decision (no paid usage without your approval).

## Steps (after you approve)
1. Complete `SUPABASE_PRODUCTION_CHECKLIST.md` sections A to C first (new keys, confirmation on, backup, test project run).
2. Render > New > Blueprint > pick the repository and the approved branch. Render shows the variables.
3. Fill in the secret variables (see `PRODUCTION_ENV_TEMPLATE.md`; names and where to find each, never the values here):
   `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `CLINICIAN_INVITE_CODE`,
   `FRONTEND_URL`, `CORS_ORIGINS`.
   * `CORS_ORIGINS` must be a JSON list with **only the real Netlify address**, for example `["https://your-site.netlify.app"]`.
     No `*`, no trailing slash, no `localhost` in production.
   * Use the **new** Supabase and Gemini keys, not any key used during development.
4. Create the service. First start takes several minutes (image build).
5. Do **not** apply database migration phase 12 yet. Order matters (see below).
6. Check: open `https://<service>.onrender.com/health` (expects `{"status":"ok"}`), then `/ready` (expects `{"status":"ready"}`),
   then `/version` (shows the commit).
7. Run `python backend/scripts/verify_deployment.py https://<service>.onrender.com --commit <SHA> --origin https://<site>`.

## Order with the database change
The new backend writes results with the server key, which works both **before** and **after** migration phase 12. The old
backend only works **before** it. So: deploy this backend first, test, then apply phase 12 (needs your approval and a backup;
see `SUPABASE_PRODUCTION_CHECKLIST.md`). Then run `scripts/smoke_deployed.py` with a fictional account.

## If it does not start
Render > Logs. The first lines say `Refusing to start in production: <names of the settings>`. Fix the named variables.
Typical causes: `CORS_ORIGINS` is not a JSON list; a key is missing; `FRONTEND_URL` is not `https`.

## Logs
Logs hold request lines, ids, state names and error class names. They are not meant to hold patient text, names or keys. If
you ever see patient text in a log, treat it as a bug and tell me.

## Roll back
Render > service > Deploys > pick the last good deploy > Rollback. See `ROLLBACK_PLAN.md`.
