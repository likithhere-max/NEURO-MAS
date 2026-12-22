# Remaining gaps (after the owner decisions, 22 Dec 2026)

## A. Blocked outside the code

| # | Gap | Blocker | Exact next step | Who |
|---|---|---|---|---|
| A1 | Live Gemini evaluation: AI output review, extraction, embeddings | No development key; both reachable environments refuse the API host | LIVE_EVALUATION.md | owner |
| A2 | **Production still sends text without consent** until this branch is deployed or the two consent variables are set there | Not authorised | DEPLOYMENT_RUNBOOK.md §2 | owner |
| A7 | Database guard against a forged consent record | A production migration is not authorised | `migration_phase13_consent_guard.sql`, on the test project first | owner |
| A3 | Clinician and pharmacist approval | Qualified reviewers | CLINICIAN_REVIEW_PACKAGE.md | owner |
| A4 | Hosted RLS on the test project | Credentials and network access to Supabase | `cd backend && pytest tests/rls_live` with the variables listed in that file, on project `rtzpezgkjzsrsouihkhf` | owner |
| A5 | Deployment | Not authorised | DEPLOYMENT_RUNBOOK.md | owner |
| A6 | E-mail delivery, clinician production account, LIVETEST clean-up | Owner tasks | unchanged | owner |

## B. Known weaknesses in the software

| # | Weakness | Evidence | Why it is open | Suggested step |
|---|---|---|---|---|
| **B1** | **The rule-based output checks miss about half of naturally worded faults** (37 of 80 pass unflagged; diagnosis as fact 0/5, emergency played down 0/5) | AI_OUTPUT_VERIFICATION_REPORT.md, second addendum | Tuning to the holdout is not allowed, and more word patterns will not solve it | Exposure reduced: unreviewed model text is no longer shown (decision 2). The checks themselves are unchanged. Next: A1 |
| **B2** | **The emergency wording scan misses unseen phrasings** (alerted on 11 of 18 stroke, TIA and meningitis texts; the missed wordings were then added) | RETRIEVAL_EVALUATION_REPORT.md §5 | A word list cannot be complete | Clinician review; a new unseen set for emergencies; do not present the app as triage |
| B3 | False positives of the rule checks: 9/50 correct cases, 2 blocked | same as B1 | Same holdout rule | New development cases, then a new unseen set |
| B4 | Search without embeddings: GBS 1/6, epilepsy 3/6, stroke and TIA 4/6; no-match specificity 0.79 on first look | RETRIEVAL_EVALUATION_REPORT.md | KB wording and the word-based method | A1 (embeddings); clinician-approved wording |
| B5 | Emergency rules over-alert: "my right foot feels numb" alone escalates; old or other people's emergencies alerted in 6 of 58 texts | END_TO_END_TEST_REPORT.md | Reducing alerts needs clinician approval | A3 |
| B6 | Masking cannot find other people's names, employers, or addresses without a number | PRIVACY_AND_CONSENT_AUDIT.md §4 | Limit of patterns | A tested name-recognition step |
| B7 | KB proposals not activated; mixed effect | KNOWLEDGE_BASE_REVIEW.md | Clinician approval | A3 |
| B8 | All weights and thresholds are unvalidated engineering choices | MATHEMATICAL_AUDIT.md | Needs clinical data | – |
| B9 | 3 tests need PyTorch; 4 need live services | test log | Environment | run where available |
| B10 | No linter in either project | – | Project decision | ruff, ESLint |
| B12 | The gap model pass and the quality of summaries and chat have no live evaluation, even when A1 is done | LIVE_EVALUATION.md | Not in the package | A labelled set for each |
| B13 | The record download contains older model-written text as stored | AI_OUTPUT_VERIFICATION_REPORT.md | It is a full copy of the record | Decide whether to mark it |
| B14 | Without consent, results rest on the weaker offline reader and search (B2, B4) | same as those | Consequence of decision 1, stated to the patient | A1 shows what AI would add |
| B11 | All holdout labels were written by AI agents | both reports | No clinician available | Clinician-labelled set |

## Closed in the sprint
Event-loop blocking on the remaining routes · verifier false-positive causes and the risks of their first fixes · "never had … like this", "no strength", "so do I" misread · multi-source rounding and weighting defects (M4–M6) · Copilot listed as working · extraction not covered by the live package.

## Closed by the owner decisions
Which AI calls need consent (option B) · unreviewed model text shown to patients (fixed template) · consent not re-read before a retry · a clinician able to agree for a patient who has an account (in the application).
