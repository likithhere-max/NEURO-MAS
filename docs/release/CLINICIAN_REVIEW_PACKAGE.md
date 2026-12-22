# Clinician review package

**Status: NOT REVIEWED.**
This package asks a qualified clinician (and, for medicines, a pharmacist) to approve or reject specific items. No item is active until signed off. Nothing here is a claim of clinical validity.

The generated packages with the rules exactly as running, and a hash of each source file, are:
- `docs/review/CLINICIAN_REVIEW.md`
- `docs/review/PHARMACIST_REVIEW.md`
- `docs/review/clinician_decisions.csv`

These were regenerated today. Any code change invalidates them (the test suite enforces this). **An approval applies only to the hashes printed on the signed copy.**

## A. Decisions requested

| # | Item | Where | Question for the clinician |
|---|---|---|---|
| 1 | Emergency wording rules (stroke, epilepsy, meningitis, breathing, head injury, general) | CLINICIAN_REVIEW.md EM-* | Are these the right red flags, and is over-alerting acceptable? (Example: "my right foot feels numb" alone escalates as stroke.) |
| 2 | **New today:** meningitis rule widened. It now catches "neck too stiff", "can't bend my neck" and a temperature reading of 38–42 | clinical_rules.py `_STIFF_NECK`, `_FEVER` | Correct and sufficient? A stated "temperature of 37" does not fire. |
| 2a | **Validation sprint:** more emergency wordings, which only add alerts (TH-EMERG-ADD) | clinical_rules.py | Right, and none too broad? On unseen descriptions of stroke, TIA and meningitis the rules alerted on 11 of 18 before these were added |
| 2b | **Validation sprint:** everyday words read as clinical terms for the condition search (TH-LAY) | lay_terms.py | Any wrong or missing equivalence? |
| 3 | Risk heuristics: fall, seizure and deterioration weights; buckets | CLINICIAN_REVIEW.md TH-FALL/SEIZ/DET/BUCKET | Acceptable as a review-routing aid? None is validated. |
| 4 | Autonomy gates: disagreement ≤ 0.4, top index ≥ 0.6, data quality ≥ 0.3, ≥ 2 independent sources | TH-CONS | Should any automated action remain at all? |
| 5 | Output verification rules: what is BLOCKED and what is a warning | TH-VERIFY | Correct severity split? |
| 6 | Wording shown to patients and clinicians (similarity score, "not a diagnosis", "could not be assessed", verification notices) | frontend components | Clear and safe? |
| 6a | **Fixed text shown when the AI check did not complete** (WF-TEMPLATE) | safe_presentation.py | Is every sentence right and clear for a patient? |
| 6b | **Consent wording** (WF-CONSENT) | consent.py | Understandable? Anything missing? |
| 7 | KB proposal: Rasmussen's encephalitis entry | kb_proposals/2026-12-22.json | Content correct? Which Orphanet code? |
| 8 | KB amendments: epilepsy, myasthenia gravis, Huntington's lay wording | same file | Accurate? Note the retrieval trade-offs (KNOWLEDGE_BASE_REVIEW.md §3). |
| 9 | All 16 live KB entries: definitions, symptoms, red flags, differentials | CLINICIAN_REVIEW.md KB table | Each entry accurate? |
| 10 | Medication interaction table (5 rules), allergy and duplicate rules, and the medicine-name list used to notice mentions | PHARMACIST_REVIEW.md, symptom_extraction.py `_COMMON_GENERICS` | Correct? Mentions are only flagged for reconciliation and never dosed. |

## B. How to record a decision
Fill `docs/review/clinician_decisions.csv`: id, decision (approve / reject / change), reviewer name and role, date, comment. Sign the printed packages. Keep both with the release.

## C. What a clinician should know before reviewing
- **Performance:** every number in this release comes from fictional text. On unseen text the offline search put the right condition in its top 3 in 79 of 102 cases; the rule checks caught the injected error in 36 of 80 faulty outputs.
- **Unmeasured:** the Gemini-based paths (extraction, gap model pass, AI verifier, embedding retrieval).
- **Purpose:** the system lists conditions to *consider*, ordered by wording similarity. It is not a diagnostic tool, and it has not been clinically validated.
