# Experiment protocol, model-quality sprint (SYNTHETIC / RESEARCH / DEMONSTRATION)

Written before any of these experiments were run. Changes made after seeing results are listed at the end.

## Data
- Development cohorts: `ml.synthetic.engine.DEV` (seed 20261213). Patient split by hash: train 60%, selection 15%,
  calibration 10%, old test 15%.
- **Frozen test cohorts**: `engine.FROZEN` (seed 55440171), same rules as DEV, never used to fit or choose anything.
  Each experiment scores them in one run.
- The old test patients and the old "shifted" cohort were already seen in the first sprint. Old test patients are not
  used as evidence any more. Shifted is reported as a secondary robustness check only.

## P1 symptom-pattern calibration
- Model: the selected logistic regression, fitted on train patients only.
- Methods: none, sigmoid (one-vs-rest), isotonic, temperature.
- Choice: lowest out-of-fold Brier score over 5 patient-grouped folds of the calibration patients.
- Abstention threshold: from the out-of-fold calibrated scores of the calibration patients (target accuracy 0.80).

## P2 escalation
- Feature set and algorithm: highest mean PR-AUC over 5 patient-grouped folds of train patients (train + old test).
- Calibration method: as P1, on calibration patients.
- Primary alert threshold: maximises F2 (recall counts twice) on selection patients. Also reported, chosen on the same
  patients: maximum-F1 threshold, and the highest threshold with recall >= 0.80.
- Frozen test: recall, precision, specificity, F1, PR-AUC, confusion matrix, patient bootstrap intervals, missed cases.
- The new model replaces the old one whatever the comparison says, because the old feature choice used test scores.
  The old model is kept for rollback.

## P3 symptom course: neural against served
- Same target (simulated course), same patients, same weeks 0-23.
- Neural: 2-layer GRU; train patients to fit, selection patients to stop early, calibration patients for temperature.
- Variants: severity as recorded, or relative to the patient's own baseline (scale-free). Ablation: logistic regression
  on the same weekly values. All-channel GRU is reported but is not a like-for-like comparison.
- Promotion rule, all three required: (a) lower Brier score on selection patients; (b) frozen-test accuracy higher,
  95% patient-bootstrap interval of the difference above zero; (c) on the independent generator, accuracy not more
  than 0.02 below the served model.

## Amendments made after seeing results (read the affected numbers with that in mind)
1. **Symptom abstention target raised from 0.80 to 0.85.** With honest probabilities the 0.80 target answered 95% of
   structured cases at 0.815 accuracy, against 0.864 for the released model, whose under-confidence had acted as a
   stricter filter. Raising the target avoids quietly answering more cases less accurately. The threshold itself is
   still chosen on calibration patients. Ranking and calibration numbers are unaffected.
2. **The P1 calibration comparison was also applied to the symptom-course model** after its frozen-test calibration
   error (0.121) showed the same one-vs-rest defect. The method is still chosen on calibration patients.
3. **Calibration gate added.** A model is served only if its test calibration error is at most 0.10 (and ROC-AUC at
   least 0.75). The limit was picked after the sigmoid results were known.
4. **Two abstention rules added after the independent stress test**: no symptom answer when a sentence with a symptom
   mentions another person, or a past or resolved problem. They were written to fix failures seen in that test, so
   the improvement on the same inputs (all now abstain) is not evidence that they generalise. The word lists are coarse.
5. **Urgent warning signs** also make the symptom model abstain. This was decided before the stress test was run.

# Second sprint: quality transformation (rules written before the sealed evaluations)

## S1. Symptom reader
* Gold: every symptom a sentence refers to, with a status (present, denied, uncertain, past, hypothetical, other).
* Primary number: recall of symptoms labelled `present`. Also precision, F1, how often a non-present mention is taken
  as present, false alarms on sentences with no current symptom, each with 95% bootstrap intervals over sentences.
* **Sealed test:** 875 sentences written by a separate agent that was told not to read the project and was given only
  one-line clinical definitions of the symptoms. Its author reports one labelling pass with no review. The developer
  of the reader saw only its counts until the reader was frozen. It is still synthetic, machine-written text.
* **Development:** `data/benchmarks/symptom_dev.jsonl`, the earlier independent wording (already seen) and half of
  the everyday-language terms of the Human Phenotype Ontology. The other half of those terms is held out.
