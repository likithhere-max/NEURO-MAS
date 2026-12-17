# Data and models: what each pipeline needs

The project has no patient data and no trained model for patients. It does not report an accuracy for any of them.
All commands run in `backend`.

## What each pipeline needs
| Pipeline | Data | Labels | Get it from | Serves |
|---|---|---|---|---|
| `uci-174` | 195 voice recordings, 22 MDVP measures | Parkinson vs healthy | archive.ics.uci.edu/dataset/174 | research validation only (only 8 healthy people: the serving trainer refuses it) |
| `uci-189` | 5875 rows, 42 subjects | derived from total UPDRS | archive.ics.uci.edu/dataset/189 | research validation only |
| `uci-470` | 756 rows of speech features | Parkinson vs healthy | archive.ics.uci.edu/dataset/470 | that format only |
| `uci-darwin` | tablet handwriting features | Alzheimer vs healthy | archive.ics.uci.edu/dataset/732 | that format only |
| `physionet-gait` | `.ts` foot-switch files | ALS, Huntington, Parkinson, control | physionet.org/content/gaitndd | gaitndd series only |
| `app-voice`, `app-gait`, `app-handwriting`, `app-tremor` | recordings made with this app | your diagnoses | your own ethically approved collection | the app's recordings |
| `symptoms` | `subject, diagnosis, <symptom text column>` | your diagnoses | your clinic | Diagnosis Agent |
| `risk`, `deterioration`, `medication_response` | `subject, outcome (0/1)`, one column per trend feature | real outcomes after the measurements | your follow-up records | Risk Agent / Monitoring |

Read each publisher's licence and terms yourself before downloading. Use only the publisher's page, no copies.

## Download UCI 174 and 189 (PowerShell, in `backend\ml\data`)
```
mkdir cache -Force
Invoke-WebRequest https://archive.ics.uci.edu/ml/machine-learning-databases/parkinsons/parkinsons.data -OutFile cache\parkinsons.data
Invoke-WebRequest https://archive.ics.uci.edu/ml/machine-learning-databases/parkinsons/telemonitoring/parkinsons_updrs.data -OutFile cache\parkinsons_updrs.data
```

## Check, train, register
1. `python -m ml.readiness uci-174 ml/data/cache/parkinsons.data` (and `uci-189 ...`). Fix every error; read every
   warning. It checks columns, labels, published counts, subjects per class and obvious leakage.
2. Train. Splits are always by subject, the same person is never in both training and test, and runs use a fixed seed.
   * published sets: `python -m ml.training.datasets physionet-gait <folder> --out runs/physionet-gait`
   * your app recordings: `python -m ml.training.datasets app-voice my.csv --data-kind real --out runs/app-voice`
   * outcomes: `python -m ml.training.labelled my.csv --subject subject --label outcome --task risk --time date --data-kind real --out runs/risk`
   * symptoms: `python -m ml.training.diagnosis visits.csv --subject subject --label diagnosis --symptoms symptoms --data-kind real --out runs/symptoms`
3. Read `model_card.json` (evaluation, calibration, missing values, later-subjects test).
4. `python -m ml.registry runs` says which folders the app would serve and why not the others.
5. Point the app at them: `RESEARCH_MODELS_DIR`, `DIAGNOSIS_MODEL_PATH`, `RISK_MODEL_PATH`,
   `DETERIORATION_MODEL_PATH` (see `backend/.env.example`).

The longer UCI 174/189 validation study is in `docs/phase6/FINAL_READINESS_REPORT.md`, section 8.

Internal cross-validation is not clinical validation. Before any model informs care it needs testing on a separate
group of patients and review by clinicians.

## Licences and published counts (publisher pages, checked 2026-12-12)
UCI 174, 189, 470 and DARWIN (732): CC BY 4.0. PhysioNet gaitndd 1.0.0: ODC-By 1.0 (PD 15, HD 20, ALS 13, control 16).
Cite the publisher in any result. The files could not be downloaded on the build machine, so their integrity has not
been re-checked here.

## Medication response
`python -m ml.training.response exposures.csv readings.csv --metric <name> --better lower|higher --min-change <x> --out mr.csv`
The minimum meaningful change has no default: a clinician chooses it. The result is an association in your records,
not proof that a medicine caused a change.

Model cards, drift and rollback: `MODEL_CARDS.md`. Measurement definitions: `SIGNAL_FEATURES.md`.

## One command to download and check
`python scripts/get_datasets.py list` shows the official sources and licences; `python scripts/get_datasets.py all-small`
downloads and records hashes under `ml/data/cache/` (git-ignored). Status: `DATASET_ACQUISITION_REPORT.md`.
