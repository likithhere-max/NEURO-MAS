# FINAL_TEST_REPORT.md: run on 2026-12-21 against the release candidate (`5d7a7fd` + this audit's changes)

Every number below comes from a run in this session. Nothing is carried over from earlier reports unless marked.

## Backend (Python 3.13, `backend/.venv`)
| Suite | Command | Result |
|---|---|---|
| Main suite: unit, API, auth, authorization, agents, orchestrator, ML, RAG, notifications, security, deployment guards | `pytest tests --ignore=tests/local_db` | **1345 passed, 47 skipped, 0 failed** (10 min 37 s) |
| Local database: real PostgreSQL 16 + PostgREST, full migration set, real HTTP API, server-controlled results, access rules, e-mail flow | `POSTGREST_BIN=... pytest tests/local_db` | **82 passed, 0 skipped, 0 failed** (1 min 13 s) |
| Migration package | `tests/test_live_package.py` (in the main suite) + `build_live_package.py --check` | pass, OK |
| Backup rehearsal scripts (synthetic) | `pytest backend/scripts/backup_rehearsal/tests` | **36 passed** |
| Coverage of `app/` | `--cov=app` | **NOT MEASURED**: a coverage run was started but stopped at 25% after about 9 minutes (coverage roughly quadruples the 10-minute run). No percentage is claimed. |

Why the 47 skip (none hides a failure):

| Tests | Reason skipped | Count |
|---|---|---|
| `tests/rls_live/test_rls_matrix.py` | needs credentials of a live Supabase project (`NEUROMAS_RLS_TEST_*`) | 22 |
| `tests/test_live_database.py` | live database credentials not provided | 18 |
| `tests/test_api.py` | live Supabase + Gemini, opt-in (`NEUROMAS_LIVE_TESTS=1`; it writes real rows) | 4 |
| `test_model_quality.py`, `test_synthetic_research.py` | need PyTorch (research tooling only; not in the server's requirements) | 3 |

The live RLS behaviour these skipped tests target was instead checked with the 22-probe script on the real Supabase test project (22/22 after Stage 2; `DATABASE_MIGRATION_RUNBOOK.md`).

The first run in this session (1343 passed, 47 skipped, 0 failed) started before the `main.py` change. The figures above are from the re-run on the final code.

## Frontend (Next.js, Node, `frontend/`)
| Check | Result |
|---|---|
| Unit and component tests (`vitest run`: 16 files, including login, password, caregivers, agent pipeline, error states, abstain/insufficient states) | **90 passed, 0 failed** |
| Type check (`tsc --noEmit`) | clean |
| Production build, Netlify mode, `NEXT_PUBLIC_API_BASE_URL=https://neuro-mas-api.onrender.com/api/v1` | success (29 routes) |
| Build guard: URL without `/api/v1` | refused, as designed |
| Secret scan of the build (`scan_frontend_build.py`) | PASS: production API address built in; no secret values, key-shaped strings or localhost addresses |
| Content security policy in the build | `connect-src 'self' https://neuro-mas-api.onrender.com` |
| Browser test (console errors, responsive layout) | **NOT TESTED** this session (no browser run against a deployed API) |

## Security and dependencies
| Check | Result |
|---|---|
| Probes on real Supabase test project (2026-12-20) | 13 → 10 → **0 failures** across Stage 1 and 2; data identical |
| Regression: API reference pages hidden in production | 2 tests pass; the production case fails on the old code (verified) |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `pip-audit -r requirements.txt` | no known vulnerabilities |

## Performance and resources
- Backend peak memory with every model bundle loaded: about 225 MB (local; Render free limit 512 MB). Not measured in the container.
- No load test.

## Not executed (by design or blocked)
Real CLI backup; real Auth/Storage API rehearsal; Docker build; Netlify deploy; `live_validation.py` against production; browser end-to-end on the deployed site. See `KNOWN_LIMITATIONS.md`.

## Added 2026-12-22: rollback rehearsal on real Supabase (test project)
Rollback 2 → probes 12/22 (10 failures); Rollback 1 → 9/22 (13 failures, the original state); every original row identical; Stage 1 re-applied → 12/22; Stage 2 re-applied → **22/22**; data identical. Evidence: `docs/evidence/real_supabase_rehearsal_2026-12-20/probe_reports.txt`.