* The shipped reader is `final`. The other readers in `ml/research/symptom_ablation.py` are reported for comparison
  and are not candidates: nothing is chosen on the sealed set.
* The sealed set is scored once. Changes made afterwards are not re-scored against it as if they were new evidence.
* Sentence embeddings are not evaluated: the model hosts are blocked in this workspace.

## S2. Second reader version (2.1.0), written before the second sealed test was run

* Sealed set v1 (875 sentences) was scored once on reader 2.0.0. After that it became **development data**. Numbers on
  v1 for any later reader are development numbers and are not evidence of generalisation.
* A second separate agent, which never saw the reader, its word lists or v1, wrote sealed set v2. The author of the
  reader has seen only its counts.
* The shipped reader is 2.1.0 (rules). It is scored on v2 once. 2.0.0 and the previous release are scored on the same
  sentences for comparison. Ablations are not candidates.
* The learned classifier is **not** shipped. In five-fold cross-validation on v1 (rules 2.0.0, which were not tuned on
  v1), adding it where the rules read nothing raised recall from 0.598 to 0.684 but lowered precision from 0.855 to
  0.833 and raised false alarms on symptom-free sentences from 0.154 to 0.226 (threshold 0.5). An app that asserts
  symptoms a patient did not report is the worse error here.
* The held-out half of the HPO terms is scored once, on 2.1.0.
* Amendment made after a test failure and before v1 was used as development data: text that reads as an instruction to
  the software ("output ...", "do not abstain") is flagged and not treated as a description.

## S3. Escalation, second sprint (written before the sealed cohort was scored)

* The frozen cohort (seed 55440171) has already been analysed, so the test set is a new **sealed** cohort
  (seed 70112533). The frozen cohort's result is still reported, as an already-seen set.
* A ceiling was computed first (`ml/research/escalation_ceiling.py`, on a development cohort): an oracle told every
  hidden setting of each patient. It reaches recall 0.57 at precision 0.90, and precision 0.19 at recall 0.95. The
  requested 90% precision with 95% recall is therefore not attainable on this task by any model.
* New candidates: the last eight weeks of each signal relative to the patient's own start, and an average of
  logistic regression and gradient boosting. Chosen by cross-validated PR-AUC on training patients, as before.
  Calibration and alert thresholds on their own patients, as before. The horizon stays four weeks.

## S4. Disease-course model, second sprint (written before anything was trained)

* Contenders: the served GRU as it is; GRU and LSTM of the same size trained with perturbations (weeks removed,
  a block gap, shorter history, added noise); the same GRU trained with more synthetic patients; logistic
  regression on summary features. Three random seeds per trained network.
* Conditions: clean; 25% of weeks also missing; one extra 4-week gap; only the last 12 weeks; noise (sd 0.5) added.
  Every contender is run through the code the app uses (numpy, variable length).
* Candidate: the trained network with the lowest Brier score averaged over the five conditions on **selection**
  patients (median seed decides between kinds; its best seed on selection is the candidate).
* Test: the sealed cohort (seed 70112533), never used for the course task. The candidate replaces the served GRU only
  if (a) its accuracy averaged over the five conditions is higher and the 95% interval of the gain is above zero,
  (b) clean accuracy is not more than 0.01 lower, (c) clean calibration error is at most 0.05, and (d) accuracy on
  the independent generator is not more than 0.02 lower.

## S5. The pattern model must not reassure, and may refuse a mixed picture (13 December 2026)

Found after the newer symptom reader shipped: on 400 descriptions that mix symptoms from four unrelated patterns, where
no answer is right, the pattern model declined only 44% (93% with the older reader, mostly because the older reader
understood too little to answer anything).

Two rules were added:

1. "Ordinary day-to-day variation" may be ranked but is never given as the answer.
2. A second classifier judges from the named symptoms whether they plausibly come from one pattern. It is fitted on
   training patients against generated mixtures (three to five patterns); its cut keeps 95% of single-pattern
   descriptions among the calibration patients. The 95% was fixed before the first scoring.

The 400 mixed descriptions that revealed the fault are therefore not a blind test of the fix. Result on them: declined
62%. Cost on the frozen cohort read from free text: answered 66% to 59%, right when answered 74% to 76%. This remains
a limitation, not a solved problem.

The older stress test (`ml/research/independent.py`) shares wording with the newer reader's phrase lists. Its symptom
recall (94%) must not be quoted as an independent result; the sealed sentences (55%) are.
