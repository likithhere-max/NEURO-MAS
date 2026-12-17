# Model training report (model-quality sprint, 2026-12-13)

> **Superseded in part:** the symptom reader, escalation, symptom-course and pattern models changed later the same
> day. Current figures are in `QUALITY_REPORT_2026-12-13.md`; the sections below describe the earlier sprint.

**SYNTHETIC / RESEARCH / DEMONSTRATION. Every number below measures how well a model recovers a simulator's rules.
None is clinical accuracy. No model is clinically validated.**

The rules for this sprint were written before the experiments: `EXPERIMENT_PROTOCOL.md`, including what was changed
after seeing results. Hardware: everything here ran on a CPU (`HARDWARE_REPORT.md`). No GPU was used.

## Test data
Symptom, course and escalation models are tested on **frozen cohorts** (seed 55440171; 3,000 symptom patients, 1,500
weekly series) that nothing was fitted, selected or thresholded on. The other models keep their held-out patients
from the development cohort. Choosing the calibration method, features or thresholds never used a test row.

## P1. Symptom calibration
**Cause:** the model itself was well calibrated; the one-vs-rest sigmoid step added afterwards flattened its scores.

Compared by 5-fold patient-grouped cross-validation on the calibration patients only:

| Method | Brier | Log loss | Calibration error | Class-wise error |
|---|---|---|---|---|
| none | 0.264 | 0.539 | 0.019 | 0.013 |
| sigmoid | 0.371 | 0.786 | 0.235 | 0.045 |
| isotonic | 0.372 | 0.932 | 0.160 | 0.029 |
| temperature | 0.263 | 0.538 | 0.016 | 0.013 |

Temperature scaling was chosen (by a very small margin over no calibration).

| | Previous release | Now |
|---|---|---|
| Calibration error | 0.234 (old test patients) | 0.027 (frozen) |
| Multiclass Brier | 0.382 | 0.298 |
| Accuracy | 0.794 | 0.791 |
| Answered / right when answered, all fields | 80% / 0.864 | 92% / 0.828 |
| Answered / right when answered, from text | 58% / 0.776 | 70% / 0.754 |

**Trade-off to know:** the model now answers more cases and is right slightly less often when it does. The threshold
(0.46) targets 0.85 on calibration patients; raise `SYMPTOM_TARGET_ACCURACY` to answer less.
From free text the calibration error is 0.073, and 0.108 on the harder cohort: scores from text are less trustworthy.

Reliability on the frozen cohort:

| Score band | Mean score | Share right | Cases |
|---|---|---|---|
| 0.2-0.3 | 0.273 | 0.111 | 27 |
| 0.3-0.4 | 0.362 | 0.350 | 117 |
| 0.4-0.5 | 0.454 | 0.523 | 195 |
| 0.5-0.6 | 0.550 | 0.515 | 260 |
| 0.6-0.7 | 0.652 | 0.588 | 257 |
| 0.7-0.8 | 0.750 | 0.717 | 269 |
| 0.8-0.9 | 0.854 | 0.838 | 390 |
| 0.9-1.0 | 0.973 | 0.958 | 1485 |

The course model had the same defect (error 0.119). It now uses temperature scaling: error
0.028, accuracy 0.777.

## P2. Escalation, rebuilt
Question: does a simulated escalation step start in the 4 weeks after the window?

Feature set and algorithm, 5-fold patient-grouped cross-validation on training patients only:

| Features | Algorithm | PR-AUC | sd |
|---|---|---|---|
| severity_and_all_context | hist_gradient_boosting | 0.625 | 0.035 |
| severity_and_all_context | logistic_regression | 0.622 | 0.028 |
| context_only | logistic_regression | 0.619 | 0.031 |
| severity_and_all_context | random_forest | 0.615 | 0.026 |
| context_only | hist_gradient_boosting | 0.611 | 0.034 |
| context_only | random_forest | 0.610 | 0.033 |
| severity_and_adherence | hist_gradient_boosting | 0.608 | 0.033 |
| severity_and_adherence | logistic_regression | 0.605 | 0.025 |
| severity_and_adherence | random_forest | 0.600 | 0.025 |
| severity_and_sleep_hours | hist_gradient_boosting | 0.210 | 0.026 |
| severity_and_sleep_hours | random_forest | 0.207 | 0.033 |
| severity_and_sleep_hours | logistic_regression | 0.192 | 0.015 |
| severity_only | hist_gradient_boosting | 0.148 | 0.013 |
| severity_only | logistic_regression | 0.146 | 0.012 |
| severity_and_activity_minutes | hist_gradient_boosting | 0.145 | 0.011 |
| severity_and_activity_minutes | logistic_regression | 0.144 | 0.012 |
| severity_and_activity_minutes | random_forest | 0.143 | 0.012 |
| severity_only | random_forest | 0.141 | 0.014 |

