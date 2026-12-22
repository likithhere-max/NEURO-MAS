# CONTINUATION: how to resume

> **Newest state (22 Dec 2026, 21:35 IST).** Work branch `release/ai-layer-2026-12-22`; deployed `a606f3c` (branch `release/public-ai-layer`). Next: footage from `record-live\footage` on the PC → read `report.json` → `/home/claude/video/edit/build.py` and `sound.py` → check the AI-off switch on the hosted server → complete FINAL_RELEASE_STATUS.md. All synthesis and retrieval holdouts are now development data; `verifier_holdout_2.json` is still unopened.

- Branch `research/gap-verification-2026-12-22`: local only, never pushed. Production `c768b9f`; undeployed remediation base `4074c5b`.
- Sprint commits: from `a9c6835` (second holdout frozen) to the tip (`git log --oneline a9c6835^..`).
- Tools: PostgREST 12.2.3 at `/home/claude/tools/postgrest/postgrest`; PostgreSQL 16; Chrome at `/usr/bin/google-chrome`.
- **Holdouts.** `holdout_2026_12_22/` and the retrieval half of `holdout_2026_12_22_v2/` are now development data. **`verifier_holdout_2.json` has not been opened: keep it closed** until the live AI run.

## All checks (from `backend/`)
```
POSTGREST_BIN=/home/claude/tools/postgrest/postgrest bash scripts/release_check.sh
```
Runs, in order: full backend suite with the local database, RLS matrix, API end-to-end, offline gold set, type check, frontend tests, browser journey, production build. Exit codes: `docs/release/evidence/release_check_summary.txt`.

## Evaluations
```
.venv/bin/python scripts/holdout_eval_v2.py verifier|retrieval [--proposals] --json out.json
.venv/bin/python scripts/retrieval_failure_analysis.py
POSTGREST_BIN=... .venv/bin/python scripts/route_blocking_bench.py --label x --json out.json
.venv/bin/python scripts/live_eval.py --plan | --self-test | --run        # --run needs a development key: LIVE_EVALUATION.md
```
Next: REMAINING_GAPS.md (A1, A3, A7). The owner decisions of 22 Dec (consent option B, fixed template) are implemented: OWNER_DECISION_AI_CONSENT.md.
