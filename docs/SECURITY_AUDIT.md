# SECURITY_AUDIT.md: NEURO-MAS pre-deployment security audit

Date: 2026-12-21. Release candidate: branch `deploy/prep-2026-12-20` at `5d7a7fd`, plus the uncommitted changes listed in `RELEASE_CANDIDATE_REPORT.md`.
Method: code reading, automated tests, the real Supabase test project `neuro-mas-deployment-rehearsal` (fictional data), and read-only inspection of the live services. No production data, settings or credentials were changed.

## 1. Summary

| Area | Verdict | Evidence |
|---|---|---|
| Application code (API auth, JWT, CORS, input limits, rate limits, logs) | No unresolved critical or high finding | tests; code reading below |
| **Live database rules (production today)** | **CRITICAL, OPEN until Stage 1 and Stage 2 run** | 13 of 22 probes fail on the production-shaped schema; fixed 22/22 on real Supabase after the two stages |
| **Exposed test-account password** | **CRITICAL, OPEN** | password is in public Git history; **all 3 accounts still exist on production and none is banned** (read-only query approved and run 2026-12-21) |
| Clinician sign-up verification | API: OK. Database: **bypassable until Stage 1** | invite code on the API; direct Supabase sign-up plus a profile insert with role clinician works on today's rules |
| Supabase Auth settings | **HIGH, OPEN** | "Confirm email" not verified on production; password minimum not set to match the API; leaked-password protection OFF (a Pro-plan feature: not available on the free plan) |
| Backups | **HIGH, OPEN** | free plan, no automatic backups; no production backup has been taken |
| API reference pages | LOW, **FIXED** in this audit | `/docs`, `/redoc`, `/openapi.json` are no longer served in production |
| `match_knowledge_chunks` mutable `search_path` | LOW | only the server (service role) calls it; fix after its definition is captured |
| `vector` extension in `public` | LOW (advisor warning) | moving it is not safe the day before a release; leave |

## 2. Findings in detail

### C1. Production database lets signed-in users forge clinical records (CRITICAL, open)
On the rules live today, a signed-in patient can: insert assessment results (workflows), risk logs, alerts, actions, audit entries, symptom assessments and assistant replies; change an alert or action; change their own role to clinician; make themself their own clinician. A clinician can also insert results directly.
- Fix: migration Stage 1 (before the backend deploy) and Stage 2 (straight after it), package in `backend/scripts/live_package/`.
- Verified on real Supabase (test project, production-shaped schema, 2026-12-20): 13 failures before, 10 after Stage 1, **0 after Stage 2 (22/22)**, all original rows unchanged.
- This audit found and fixed a defect in the probe script itself: on a schema without a default for `workflows.id`, two holes were reported as PASS. The corrected probe counts only permission refusals (SQLSTATE 42501). Only the corrected `40_security_probes_rollback_only.sql` may be used on production.
- Needs your approval: running Stage 1 and Stage 2 on production.

### C2. Shared password of three test accounts is public (CRITICAL, OPEN: all three accounts still exist and are not banned, verified read-only 2026-12-21)
`apitest@example.com`, `neuromas.test.user@example.com`, `neuromas.test.user2@example.com` share a password that is in commits `9ae34605` and `e7a10307` of the public repository. Changing files does not remove it from history.
- Verified 2026-12-21 (read-only, approved): all three exist and are not banned. Roles: two `patient`, one without a profile. Last sign-ins: 2026-09-09, 2026-08-23, 2026-08-23. None is a clinician, so none can approve actions; but on today's rules any signed-in patient can forge records and change their role (C1).
- Fix (owner action): Supabase > Authentication > Users: delete the three accounts (or set new long passwords). Then confirm the old password fails.
- Release gate: must be done before go-live.