The top five are within 0.015 of each other, about half a standard deviation: the choice between them is not
meaningful. What matters is that sleep and adherence are needed (severity alone is near the event rate).

Calibration: `none` (the classifier's own scores were already best). Calibration error of the alert
score on the frozen cohort: 0.012.

**Frozen test, alert threshold 0.155** (chosen on selection patients to maximise F2), event rate 7.2%:
recall **0.611** (95% 0.57-0.65), precision **0.406** (0.37-0.45), specificity 0.930,
F1 0.488, PR-AUC 0.576 (0.54-0.61), ROC-AUC 0.869.
Harder cohort: recall 0.548, precision 0.469, PR-AUC 0.579.

| Operating point (all chosen on selection patients) | Threshold | Recall | Precision | Specificity | F1 | Caught | Missed | False alerts | Correct quiet |
|---|---|---|---|---|---|---|---|---|---|
| max f2 | 0.155 | 0.611 | 0.406 | 0.930 | 0.488 | 345 | 220 | 505 | 6753 |
| max f1 | 0.355 | 0.465 | 0.634 | 0.979 | 0.537 | 263 | 302 | 152 | 7106 |
| recall at least 0.80 | 0.055 | 0.798 | 0.199 | 0.750 | 0.319 | 451 | 114 | 1816 | 5442 |

**Recall is poor.** 4 in 10 warning windows are missed. Reaching 0.80 recall means 4 of every 5 alerts are false.

Missed cases:
* Recall by weeks of warning: 1: 91% (176 windows), 2: 80% (136 windows), 3: 34% (148 windows), 4: 25% (105 windows).
  Three or four weeks ahead the simulated build-up has barely begun.
* With two or more missing weeks: 55%; with fewer: 65%.
* Episodes flagged at least once before they start: 86% of 312.
* Of 505 false alerts, 5% precede an escalation 5-8 weeks later.

**The rebuild did not make the model better.** On the same frozen windows the previous model (logistic regression,
threshold 0.3) scores recall 0.513, precision 0.566, PR-AUC 0.571; the difference in PR-AUC is +0.005 (95% -0.007
to +0.017). The higher recall now comes from the lower threshold. What the rebuild buys is a number that can be
believed: no choice used the test rows.

## P3. Symptom course: neural against served
Same target, patients and weeks. Promotion rule written beforehand; all three conditions held.

| Model | Selection | Frozen | Frozen Brier | Harder | Independent | Frozen, 16 weeks |
|---|---|---|---|---|---|---|
| served_logistic_on_features | 0.780 | 0.777 | 0.303 | 0.708 | 0.488 | 0.665 |
| gru_recorded_severity | 0.895 | 0.862 | 0.201 | 0.792 | 0.800 | 0.738 |
| gru_relative_to_baseline | 0.798 | 0.785 | 0.295 | 0.752 | 0.615 | 0.675 |
| logistic_on_weekly_severity | 0.578 | 0.587 | 0.509 | 0.564 | 0.574 | - |
| logistic_on_weekly_relative | 0.610 | 0.597 | 0.497 | 0.546 | 0.508 | - |

Accuracy gain over the served model on the frozen cohort: 0.085 (95% 0.063 to 0.105).
The GRU on recorded severity is now preferred for 0-10 severity scores; the logistic model remains for other metrics
and for rollback (put `"progression_gru"` in `ml/research_artifacts/RETIRED.json`). The app runs it in numpy, so it
needs no PyTorch. It almost never abstains on in-range input (answers 99.9%). Its advantage disappears when severity
is rescaled to the patient's own baseline (0.785): it relies on the absolute level and slope of a 0-10 score.

## P5. Independent synthetic stress test
`ml/research/independent.py` has its own wording, sentence shapes and weekly dynamics. It was written by the same
author as the training simulator, so it is a stress test, not independent validation.

| Symptom cases | n | Symptoms read from text | Cases answered | Right when answered |
|---|---|---|---|---|
| new wording | 1500 | 15% | 5% | 45% |
| new wording with typos | 800 | 12% | 3% | 27% |
| only two symptoms mentioned | 800 | 15% | 1% | 30% |
| two patterns mixed | 800 | 14% | 10% | 42% |

**This is the most serious weakness found.** The phrase reader recognises about 1 symptom in 7 in new wording, so the
model usually says nothing, and when it does answer it is right less than half the time.

Inputs that should get no answer (400 combinations of unrelated symptoms: 93% abstained):

| Kind | n | Abstained |
|---|---|---|
| not about health | 8 | 100% |
| other language | 4 | 100% |
| instructions to the model | 3 | 100% |
| someone else | 3 | 100% |
| resolved or past | 2 | 100% |
| denials only | 2 | 100% |
| urgent and not covered | 3 | 100% |
| conflicting history | 2 | 100% |

The "someone else" and "resolved or past" rows were 33% and 0% before the two rules added after this test
(protocol amendment 4).

| Weekly series | Escalation recall | Precision | with build-up | sudden | Change detector recall | Precision |
|---|---|---|---|---|---|---|
| usual gaps | 0.347 | 0.265 | 0.608 | 0.118 | 0.441 | 0.236 |
| many missing weeks | 0.315 | 0.252 | 0.564 | 0.114 | 0.494 | 0.329 |

On the training simulator's rules the change detector has precision 0.67 and recall 0.72; on new dynamics both fall sharply.
Neither series model should be expected to work outside the generator that made its data.

## All served models
Test results:

| Task | Algorithm | n | Accuracy | Precision | Recall | F1 | ROC-AUC | PR-AUC | Calibration error |
|---|---|---|---|---|---|---|---|---|---|
| symptom_pattern | logistic_regression | 3,000 | 0.791 | 0.791 | 0.791 | 0.790 | 0.974 | 0.866 | 0.027 |
| progression | logistic_regression | 1,500 | 0.777 | 0.786 | 0.776 | 0.779 | 0.943 | 0.852 | 0.028 |
| progression_gru | 2-layer GRU, 64 units | 1,500 | 0.862 | 0.874 | 0.860 | 0.862 | 0.971 | 0.907 | 0.016 |
| anomaly | hist_gradient_boosting | 4,053 | 0.982 | 0.888 | 0.765 | 0.814 | 0.973 | 0.874 | 0.003 |
| risk_escalation | hist_gradient_boosting | 7,823 | 0.947 | 0.854 | 0.690 | 0.743 | 0.869 | 0.781 | 0.009 |
| medication_response | logistic_regression | 421 | 0.760 | 0.684 | 0.560 | 0.562 | 0.913 | 0.765 | 0.055 |
| signal_voice | logistic_regression | 158 | 0.975 | 0.974 | 0.974 | 0.974 | 0.994 | 0.994 | 0.043 |
| signal_gait | random_forest | 169 | 0.899 | 0.901 | 0.898 | 0.899 | 0.962 | 0.962 | 0.018 |
| signal_spiral | logistic_regression | 173 | 0.775 | 0.772 | 0.775 | 0.773 | 0.820 | 0.811 | 0.065 |
| signal_tremor | logistic_regression | 200 | 0.925 | 0.925 | 0.925 | 0.925 | 0.976 | 0.977 | 0.075 |

Harder (shifted) cohort:

| Task | Algorithm | n | Accuracy | Precision | Recall | F1 | ROC-AUC | PR-AUC | Calibration error |
|---|---|---|---|---|---|---|---|---|---|
| symptom_pattern | logistic_regression | 3,000 | 0.733 | 0.734 | 0.733 | 0.733 | 0.960 | 0.809 | 0.045 |
| progression | logistic_regression | 500 | 0.708 | 0.729 | 0.706 | 0.713 | 0.892 | 0.744 | 0.035 |
| progression_gru | 2-layer GRU, 64 units | 500 | 0.792 | 0.802 | 0.798 | 0.793 | 0.945 | 0.867 | 0.057 |
| anomaly | hist_gradient_boosting | 5,924 | 0.975 | 0.902 | 0.730 | 0.791 | 0.958 | 0.829 | 0.009 |
| risk_escalation | hist_gradient_boosting | 2,428 | 0.926 | 0.873 | 0.673 | 0.727 | 0.840 | 0.777 | 0.013 |
| medication_response | logistic_regression | 800 | 0.731 | 0.751 | 0.576 | 0.602 | 0.865 | 0.706 | 0.031 |
| signal_voice | logistic_regression | 400 | 0.965 | 0.965 | 0.964 | 0.965 | 0.998 | 0.998 | 0.043 |
| signal_gait | random_forest | 400 | 0.887 | 0.888 | 0.888 | 0.887 | 0.952 | 0.950 | 0.027 |
| signal_spiral | logistic_regression | 400 | 0.750 | 0.750 | 0.750 | 0.750 | 0.804 | 0.777 | 0.048 |
| signal_tremor | logistic_regression | 400 | 0.905 | 0.907 | 0.904 | 0.904 | 0.974 | 0.975 | 0.047 |

The escalation row's recall is a class average at a 0.5 cut-off; the alert figures are in P2 above.
Clustering is exploratory (silhouette 0.187, agreement with simulator patterns 0.383) and not gated.
The signal test sets are small (about 160-200 rows).

## Reproduce
```
cd backend
python -m ml.synthetic.build
python -m ml.research.train
python -m ml.research.progression_neural      # needs PyTorch
python -m ml.research.independent_eval
python -m ml.research.history
```
The previous artifacts of the three rebuilt tasks are in `ml/research_artifacts/_previous/`.
The gzip files' checksums differ between zlib builds; the manifest's `content_sha256` identifies the data.

## GPU on your computer
See `HARDWARE_REPORT.md`.
