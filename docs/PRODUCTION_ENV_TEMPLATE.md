# Production environment variables: names, meaning, where they go

**No value appears in this file.** Never paste a real value into Git, chat, an issue, a screenshot or a report.

## Public (Netlify; visible to every visitor)
| Name | Example shape | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `https://<service>.onrender.com/api/v1` | The only variable the frontend needs. Build fails if not `https`, if it points at localhost, or does not end in `/api/v1`. |

Do not create any other `NEXT_PUBLIC_*` variable. The build refuses names that look like secrets.

## Backend-only secrets (Render; `sync: false`)
| Name | Where it comes from | Notes |
|---|---|---|
| `SUPABASE_URL` | Supabase > Project Settings > API | Not secret, but kept with the others. |
| `SUPABASE_PUBLISHABLE_KEY` | Supabase > API Keys (`sb_publishable_...`) | Used to check the user's own token. |
| `SUPABASE_SECRET_KEY` | Supabase > API Keys (`sb_secret_...`) | **Server only.** Writes results; never in the frontend. Create a **new** one for production. |
| `GEMINI_API_KEY` | Google AI Studio | Server only. New key, restricted to the Gemini API. Optional: without it the app uses non-AI paths. |
| `CLINICIAN_INVITE_CODE` | You choose a long random string | Needed to create a clinician account in production. Share only with clinicians. |

## Backend settings (Render; not secret)
| Name | Production value | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | Turns on the safety checks. |
| `FRONTEND_URL` | `https://<your-site>.netlify.app` | Password-reset links point here. Must be `https`. |
| `CORS_ORIGINS` | `["https://<your-site>.netlify.app"]` | JSON list, only your site. |
| `CORS_ORIGIN_REGEX` | empty | Optional anchored `^https://...$` pattern for deploy previews of your site. |
| `SERVER_CONTROLLED_RESULTS` | `true` | Production refuses `false`. Needs migration phase 12. |
| `TRUSTED_PROXY_COUNT` | `1` | Render has one proxy in front. |
| `EXTERNAL_PROCESSING_MODE` | `redacted` (default) | Production refuses `unredacted`. |
| `REQUIRE_PATIENT_CONSENT` | `true` (owner decision, 22 Dec 2026) | Always together with `SYMPTOM_READER_FALLBACK=true`. See `release/DEPLOYMENT_RUNBOOK.md`. |
| `LOG_LEVEL` | `INFO` | `WARNING` is quieter. |
| `OPENFDA_ENABLED` | `true` or `false` | Only medicine names are sent. |
| `NOTIFICATION_CHANNEL` | `none` | Leave off until mail settings and policy are decided. |
| `RATE_LIMIT_REDIS_URL` | empty | Only if you run more than one instance. |
| `AGENT_TIMEOUT_SECONDS`, `WORKFLOW_DEADLINE_SECONDS` | `60`, `120` (defaults) | |
| `SYNTHETIC_RESEARCH_ENABLED` | `false` | Shows the labelled synthetic-data research panel; keep off for a real-patient setting. |
| Mail (`SMTP_*`) | only if notifications are turned on | Secrets: enter in Render only. |

## Local only (never on Render or Netlify)
`AUTO_CONFIRM_EMAIL`, open clinician sign-up, `ENVIRONMENT=development`. Production refuses or ignores them.

## Files
`backend/.env.example` and `frontend/.env.local.example` list names with placeholders only. A test checks they contain no key-shaped text.
