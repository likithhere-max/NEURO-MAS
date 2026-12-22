# Knowledge-base review

Date 22 Dec 2026.
- **Live KB:** `backend/data/diseases_curated.json`, 16 entries. **Unchanged.** Production `knowledge_chunks` embeddings are unchanged.
- **Proposals:** `backend/data/kb_proposals/2026-12-22.json`, all `PENDING_CLINICIAN_REVIEW`. Loaded only with `KB_INCLUDE_PROPOSALS=true` (default false), and never activated.

## 1. Live entries — structural review
- Every entry has https sources (mostly NINDS) and a `last_verified` date. ICD-11 codes and most Orphanet codes are `PENDING_VERIFICATION` by policy, so no identifier is invented. The integrity scanner (`tests/test_kb_integrity.py`) passes.
- **Terminology finding.** Symptom lists use clinical terms: "Focal aware/impaired-awareness seizures", "Ptosis", "Diplopia", "Chorea". On the offline lexical path, lay descriptions therefore miss them. On the independent holdout, epilepsy scored 0/4, GBS 1/4, TIA 1/4 and HD 1/4 (RETRIEVAL_EVALUATION_REPORT.md). This is a coverage finding, not a factual error.
- **Overlap.** Essential tremor lists fatigue as a modifier, so a lone "tired" retrieves ET alongside MS. The match is shown with its shared word and is not a factual error.
- **Clinical accuracy of each claim** has not been reviewed by a clinician, and remains REQUIRES CLINICIAN APPROVAL.

## 2. Proposals

| Proposal | Sources (verified to exist on 22 Dec 2026) | Conflicts / open points |
|---|---|---|
| NEW Rasmussen's encephalitis (NEURO-RE-017) | Varadkar et al., *Lancet Neurology* 2014 (PMC4005780); NORD (updated 2023); NCBI MedGen 418934; *Medicina* 2024 review (PMC11596482) | Orphanet code conflict: MedGen gives ORPHA:1929, a secondary source gives ORPHA:511, so it is left PENDING. ICD-10 left PENDING. The current NINDS page could not be fetched from here. Incidence estimate (2.4 per 10 million aged ≤ 18 per year) is from NORD; verify before citing. |
| Epilepsy: add lay focal-seizure wording | NINDS epilepsy page | Written before evaluation. |
| Myasthenia gravis: add lay wording | NINDS MG page | **Added after seeing the development evaluation.** |
| Huntington's: add lay wording | NINDS HD page | **Added after seeing the development evaluation.** |

## 3. Effect on the first holdout (offline lexical path, BEFORE the retrieval change of 22 Dec evening)

With the new glossary and weighting the proposals add less: on the second holdout top-3 goes from 79 to 82 of 102 (Rasmussen's 0→3, epilepsy 3→4, myasthenia 5→6; ALS 5→4, Huntington's 6→5). See RETRIEVAL_EVALUATION_REPORT.md.


Top-3 over all 68 positives: 39 → 43. Recall@5: 42 → 49.

| Condition | Change |
|---|---|
| Rasmussen's | 0 → 3 |
| Epilepsy | 0 → 1 |
| Huntington's | 1 → 3 |
| Myasthenia gravis | 2 → 3 |
| GBS | 1 → 0 |
| MS | 2 → 1 |
| Stroke | 3 → 2 |

Non-positive specificity fell from 17/18 to 16/18 (one more family-history false retrieval). The proposals trade some precision for coverage. Embedding retrieval was not measured.

## 4. To activate (requires approval)
1. A clinician reviews each proposal (CLINICIAN_REVIEW_PACKAGE.md).
2. Verify the codes against the official sources.
3. Merge into `diseases_curated.json`.
4. Re-embed the KB in the **test** project; run the holdout with embeddings.
5. A reviewed and approved production re-embedding, with a backup of `knowledge_chunks` taken first.
