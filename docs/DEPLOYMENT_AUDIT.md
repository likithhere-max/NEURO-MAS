# Deployment audit: NeuroCare AI (NEURO-MAS) for Netlify + Render + Supabase

Date: 2026-12-20. Starting point: branch `expo/ready-2026-12-23` at commit `4858dfe` (the approved demo branch).
Work branch: `deploy/prep-2026-12-20` (local only, not pushed). Nothing was deployed, no live service was contacted,
no credential was read, printed or changed.

Words used below: **FIXED** = changed in this branch and tested here. **OPEN** = needs you. **NOT TESTED** = could not be
run in this workspace (no Docker, no Netlify, no Render, no live Supabase, no live Gemini).

> The offline Expo demo is not a production configuration. It uses a fake sign-in service, seeded fictional
> patients, a localhost API address and no real database rules. None of that was reused for production.

## 1. What the project is

| Part | What it is | Production target |
|---|---|---|
| `frontend/` | Next.js 16.5 (App Router, React 18, TypeScript, Tailwind). About 30 pages; the 14 under `/patient/[id]/...` are rendered on demand, the rest are static. No middleware, no server actions, no external fonts or scripts. The sign-in token lives in `sessionStorage`. | Netlify (Next.js runtime) |
| `backend/` | FastAPI on Python 3.13. 73 routes under `/api/v1` plus `/`, `/health`, `/ready`, `/version` (list in `backend/scripts/expected_routes.json`). One server-sent-events route (`POST /workflows/symptom-assessment/{id}/stream`). No websockets. | Render (Docker) |
| Database + sign-in | Supabase Postgres with row-level security (RLS) and Supabase Auth. The API verifies the user's Supabase token (ES256 or the project key) on every request. | Supabase |
| AI | Google Gemini, called only from the backend (`app/ai/gemini_service.py`). Optional: without a key every feature falls back to its non-AI path. | Backend only |
| `demo/`, `e2e/` | Offline Expo demo and browser tests. | Not deployed |

## 2. Findings and what was done

### Blockers found

| # | Finding | Status |
|---|---|---|
| B1 | **A signed-in patient could forge or change results through the database API.** The backend wrote workflows, agent logs, audit entries, assessments, chat messages, actions and alerts using the signed-in user's own database login, so the RLS policies had to allow patients to write those tables. Anyone with their own token could call the database directly and edit a completed result or add a risk-log row. | **FIXED in code and in a new migration (not applied to any live project).** See section 4. Needs your approval to apply. |
| B2 | Three test accounts and one shared password are in old commits (`9ae34605`, `e7a10307`) of a public repository. | **OPEN.** Changing the password does not remove it from Git history. See `SUPABASE_PRODUCTION_CHECKLIST.md` section A. |
| B3 | Supabase and Gemini keys may have been shared during development. | **OPEN.** Rotation needs your approval and your hands. |
| B4 | Email confirmation could be switched off in the Supabase project and the server would only report it. | **FIXED in code** (production now refuses the sign-up and deletes the new user if Supabase returns a session straight away). Still **OPEN** in Supabase: switch confirmation on. |
| B5 | `NEXT_PUBLIC_API_BASE_URL` fell back to `http://localhost:8000` when unset, so a Netlify build with the variable missing would ship a site that talks to the visitor's own computer. | **FIXED**: the production build now fails with a clear message (section 3). |
| B6 | The container ran as root. | **FIXED**: runs as user `neuromas` (uid 10001). Docker build itself NOT TESTED (no Docker here). |

### Other findings

