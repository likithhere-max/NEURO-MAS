# Rollback runbook

> **Current release `a606f3c`, previous `c768b9f`.** To stop only the AI: `AI_PROCESSING_ENABLED=false` and a redeploy (about two minutes); the app keeps working with fixed text. `c768b9f` does not know that switch: there, use `EXTERNAL_PROCESSING_MODE=disabled`.

The release adds no migration, so rollback is code and configuration only.

| Layer | Rollback | Time |
|---|---|---|
| Backend | Render → service `neuro-mas-api` → Deploys → redeploy the last good deploy (currently `c768b9f`), or set the deploy branch back to `c768b9f` | minutes |
| Backend, partial | Set `AI_OUTPUT_VERIFICATION_ENABLED=false`. The deterministic layer stays; the model is never called | one environment change and a restart |
| Frontend | Netlify → `nuromass` → Deploys → "Publish deploy" on the previous build | minutes |
| Database | Nothing to undo (no schema change). Verification results already written live inside `workflows.result_json`, and older code ignores the key | — |
| Knowledge base | Proposals were never activated; nothing to undo | — |
| Local discard | `git branch -D research/gap-verification-2026-12-22` (`deploy/prep-2026-12-20` at `4074c5b` is untouched) | — |

## Compatibility
- **New code reading old rows:** a run without `verification` is shown as "not checked", never as passed. Tested in the frontend tests.
- **Old code reading new rows:** the extra `verification`, `narrative_context` and `gap_recognition` keys are ignored.
- **Old code and the consent settings:** leave `REQUIRE_PATIENT_CONSENT=true` and `SYMPTOM_READER_FALLBACK=true` in place. `c768b9f` understands both, so patients without consent stay protected. Removing them brings back sending without consent.
- **What a rollback loses:** checking who recorded a consent, re-reading it before each request, `AI_CONSENT_VALID_FROM`, and the fixed template. The old version shows model-written text without a second check to patients whose flag is true. To stop all AI calls during a rollback, set `EXTERNAL_PROCESSING_MODE=disabled`.
- **Optional phase 13 migration**, if it was applied: it can stay. To remove it, run `rollback_phase13_consent_guard.sql`.

## After a rollback
Re-run the post-deploy checks in DEPLOYMENT_RUNBOOK.md §4 with the fictional LIVETEST accounts.
