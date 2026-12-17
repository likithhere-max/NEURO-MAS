# Autonomous build master ledger (2026-12-13)

**SYNTHETIC / RESEARCH / DEMONSTRATION.** Resume from this file.

| ID | Work | Status |
|---|---|---|
| 1 | Source backup and baseline tests | DONE |
| 2 | Synthetic data engine and 14 datasets | DONE |
| 3 | 10 research models, gates, cards | DONE (CPU) |
| 4 | Clinician research endpoint, structured intake features, registry and sandbox APIs | DONE |
| 5 | Models page, research panels, phone layout, print | DONE |
| 6 | Tests, browser flows, reproduction, documents | DONE |
| 7 | Symptom and course calibration (temperature scaling) | DONE |
| 8 | Escalation model rebuilt on a frozen test cohort | DONE; recall still poor (0.61) |
| 9 | Neural course model compared and promoted; numpy serving, rollback | DONE (CPU) |
| 10 | Independent synthetic stress test | DONE; text reader misses most symptoms in new wording |
| 11 | Diagnosis, Monitoring and Orchestrator research views | DONE (clinician only, off by default) |
| 12 | Models page: calibration, reliability, evaluation, comparison, history, hardware | DONE |
| 13 | Device selection, memory handling, benchmark, GPU batch file | DONE; tested on CPU only |
| G | Any run on the RTX 3070 | NOT RUN (not reachable from the build environments) |
| T | Improve the symptom text reader, then re-test on wording written by someone else | DONE; recall 17% to 55%, target 95% NOT met |
| 14 | Escalation with weekly history, new sealed cohort, ceiling analysis | DONE; 66% recall, 57% precision; targets unreachable on this data |
| 15 | Course model retrained for gaps, noise and short histories | DONE |
| 16 | Recording quality checks, unfamiliar-input refusal | DONE; synthetic signals only |
| 17 | Model registry and clinician-only monitoring endpoint | DONE |
| 18 | Agent failure injection and two fixes | DONE |
| 19 | Mixed-picture refusal in the pattern model | PARTIAL; still answers 38% of jumbled descriptions |
| N | Sentence-embedding reader; accessibility audit; load test | NOT DONE |
| K | Research-use consent separate from external-AI consent | OWNER DECISION (needs a migration) |
| R | Real data, clinical review, live checks, deployment | BLOCKED or OWNER ACTION (`PRE_DEPLOYMENT_MASTER_LEDGER.md`) |

Model-quality sprint: rules in `EXPERIMENT_PROTOCOL.md`, results in `MODEL_TRAINING_REPORT.md`, hardware in
`HARDWARE_REPORT.md`. Added `backend/ml/research/{calibration,escalation,gru_numpy,hardware,benchmark,
progression_neural,independent,independent_eval,history}.py` and `backend/tests/test_model_quality.py`.
The GPU batch file of the first build did not install the app's packages and would have stopped with an import
error on Windows. It does now; it has still not been run there.

Failed along the way and fixed: spiral simulator too easy (accuracy 1.000, now 0.775); escalation model below the
quality gate (ROC-AUC 0.60; see its development note); two missed symptom phrases; research output was first
attached to agent results, which patients can read, so it moved to a clinician-only endpoint that stores nothing.

## Files
New: `backend/ml/synthetic/`, `backend/ml/research/`, `backend/ml/research_artifacts/`,
`backend/app/services/{synthetic_research,symptom_features,model_registry,research_sandbox}.py`,
`backend/scripts/run_gpu_training.bat`, `backend/tests/test_synthetic_{engine,research}.py`,
`frontend/components/{NavBar,ResearchPanel}.tsx`, `frontend/tests/research.test.tsx`, three documents in `docs/`.

Changed: config, data-intake, research-model routes,
`expected_routes.json`, `.env.example`, ignore files, `lib/api.ts`, layout, Models page, analysis page,
MonitoringPanel, `globals.css`, `e2e/run.py`, `e2e/server.py`, `tests/password.test.tsx` (one added mock; no assertion
changed), and the documents in `docs/`.

## Resume commands
```
cd backend
pip install -r requirements-dev.txt
python -m pytest -q -n 4                      # -n needs pytest-xdist; drop it otherwise
python -m ml.synthetic.build --out data/synthetic/generated
python -m ml.research.train --data data/synthetic/generated --out ml/research_artifacts
python -m ml.research.progression_neural      # needs PyTorch
python -m ml.research.independent_eval && python -m ml.research.history
cd ../frontend && npm ci && npx tsc --noEmit && npm test && npm run build
# browser flows: python e2e/server.py, npm start in frontend, then python e2e/run.py
```
To see research output on patient screens, add `SYNTHETIC_RESEARCH_ENABLED=true` to `backend/.env` and restart.