| # | Finding | Status |
|---|---|---|
| F1 | No readiness check that tells you whether Supabase is reachable (`/health` only says the process answers). | **FIXED**: new `GET /ready`. Render keeps using `/health` so a Supabase outage does not restart the service. |
| F2 | Production could start with unsafe settings (wildcard CORS, `http` origins, missing keys, unredacted AI mode). | **FIXED**: startup refuses, naming only the variable (never a value). 27 tests. |
| F3 | CORS only allowed a fixed list. There was no safe way to allow Netlify deploy previews. | **FIXED**: optional `CORS_ORIGIN_REGEX` (must be anchored, `https` only, no `.*`), off by default. |
| F4 | No security headers on the Netlify site. | **FIXED**: CSP, HSTS, frame, referrer, content-type, permissions and opener headers (section 3). |
| F5 | Dockerfile started uvicorn on a fixed port. | **FIXED**: `0.0.0.0` and `${PORT:-8000}`. |
| F6 | `docs/DEPLOYMENT.md` and `docs/DEPLOYMENT_CHECKLIST.md` are older than this work (they mention the phase 2 branch and an old test count). | **OPEN, low**: the new documents below replace them for deployment. Old files left as they are so nothing is lost. |
| F7 | `requirements.txt` uses version ranges; the exact-version list (`requirements.lock.txt`) is a `pip freeze` of the test environment, not hash-pinned, and includes a few test-only packages. The Docker image installs from the ranges, so two builds on different days can differ. | **OPEN, medium**: consider installing from the lock file in the Dockerfile. Not changed because it could not be tested without Docker. |
| F8 | Render free plan: the service sleeps after about 15 minutes idle, the first request then takes 30 to 60 seconds, and memory is 512 MB. Importing the app alone peaks at about 222 MB; behaviour under load and during a report scan (OCR) was not measured. | **OPEN**: use a paid plan for any real use. Starting a paid plan is your decision (rule: no purchases without approval). |
| F9 | In-memory rate limits are per process and reset on restart or sleep. | **OPEN, accepted**: fine for one instance. Set `RATE_LIMIT_REDIS_URL` if you ever run two. |
| F10 | `.env.example` listed `http://localhost:3000` in `CORS_ORIGINS` next to the production address. It is allowed (local only), but a real production setting should list the Netlify address only. | Documented in `PRODUCTION_ENV_TEMPLATE.md`. |
| F11 | The interactive API reference (`/docs`) and `/openapi.json` are reachable without sign-in in production (seen when the production start command was run locally). They show route names and request shapes, not data; every data route still needs a token. `verify_deployment.py` reads `/openapi.json` to prove the deployed code matches, so it was left on. | **OPEN, low**: accepted for a rehearsal; before real use consider hiding `/docs` and `/redoc` and keeping a protected route list for the verifier. Your decision. |

## 3. Frontend audit (Netlify)

* Framework: Next.js `^16.5.1`, built with `next build`, run by Netlify's Next.js runtime. Pages are a mix of static and
  server-rendered; it is **not** a static export, so `output: export` must not be used.
* API address: read from `NEXT_PUBLIC_API_BASE_URL` at **build time** (so a change needs a rebuild). The build now fails
  when the variable is missing, is not `https`, points at `localhost`/`127.x`/`0.0.0.0`, does not end in `/api/v1`, or when
  any `NEXT_PUBLIC_*` variable is named like a secret (`SECRET`, `SERVICE_ROLE`, `GEMINI`, `PRIVATE`, `PASSWORD`, `API_KEY`, `INVITE`).
  Checked by hand with seven cases. The demo build is unchanged.
* Verified in the production bundle: the API host is the one given; the only `localhost` text is a URL-parsing helper
  inside a library, not an address.
* Headers (from `next.config.js`, so they apply on Netlify and in `next start`): `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy` (microphone, accelerometer,
  gyroscope for the site only), `Cross-Origin-Opener-Policy: same-origin`, `Strict-Transport-Security` (Netlify only) and a
  Content-Security-Policy (`default-src 'self'`; `connect-src` = the site and the API address only; `frame-ancestors 'none'`;
  `object-src 'none'`). `'unsafe-inline'` remains for scripts and styles because Next.js inlines small scripts; a stricter
  nonce-based policy is a later improvement.
* The browser click-through (40 checks: sign-in, assessment, report upload, voice recording, motion upload, chat, caregiver
  access, export, password reset and others) ran against a production build **with the policy switched on** and reported no
  blocked requests.
* Auth redirects: the password-reset link is `FRONTEND_URL + /reset-password`. That exact address must be in Supabase
  (Redirect URLs). The app has no OAuth sign-in.
