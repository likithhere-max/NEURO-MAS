# Model cards

**No model here may be used to diagnose, predict or change treatment for a real patient.** None is clinically
reviewed or validated. No model has been trained on real data since the two demos below: the dataset sites could not
be reached and no project patient data exists. Eleven research models were trained on SYNTHETIC data on 2026-12-13.

## Models that exist (research demo only; not part of the patient workflow)
Trained earlier in the project on public data. Figures are copied from their metadata files and were not reproduced
in this sprint. Served only by the demo (ML Lab) routes; files are hash-checked against `ml/models/MANIFEST.json`.

### parkinsons_demo_classifier
UCI 174 (CC BY 4.0), 22-measure voice format, random forest on 10 features, leave-one-subject-out, 32 subject ids in
the metadata (the publisher's page says 31 people). Accuracy 0.774, precision 0.828, recall 0.884, F1 0.855,
ROC-AUC 0.794. **Specificity about 0.44 (21 of 48 healthy recordings): it calls most healthy recordings Parkinson.**
Very few healthy people; lab microphones; the app's voice measurements are not these features.

### parkinsons_risk_classifier
UCI 189 (CC BY 4.0), voice telemonitoring, logistic regression, 10-fold split by subject. Accuracy 0.630, precision
0.514, recall 0.598, F1 0.553, ROC-AUC 0.640, specificity about 0.65. **Close to weak.** The target (3 UPDRS points)
is an illustrative threshold, not a clinical one, and UCI 189 contains only people with Parkinson's.

## Readiness
| Model | Readiness |
|---|---|
| Two demo classifiers | demonstration only; not for patients |
| Every other real-data model | does not exist (blocked: no data) |

## Models not trained
| Task | Why not | Exactly what is needed | Code ready |
|---|---|---|---|
| Diagnosis from symptoms | no labelled visits | visits CSV with subject, clinician diagnosis, symptom text; enough subjects per class | `ml.training.diagnosis` |
| Risk | no outcomes | follow-up CSV: features measured before a real, dated outcome | `ml.training.labelled --task risk` |
| Deterioration | no outcomes | same, with a clinician-defined deterioration event | `ml.training.labelled --task deterioration` |
| Medication response | no exposure and outcome records | `exposures.csv`, `readings.csv`, and a clinician-chosen minimum meaningful change | `ml.training.response` then `labelled` |
| Voice (app) | no consented recordings from this app | recordings plus clinical labels | `ml.training.datasets app-voice` |
| Gait / tremor (app) | same | same, phone sensor recordings | `app-gait`, `app-tremor` |
| Handwriting (app) | same | spiral drawings plus labels | `app-handwriting` |
| UCI 470, DARWIN, PhysioNet gait | files not available on the build machine | download from the publisher (`DATA_READINESS.md`) | adapters in `ml.training.datasets` |

A model trained on a public set only accepts that set's measurements. It is a research benchmark, not an app feature.

## Operating a trained model
Each run folder holds the model, `model_card.json` (metrics, calibration, baseline score, seed) and a data hash.
`python -m ml.registry runs` lists what would be served; `GET /api/v1/model-health` shows what is loaded;
`python -m ml.drift runs/<name> recent.csv` warns when new inputs differ from training (at least 50 rows).
Rollback: keep every run folder, and point the `*_MODEL_PATH` variable back to the previous one, then restart.

## Models trained on synthetic data (2026-12-13)
**SYNTHETIC / RESEARCH / DEMONSTRATION.** For patient data they run only if `SYNTHETIC_RESEARCH_ENABLED=true` and a
clinician opens the screen. Results are computed on request, never stored, and cannot set, lower or clear a risk,
alert or recommendation. Each folder in `backend/ml/research_artifacts/` holds the full card (data hashes, settings,
per-class results, reliability); scores are in `MODEL_TRAINING_REPORT.md`. All were trained on a CPU.

| Model | Version | Algorithm | Calibration | Used where | Read this first |
|---|---|---|---|---|---|
| A. Symptom pattern | 1.3.0 | logistic regression, with a mixed-picture check | temperature | Diagnosis Agent research view | still answers 38% of jumbled descriptions; text reader finds 55% of symptoms in unseen sentences |
| B. Symptom course | 1.1.0 | logistic regression | temperature | Monitoring Agent, other metrics and rollback | accuracy 0.777 |
| B2. Symptom course, neural | 1.1.0 | 2-layer GRU | temperature | Monitoring Agent, 0-10 severity, 16+ weeks | 0.911; 0.828 on a different simulator |
| C. Change from baseline | 1.1.0 | gradient boosting | sigmoid | Monitoring Agent | on new dynamics precision 0.24, recall 0.44 |
| D. Escalation pattern | 1.2.0 | logistic and boosting average | none needed | Monitoring Agent | misses 34% of warning windows; 43% of alerts are false |
| E. Profile clustering | 1.1.0 | k-means | - | sandbox only | weak groups |
| F. Medication response | 1.1.0 | logistic regression | sigmoid | sandbox only, never for a patient | medication decisions are out of scope |
| G. Voice, gait, spiral, tremor | 1.1.0 | various | sigmoid | sandbox only | inputs are not the app's measurements |

**Intended use:** software research and demonstration. **Not for:** diagnosis, triage, prognosis, medication or any
decision about a person. **Not evaluated:** real people, any age, sex, language or device subgroup.

The Orchestrator combines the Diagnosis and Monitoring research views for the clinician. It reports what was raised
and what gave no answer, and states that silence is not reassurance.

**Rollback:** `python -m ml.research.registry rollback <task>` restores the model a promotion replaced (archived in
`research_artifacts/_archive/`). Listing a task in `research_artifacts/RETIRED.json` switches it off; for
`progression_gru` the logistic course model takes over. Details and test data: `QUALITY_REPORT_2026-12-13.md`.
