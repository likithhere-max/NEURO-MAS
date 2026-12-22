# ENVIRONMENT_VARIABLES_CHECKLIST.md

Names only. Never write a value into Git, a document or chat. Source of truth for names: `backend/app/core/config.py` (read 2026-12-21).

## Render `neuro-mas-api` (backend)
| Variable | Production value / rule | Secret | On Render now (names, 2026-12-21) |
|---|---|---|---|
| `ENVIRONMENT` | `production` (turns on the startup guard, hides API reference pages) | no | present |
| `SUPABASE_URL` | `https://cnopzywbjkhkcgqyunpu.supabase.co` | no | present |
| `SUPABASE_PUBLISHABLE_KEY` | publishable key of `neuro-mas` | no (public) | present |
| `SUPABASE_SECRET_KEY` | secret key of `neuro-mas` | **yes** | present |
| `GEMINI_API_KEY` | Google AI key | **yes** | present |
| `CLINICIAN_INVITE_CODE` | long random code; share only with real clinicians | **yes** | present |
| `CORS_ORIGINS` | `["https://nuromass.netlify.app"]`: JSON list, https, no trailing slash (startup refuses otherwise) | no | present (value not readable) |
| `FRONTEND_URL` | `https://nuromass.netlify.app` (password-reset links; startup refuses if missing) | no | set 2026-12-22 |
| `SERVER_CONTROLLED_RESULTS` | `true` (needs Stage 2; production default is server-controlled anyway, set it explicitly) | no | set 2026-12-22 |
| `ALLOW_UNVERIFIED_EMAIL_SIGNUP` | `true`: owner decision 2026-12-22, Supabase "Confirm email" stays OFF; users sign in at once. Default `false` refuses sign-up (503) when Supabase hands out a session | no | set 2026-12-22 |
| `TRUSTED_PROXY_COUNT` | `1` (Render's proxy; rate limits use the real client address) | no | present |
| `LOG_LEVEL` | `INFO` | no | optional |
| `OPENFDA_ENABLED` | `true` (drug-label lookups; leave `false` to stay offline) | no | optional |
| `NOTIFICATION_CHANNEL` | `none` (default). `smtp` would need `SMTP_HOST`, `SMTP_FROM`, `SMTP_USERNAME`, `SMTP_PASSWORD` (secret) | SMTP password: yes | not set: **no e-mail or SMS alerts are sent** |
| `AUTO_CONFIRM_EMAIL` | must be unset or `false` (refused in production) | no | not set (correct) |
| `RATE_LIMIT_REDIS_URL` | unset is fine for one instance | yes if set | not set |
| `GEMINI_DEFAULT_MODEL`, `GEMINI_EMBEDDING_MODEL`, `LLM_PROVIDER`, `EXTERNAL_PROCESSING_MODE`, `REQUIRE_PATIENT_CONSENT` | defaults (`template` provider; `redacted` external processing) | no | defaults |

Startup guard verified by tests: production refuses to start without the Supabase settings or `FRONTEND_URL`, and refuses `*`, `http://`, trailing-slash or non-JSON `CORS_ORIGINS`.

## Netlify `nuromass` (frontend)
| Variable | Value | Secret |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `https://neuro-mas-api.onrender.com/api/v1` (must end with `/api/v1`; on Netlify the build refuses otherwise; verified 2026-12-21) | no, it is public |
| anything else | **nothing**: the browser never needs a Supabase or Gemini key; the build refuses `NEXT_PUBLIC_*` names that look secret | — |

## Supabase `neuro-mas` (dashboard settings, not variables)
- Authentication > Email: **Confirm email ON** (the backend refuses production sign-up when it is off).
- Leaked-password protection: OFF; needs the Pro plan (Supabase docs). On free: set minimum password length 8 instead (`SUPABASE_AUTH_HARDENING_CHECKLIST.md`).
- URL configuration: Site URL `https://nuromass.netlify.app`; redirect URL exactly `https://nuromass.netlify.app/reset-password`.
- Legacy `anon` / `service_role` JWT keys: disable if the new key types are in use everywhere (⛔ credential change: check first that Render uses the new types).