* Routing: no `_redirects` or catch-all is needed for Next.js on Netlify; the runtime handles routes. `netlify.toml`
  adds long-lived caching for `/_next/static/*` and `X-Robots-Tag: noindex, nofollow`.
* **NOT TESTED**: a real Netlify build and deploy.

## 4. Backend audit (Render)

* Start command: `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --timeout-keep-alive 30`.
  One worker (the in-memory rate limiter and model files live in one process).
* Health: `/health` (cheap, used by Render). `/ready` (checks Supabase answers, returns only `ready`/`not_ready`).
  `/version` (commit hash from `RENDER_GIT_COMMIT`).
* Settings are read only through `app/core/config.py`. Production refuses to start without `SUPABASE_URL`,
  `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, or with `SERVER_CONTROLLED_RESULTS=false`, wildcard or non-https
  CORS, an unanchored CORS pattern, `EXTERNAL_PROCESSING_MODE=unredacted`, or a non-https `FRONTEND_URL`.
* CORS: only the origins in `CORS_ORIGINS` (plus the optional anchored preview pattern). Credentials are not cookies
  (Bearer tokens), so a wrong origin simply gets no CORS headers.
* Logging: reviewed. Logs hold ids, states and exception **class names** only. The Gemini wrapper never logs prompts.
  `LOG_LEVEL` is adjustable. No patient text is written by the new start-up line or `/ready`.
* Files and uploads: report and audio uploads are read in memory (no temporary files, nothing written to disk). Limits:
  reports 8 MB, 10 pages, 30 megapixels.
* Timeouts: each agent 60 s, whole workflow 120 s (`AGENT_TIMEOUT_SECONDS`, `WORKFLOW_DEADLINE_SECONDS`); Gemini call 30 s
  with retries only on temporary errors (408, 429, 5xx, network).
* Background work: asyncio tasks inside a request (agents, notification sending). Nothing survives a restart; an interrupted
  assessment is saved as incomplete and shown that way (existing `persist_state` field).
* GPU: not needed or assumed. All models are small scikit-learn files loaded on the CPU.
* Dependencies: Python 3.13 (Dockerfile `python:3.13-slim`) matches the tested interpreter (3.13.18). `pip-audit` on the 89
  pinned packages and `npm audit --omit=dev` both reported **no known vulnerabilities on 2026-12-20**.
* Python tests were run with the real database engine, see `DEPLOYMENT_TEST_REPORT.md`.
* **NOT TESTED**: Docker image build, running on Render, memory under load.

### Endpoints that need no sign-in

`GET /`, `GET /health`, `GET /ready`, `GET /version`, and five `/auth/*` routes (signup, login, forgot-password,
reset-password, change-password), each limited to 10 requests a minute per client address. Every other route requires a
verified token (tested: `test_ml_demo_requires_auth` and the anonymous-refusal checks in `verify_deployment.py`).

## 5. Database audit (Supabase)

Policy files reviewed: `schema_reconstructed.sql`, phase 2, 7, 8, 9, 10 migrations, `rls_checks*.sql`, local database tests.

| Question | Answer after this work |
|---|---|
| Patient reads another patient's data? | No. Tested directly against PostgREST with two patients and two clinicians. |
| Patient edits a completed result? | **No** (new). Insert, update and delete on `workflows`, `agent_event_log`, `audit_events`, `symptom_assessments`, `chat_messages`, `actions`, `alerts` are removed for every signed-in role. Tested: 28 direct-insert cases (4 users x 7 tables), update and delete attempts, all refused. A control run without the migration showed the hole (direct write allowed). |
| Patient adds a risk-log row? | No (same). |
| Who decides on an action or alert? | Only the treating clinician, by a narrow update policy. A patient attempt is refused. |
| Clinician sees only their own patients? | Yes (`clinician_id` match), tested. |
| Caregiver access | Limited by the link's permission level, tested; no write access to protected tables. |
| Audit log editable? | No, for anyone signed in. The server stamps `actor_id` from the verified token. |
| Atomic save function `persist_workflow_atomic` | Closed to signed-in users, open to the server's role only. |
| Storage buckets | None used by the code (uploads are processed in memory). Nothing to configure; if you ever add one, keep it private. |
| Patient-entered inputs (`observations`, allergies, readings, medications) | Still written by the signed-in user under RLS (a patient entering their own symptoms is the product). They are **inputs**, not results; the result is recomputed by the server. Flagged so a reviewer knows it is deliberate. |
| Notifications | Already written with the server key before this work (`notification_service.py` takes the admin client); RLS is on; users can read their own. Unchanged. |
| Migrations | `migration_phase12_server_controlled_results.sql` and its rollback are **new and not applied anywhere live**. Order matters (section 6). |

How the fix works: the server first proves the caller may see the patient (an RLS-scoped read with the caller's own token;
otherwise 404), then writes with its server key. The caller's token never decides what gets written. The new setting
`SERVER_CONTROLLED_RESULTS` defaults to on in production and the application refuses to start in production with it off.

## 6. Deployment order (important)

1. Deploy the **new backend first**. Old code writes with the user's login and would break once the migration removes
   those rights.
2. Test project first: apply phase 12 on a separate Supabase test project and run `verify_deployment.py` against it.
3. Take and verify a backup of the live project.
4. Apply phase 12 to the live project (needs your approval).
5. Never re-run phase 9 alone afterwards; if it is re-run, run phase 12 straight after it.

## 7. Agents (user's seven vs the code)

The code has ten analysis agents plus services. The seven you named map to them as follows. Nothing was renamed.

| You named | In the code | Audit result |
|---|---|---|
| Data Collection | `data_intake_agent` (+ `symptom_extraction` service which reads free text with Gemini) | Failure of the language model returns a clear "could not read" result (tested end to end); text with no recognised symptom is not turned into a diagnosis. |
| Diagnosis | `neuro_diagnostic_agent` (+ `knowledge_agent`, `signal_analysis_agent`) | A **retrieval heuristic**. Confidence is capped at 0.75, output is labelled "candidate conditions, not a diagnosis", and the research (synthetic-data) models appear only in a separate labelled panel that cannot change findings, risk, alerts or notifications. |
| Monitoring | `longitudinal_agent` (+ `risk_stratification_agent`) | Trend and risk output labelled as research scores unless a model says otherwise; abstains when data is thin. |
| Treatment | `medication_safety_agent`, `personalization_agent`, `emergency_escalation_agent` | Produces **proposals**. Anything above reminder level is saved `pending_approval` and needs a clinician. Dispatch skips actions that need approval. No autonomous treatment decision exists in the code. |
| Notifier | `services/notifier.py`, `notification_service.py`, `notification_dispatch.py` | Timeouts, retries and a record of every attempt. Off by default (`NOTIFICATION_CHANNEL=none`). |
| Orchestrator | `orchestrator/orchestrator.py` | Per-agent and whole-workflow time limits; a failed or timed-out agent is recorded and the rest continue in degraded mode; an exception text (which can quote patient words) is never logged, only its type. |
| Chat | `copilot` agent + `services/chat_assistant.py` | Instructed never to diagnose or dose, a second pattern check on the output, and a safe fallback message when Gemini fails. |

**Consent.** *(Superseded on 22 Dec 2026: consent is now required for every AI call; see `release/OWNER_DECISION_AI_CONSENT.md`.)* At the time of this audit `REQUIRE_PATIENT_CONSENT` defaulted to `false` (your recorded decision "AI always on") with the AI mode
`redacted` (names and contact details removed before text goes to Gemini). The application reports this setting honestly in
the consent screen. If you want AI processing to wait for each patient's consent before real use, set
`REQUIRE_PATIENT_CONSENT=true`; this is a **policy decision for you and your clinical/legal reviewer, not a technical
default I changed.**

**Clinical status.** No clinician or pharmacist review has been done (`docs/review/`). Until it is, use fictional
patients only. Nothing here claims clinical accuracy.

## 8. What was not examined

Live Supabase settings, a real Netlify or Render account, real Gemini calls, real email delivery, Windows, penetration
testing, load testing, and the contents of any production data.
