# PRODUCTION_READINESS_AUDIT.md: NEURO-MAS, audited 2026-12-21 for a 22 December release

Scope: whole repository at `deploy/prep-2026-12-20` `5d7a7fd` (+ this audit's uncommitted changes), the live Render and Netlify services and Supabase advisors (read-only), and the real Supabase test project.
Not re-audited without new evidence: components with green tests and earlier reports (orchestrator internals, ML evaluation), which were checked against the tests only.

## 1. Git state (verified)
- Your PC: checked-out branch `expo/ready-2026-12-23` (`4858dfe`). It shows 690 "modified" files, but that is file-mode and line-ending noise from the VM mount: with `core.fileMode=false` and CRLF ignored there are **0 real changes**. No uncommitted work exists.
- `deploy/prep-2026-12-20` = `5d7a7fd` on both PC and the assistant's copy. Not on GitHub. `main` `156207c`, `phase2/advanced-ml-hardening` `329b31c` (what Render and Netlify run).
- Remote: `github.com/likithhere-max/neuro-mas` (public).

## 2. Findings by severity

### Critical (release blockers; all need owner action or approval)
| ID | Finding | Where fixed / what is needed |
|---|---|---|
| C1 | Live database lets signed-in users forge clinical records and escalate roles (13 holes) | Stage 1 + Stage 2; validated 22/22 on real Supabase. ⛔ run on production |
| C2 | Three test accounts with a password published in Git history: **all three still exist on production, none banned** (read-only check 2026-12-21) | ⛔ delete or re-password |
| C3 | No production backup exists (free plan: no automatic backups) | ⛔ take and check the backup before Stage 1 |

### High
| ID | Finding | Status |
|---|---|---|
| H1 | Clinician role can be self-assigned directly via Supabase until Stage 1 | closed by Stage 1 (probe P12) |
| H2 | "Confirm email" unverified; password minimum not aligned; leaked-password protection OFF (Pro-plan feature) | ⛔ `SUPABASE_AUTH_HARDENING_CHECKLIST.md` |
| H3 | Render Auto Sync and Auto-Deploy ON for the old branch; Netlify Git auto-publish ON | ⛔ turn off before any push |
| H4 | Render missing `FRONTEND_URL` and `SERVER_CONTROLLED_RESULTS` (the new backend refuses to start without `FRONTEND_URL`) | ⛔ set before deploy |
| H5 | Real CLI backup route, first Docker build on Render, and a real Netlify deploy have never been executed | remaining verification |

### Medium
- No outbound alerting (`NOTIFICATION_CHANNEL=none`): emergency escalation is in-app only.
- Render (Oregon) and Supabase (Mumbai) in different regions.
- `match_knowledge_chunks` definition not in the repository; mutable `search_path`.
- `patient_copilot_agent` registered and listed but never scheduled or tested.
- The probe script false-PASS defect: **fixed** (2026-12-20).

### Low
- API reference pages public in production: **fixed** in this audit.
- `vector` extension in `public` (advisor); leave for now.
- Old `persisting` workflows from the October backend.

## 3. Seven-agent validation
The code has ten agents plus an orchestrator. Mapping of the names you gave:

| Your name | In the code | Tests (files referencing it) | What the tests cover | Needs clinician validation |
|---|---|---|---|---|
| Data Collection | `data_intake_agent` (+ `symptom_extraction`, report intake/OCR) | 8 (+2) | parsing, limits, redaction, failure → degraded result | report reading |
| Diagnosis | `neuro_diagnostic_agent` + `knowledge_agent` (RAG) | 11 + 12 | model loading (restricted unpickler), abstention, retrieval fallback | yes |
| Monitoring | `signal_analysis_agent`, `longitudinal_agent`, `services/model_monitor`, monitoring routes | 6 + 11 | change classification, medication-response, OOD | thresholds are provisional |
| Treatment | `medication_safety_agent`, `personalization_agent` (+ DDI, dose check, openFDA) | 25 + 2 | interactions, dose reference, actions needing approval | yes (pharmacist) |
| Notifier | `services/notifier`, `notification_dispatch`, `notification_service` | 2 + 5 | state machine, retries, idempotency, SMTP in tests only | — (channel off in production) |
| Orchestrator | `app/orchestrator/orchestrator.py` (dependency graph, concurrency, deadline, consensus) | 10 | layering, timeouts, failed agent → degraded mode, idempotent persistence | consensus thresholds |
| Chat | `services/chat_assistant.py` (+ LLM provider). The registered `patient_copilot_agent` is **not used** | 5 | rate limit, length limits, refusal of clinical claims, Gemini fallback | wording |
| also | `emergency_escalation_agent`, `risk_stratification_agent` | 26, 36 | red-flag detection runs first, escalation marks the workflow, risk cannot be lowered by the model | **yes, highest priority** |

All of these run inside the backend suite (`FINAL_TEST_REPORT.md`), against fakes and synthetic data. A full assessment through the real API and a real database ran in the local-database suite. None of this says anything about clinical accuracy.

## 4. Configuration (read-only, 2026-12-21)
- Render: Docker, `./backend/Dockerfile`, health check `/health`, free plan, Oregon, one instance, deploy `329b31c` live since 23 Oct. Memory needed by the new backend: about 225 MB measured locally (limit 512 MB).
- Netlify: `nuromass`, Next.js plugin, `netlify.toml` in `frontend/` (build `npm run build`, publish `.next`, Node 22, `noindex`). The build guard refuses missing, non-https, localhost or non-`/api/v1` API URLs and secret-like public variables: verified.
- Supabase production: Postgres 17.12, advisors: 3 warnings (function search path, extension in public, leaked-password protection off).
- CI: `.github/workflows/backend-ci.yml` exists; not run here (no GitHub Actions access).

## 5. Verdict
See `RELEASE_CANDIDATE_REPORT.md`.