### H1. Clinician self-registration (API protected; database bypass until Stage 1)
- API (`backend/app/api/routes/auth.py`): clinician sign-up requires `CLINICIAN_INVITE_CODE` (constant-time compare); without a code it is refused outside development. Render has `CLINICIAN_INVITE_CODE` set (name verified, value not read).
- Bypass today: anyone can create an account directly against Supabase with the public publishable key and insert or update their own profile with `role = 'clinician'` (probe P12 and the legacy `profiles` policies). Stage 1 removes profile UPDATE and refuses `role = 'clinician'` on INSERT.
- Residual: the invite code is one shared secret. Anyone who has it can register as a clinician. For real clinicians, add manual approval (not built). Rotate the code after the review event.

### H2. Supabase Auth hardening (owner settings)
- Leaked-password protection: OFF on production (advisor). Supabase documents it as Pro plan and above, so on the free plan it cannot be turned on: accepted limitation. Instead set the minimum password length to 8 (matches the API). Steps: `SUPABASE_AUTH_HARDENING_CHECKLIST.md`.
- "Confirm email": not verified on production. The backend refuses production sign-up when it is off (it deletes the just-created account and returns 503), so leaving it off breaks sign-up rather than weakening it. Turn it on.
- URL configuration: Site URL and redirect URLs must be the Netlify address.

### H3. Backups (owner action, not proven)
- Free plan: no automatic backups, no point-in-time restore.
- Backup content and restore were proven on the test project through the SQL interface (all rows, password hashes, policies identical). The real `supabase db dump` route has never run (no network path from the assistant). Scripts for you: `backend/scripts/backup_rehearsal/`.
- Release gate: take the production backup and check it with the analyzer before Stage 1.

### Verified OK in this audit
- **Every API route requires a verified Supabase token.** JWKS signature, audience `authenticated`, issuer, `exp` and `sub` are required (`app/services/auth.py`). The five routes without a per-route dependency are protected at router level, or by a dependency on a separate line.
- **Patient isolation in the API.** Patient data is read with the caller's own token (`get_authed_client`), so database row security applies, plus server-side checks. Server-only writes use the service key only after the app has checked access.
- **CORS.** Explicit origins; `allow_credentials=False` (Bearer tokens, no cookies). Production refuses `*`, `http://` and trailing-slash or path origins at startup.
- **Rate limits.** Auth 10/min, workflow 6/min, chat 20/min, export 3/min per client; `TRUSTED_PROXY_COUNT=1` on Render. They are kept in memory per instance, which is correct for one instance.
- **Input limits.** Free text 5,000 characters, chat 2,000, query parameters bounded.
- **SQL injection.** All database access goes through the Supabase client or parameterised RPC. The one dynamic SQL is in migrations, quoted with `%I`.
- **XSS.** React escaping. The production content security policy allows connections only to `'self'` and the API origin (verified in the built output).
- **Logs.** Ids, states and error class names only (design rule in `main.py`); the frontend build scan found no secret values or key-shaped strings.
- **Secrets.** No current tracked file holds a secret (`git grep`). The frontend build refuses secret-like `NEXT_PUBLIC_*` names. Render stores secrets as variables (names checked, values never read).
- **Model loading.** Model files are loaded with a restricted unpickler (`app/ml/safe_load.py`), which fails closed.
- **Storage.** The app uses no Storage buckets. On the test project, a private bucket with no policies refused all reads and writes by users; that was tested in scripts but not yet run against the real API (`auth_storage_rehearsal.py`).

## 3. Fixed in this audit
- `backend/app/main.py`: API reference pages are off when `ENVIRONMENT=production`. Regression test `test_api_reference_pages_are_not_served_in_production` passes, and fails on the old code (checked).
- `backend/scripts/live_package/40_security_probes_rollback_only.sql`: the false-PASS defect (C1).

## 4. Dependency scan (run 2026-12-21)
- Frontend production dependencies: `npm audit --omit=dev`: 0 known vulnerabilities (0 low, 0 moderate, 0 high, 0 critical).
- Backend: `pip-audit -r backend/requirements.txt`: no known vulnerabilities.
These reflect the advisory databases at the time of the run only.

## 5. Not covered
Penetration test by a third party; CSRF (not applicable: no cookie sessions); a real attack on the deployed system; the Docker image's operating-system packages (not scanned).
