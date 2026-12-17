# Quality transformation: engineering report (13 December 2026)

**SYNTHETIC / RESEARCH / DEMONSTRATION. No model here is clinically validated, and no number is accuracy on patients.**
Decision for deployment stays **NO-GO**. Nothing was committed to your branch, pushed, deployed, migrated or rotated.

## In short

| Area | Before | After | Target | Met? |
|---|---|---|---|---|
| Symptoms read from unseen sentences: recall | 17% | **55%** (95% range 52 to 59) | 95% | No |
| Symptoms read from unseen sentences: precision | 60% | **85%** | | |
| Escalation alerts: recall | 63% | **66%** (63 to 70) | 95% | No |
| Escalation alerts: precision | 48% | **57%** (53 to 61) | 90% | No |
| Course model, complete histories | 87.9% | **91.1%** | better | Yes |
| Course model, only the last 12 weeks | 67.1% | **82.0%** | better | Yes |
| Course model, different simulator | 80.0% | **82.8%** | better | Slightly |

"Before" is the previous release scored on the same new test data as "after", so the escalation and course figures
differ from those in earlier reports.

## Symptom language

The reader was rebuilt (version 2.1.0): a wider vocabulary, spelling correction, and handling of denied, past,
hypothetical and someone-else's symptoms. A learned classifier was also tried.

* **The test:** 873 sentences written by a separate Claude agent that never saw the word lists, scored once
  (`data/benchmarks/symptom_sealed_v2.jsonl`). They are not sentences from real people.
* By kind of sentence (recall): negation 82%, several symptoms 67%, misspelled 66%, plain 52%, informal 42%,
  **indirect descriptions 10%**.
* 41% of sentences that did describe a symptom produced none. 14% of sentences with no current symptom produced one.
* A version with the classifier, also trained on development sentences, reached 69% recall and 84% precision but
  raised false alarms to 20%. It was not shipped: that choice was fixed before scoring.
* **Why 95% was not reached:** hand-written phrases do not generalise to new ways of saying things. The likely way
  forward is a sentence-embedding model, which could not be downloaded here (Hugging Face is blocked from this
  workspace). The app's Gemini extraction path was not evaluated: no key.
* Of your eight example sentences, seven are read. "My fingers move without my control" is deliberately left
  unmapped, because it could mean several different things.
* Rollback: set `NEUROMAS_SYMPTOM_READER=legacy`.

### A fault the better reader exposed

On descriptions mixing symptoms from unrelated patterns, where no answer is right, the pattern model declined 93%
with the old reader (it understood too little to answer) and 44% with the new one. It now never answers "ordinary
day-to-day variation" and has a second check for mixed pictures: it declines **62%**. It still answers the other 38%.
The price: from free text it answers 59% of cases instead of 66%.

## Escalation

Added eight weeks of history as inputs and averaged two model types. Tested on a new sealed cohort (7,642 windows,
698 escalations). PR-AUC 0.630 to 0.690 (gain 0.046 to 0.075), calibration error 0.006.

* Found with 1 week of warning: 97%; 2 weeks: 84%; 3 weeks: 53%; 4 weeks: 16%. 91% of episodes are flagged at least once.
* **90% precision and 95% recall cannot be reached on this data.** A scorer that knows the simulator's own hidden
  rules gets at most 53% recall at 90% precision, and 18% precision at 95% recall
  (`research_artifacts/escalation_ceiling.json`). The information is not there weeks ahead.
* Safety rules are unchanged. The model cannot lower a risk or suppress an alert.

## Course model

Retrained with gaps, noise and short histories on more synthetic patients (GRU; an LSTM was compared and did no
better without the extra patients). Average gain across five conditions 7.7 points (6.6 to 8.8); calibration error
on complete histories 0.019 to 0.005. All promotion rules written beforehand passed.

## Sensor and voice recordings

The app's own extractors now refuse recordings they cannot read and mark doubtful ones "read with caution": stuck or
clipped sensors, wrong units, irregular sampling, a phone turned during a tremor test, a voice buried in noise, a
lifted finger in the spiral test. **This changes what the app accepts: some recordings it used to score are now
rejected.** In simulation, voice with loud background noise used to be answered in 60% of cases with 34% right; it
is now refused. These thresholds were tested on synthetic signals only, not on your phone.

The spiral model declines about 45% of even clean recordings. That is unchanged and worth improving.

## Safety and operations

* **Unfamiliar inputs:** course, escalation, anomaly, medication and signal models now decline inputs far outside
  their training range.
* **Model registry:** `python -m ml.research.registry verify | promote | rollback`. Training writes to a candidate
  folder and cannot silently replace a served model; replaced models are archived.
* **Monitoring:** `GET /api/v1/model-monitoring` (clinicians only) shows whether each model can be served, how often it
  declined and why, and warns on drift. Counts only, per server process; they reset on restart.
* **Agents:** every agent was broken on purpose in several ways (36 cases). Two faults were fixed: a wrong return
  value crashed the whole assessment, and error messages could store a patient's words.

## Tests run

| Check | Result |
|---|---|
| Backend `pytest` (cloud workspace) | 1236 passed, 47 skipped, 0 failed |
| Backend `pytest` (copy of your folder, your laptop's Linux shell, run in parts) | 1235 passed, 48 skipped, 0 failed |
| Frontend | type check clean, 43/43 tests, production build passes |
| Browser click-through | 14/14, no page errors (database, sign-in, e-mail and language model faked) |
| `pip-audit`, `npm audit --omit=dev`, secret scan | no findings |
| Headline symptom result, run again | identical |

The 47 skipped tests need live Supabase, Gemini or a test project, or PyTorch. Faked integrations are not evidence
that the real ones work.

## Hardware and speed

Everything ran on a CPU (2 cores, 8 GB). **No GPU was used; your RTX 3070 cannot be reached from here.**
Typical time per request: reading symptom text 2 ms; course, anomaly and escalation models about 35 ms; voice 25 ms;
the rest under 12 ms. No load test was run.

## Not done

* Sentence embeddings or any downloaded language model; Gemini extraction scoring.
* Accessibility audit, load testing, database access-rule re-run (no database change), live integration tests.
* Any test on real people, on any age, sex, language or device group.

## Deployment blockers and reviews needed

Unchanged from `PRE_DEPLOYMENT_MASTER_LEDGER.md`. Clinician review (the diagnosis-related code and the recording
checks changed behaviour), pharmacist review, human privacy review, and ethics or regulatory opinion before any study.
Keep `SYNTHETIC_RESEARCH_ENABLED` unset in production.

## Next steps

1. Sentences from real people, with consent, labelled by a clinician. Nothing else can show what recall really is.
2. Try an embedding model on a machine that can download one, then score it on a **new** sealed set: the current one
   has now been seen.
3. Check the recording thresholds with real recordings from your phone.

## Reproduce

```
cd backend
pip install -r requirements-dev.txt          # new dependency: wordfreq
python -m ml.synthetic.build
python -m ml.research.symptom_benchmark data/benchmarks/symptom_sealed_v2.jsonl
python -m ml.research.train                  # writes candidates only
python -m ml.research.progression_study      # needs PyTorch
python -m ml.research.escalation_ceiling
python -m ml.research.signal_robustness
python -m ml.research.registry verify
python -m pytest -q
```
Rules written before the experiments: `EXPERIMENT_PROTOCOL.md`, sections S1 to S5.
