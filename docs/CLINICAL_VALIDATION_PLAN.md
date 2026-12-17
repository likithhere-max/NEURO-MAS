# Clinical validation plan (draft)

**Status: DRAFT, NOT APPROVED, NOT STARTED.** No validation has happened. Nobody has been recruited or contacted.
Items marked **[decide]** need the clinical lead and the ethics committee.

## Four different activities (none of the last two has happened)
| Activity | Shows | Who | State |
|---|---|---|---|
| Software testing | the code does what it was written to do | developers, automated tests | done on synthetic data and fakes |
| Technical model evaluation | a model's error on held-out subjects of one dataset | developers | only for the two earlier demo models |
| Clinician and pharmacist review | experts judge the rules and wording acceptable | qualified reviewers | not started (`review/`) |
| Formal clinical validation | performance and safety in the intended population | approved study | not started |

## 1. Intended use and users
Research prototype of clinical decision support for adults with a suspected or known neurological condition. It
organises records, flags possible emergencies and medicine problems, and shows research measurements. A qualified
clinician decides everything. It is not for self-diagnosis, emergency triage or prescribing.
Users: neurologists and trained clinic staff; patients and caregivers only for data entry and reminders.

## 2. Scope of the first study
Validate one function at a time. Proposed order:
1. Report reading (values correct against the paper report). Lowest risk, clear ground truth.
2. Emergency text rules (retrospective, on clinician-labelled messages).
3. Medication checks (against pharmacist review of the same lists).
4. Any trained model, only after it exists and passes a separate internal evaluation.

## 3. Population
Adults (18+) attending a participating neurology service who give written consent. **[decide]** conditions, sites.
Exclusions: under 18, unable to consent without an approved proxy process, current medical emergency at enrolment,
and, per function, recordings the app cannot process (recorded as failures, not dropped).

## 4. Endpoints and ground truth
| Function | Primary endpoint | Secondary | Ground truth / reference standard |
|---|---|---|---|
| Report reading | Share of saved values exactly right (value and unit) | Missed values; time saved | Two people read the original report independently; a third settles differences |
| Emergency rules | Sensitivity | Specificity, alarms per 100 messages, by language | Two clinicians label each message blind to the system |
| Medication checks | Sensitivity for problems the pharmacist rates important | False alerts per patient | Pharmacist review using an agreed database |
| Trained model | Sensitivity and specificity at a threshold fixed in advance | AUROC, AUPRC, calibration, abstention rate | Clinical diagnosis or outcome recorded without seeing the model output |

Target values and the harm each error causes: **[decide]** before any data is collected.

## 5. Data collection
Ethics approval first. Consent that names the data, purpose, storage place, third-party processing (Gemini, hosting),
withdrawal and retention. Pseudonymous study ids; the key is kept separately. Fixed app version (commit SHA), fixed
model and rule hashes (see the review packages), same devices and recording instructions across sites.

## 6. Evaluation and statistics
* Protocol, endpoints, thresholds and analysis code registered before the data is seen.
* Unit of analysis is the person; repeated records are clustered (subject-level bootstrap, 95% intervals).
* Sample size from the precision wanted for the primary endpoint. `ml/validation/sample_size.py` and
  `power_planning.py` help; a statistician signs off the number. **[decide]**
* Missing data and abstentions are reported as results; no case is dropped silently.
* External validation at a site and period not used for any development. Any change to rules or model restarts it.

## 7. Bias and subgroups
Report by age band, sex, language, condition, device type and site. A subgroup too small to judge is reported as
insufficient (`ml/evalkit/clinical_metrics.subgroup_report`), not as "no difference".

## 8. Safety monitoring and human oversight
Study phase is silent or shadow mode: outputs do not change care. A named clinician reviews emergency-rule misses
within **[decide]** hours. Stop rules: any harm linked to an output, a data breach, or sensitivity below the agreed
floor at an interim look. Incidents are logged with the app version.

## 9. Governance
Institutional ethics committee approval (in India: ICMR National Ethical Guidelines for Biomedical and Health
Research, and the ICMR guidance on AI in biomedical research); trial registration with CTRI if the committee
requires it; data protection under the Digital Personal Data Protection Act, 2023; and a regulatory opinion on
whether the software is a medical device under the Medical Devices Rules, 2017, read with CDSCO's Guidance Document
on Medical Device Software (CDSCO/MD/GD/MDSW/01/2026, final version reported released 21 July 2026), which expressly
covers AI-based software, its classification, clinical investigation and post-market duties. Confirm the current text of each with
the committee; this draft is not legal advice.

## 10. Study design
Stage A: retrospective, de-identified records, silent. Stage B: prospective observational, shadow mode, consecutive
eligible patients to limit selection bias, outputs hidden from the treating team. Stage C (only if A and B meet the
targets and the committee approves): assisted use compared with usual care. **[decide]** design of stage C.

## 11. After validation
Record app, rule and model versions for every output. Review errors and near misses monthly; check input drift
(`ml.drift`) and subgroup performance quarterly. Roll back on a safety signal. Any change to a model, rule or intended
use needs review and, where the change can affect results, revalidation. Keep a way for users to report a wrong output.

## 12. Before a study can start
- [ ] Clinical lead and site named  - [ ] Review packages signed  - [ ] Protocol and analysis plan approved
- [ ] Ethics approval  - [ ] Data protection review  - [ ] Keys rotated and live access rules verified
