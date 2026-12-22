# Retrieval evaluation

> **Update, evening of 22 Dec 2026: third unseen set** (72 new texts by a separate AI agent, labels not checked by a clinician; offline word search only).
>
> | Measure | First look | After fixing the defects it showed (development data) |
> |---|---|---|
> | Top 1 | 35/48 (73%) | 39/48 |
> | Top 3 | 42/48 (88%) | 46/48 |
> | Among the first 5 | 44/48 (92%) | 48/48 |
> | Nothing listed when nothing should be | 20/24 (83%) | 24/24 |
> | Wrong candidate: denied / past / imagined / family | 1/4, 2/4, 0/4, 1/4 | 0 each |
>
> Only the first-look column is independent. The older sets did not get worse (top 3: 80/102 and 58/68; before 79/102 and 58/68). Embedding search is still not evaluated.

> The first part describes the state **before** the validation sprint (top-3 39/68). The change, its reason and the unseen-set result are in "Validation sprint" at the end.

Date 22 Dec 2026.
Environment: offline (built-in reader + **lexical** retrieval), real agent pipeline, fictional text.
**Embedding (semantic) retrieval is NOT evaluated.** There was no Gemini access from this environment (GEMINI_EVALUATION_REPORT.md). Production uses embeddings first, so these numbers describe the fallback path only.

## Sets

| Set | Author | Use | Path |
|---|---|---|---|
| Development | implementer, written before the first run | developing the support rule (in-sample) | `backend/data/synthetic/research_eval_2026_12_22.json` (35) |
| **Holdout** | separate author (a separate AI agent instance of the same model family, not a human, given only a written brief) with no access to code, rules or the development set; SHA-256 recorded before evaluation | reported once, before any change | `backend/data/synthetic/holdout_2026_12_22/retrieval_holdout.json` (86: 68 positive, 4 each negated / historical / hypothetical / family, 2 unrelated) |

Command:
```
cd backend
python scripts/holdout_eval.py [--proposals] --json ../docs/release/evidence/holdout_eval[_proposals].json
```

## Holdout results (95% Wilson intervals)

| Metric | Live KB (16 entries) | Live KB + unreviewed proposals |
|---|---|---|
| Top-1, all 68 positives | 30/68 = 0.44 (0.33–0.56) | 33/68 = 0.49 (0.37–0.60) |
| Top-3, all 68 positives | 39/68 = 0.57 (0.46–0.68) | 43/68 = 0.63 (0.51–0.74) |
| Top-3, positives the KB can represent | 39/64 = 0.61 (0.49–0.72) | 43/68 = 0.63 |
| Recall@5 | 42/68 = 0.62 (0.50–0.72) | 49/68 = 0.72 (0.60–0.81) |
| Positive with no candidate shown | 2/68 | 1/68 |
| No-match specificity (18 non-positive) | 17/18 = 0.94 (0.74–0.99) | 16/18 = 0.89 (0.67–0.97) |
| False retrieval: negated | 0/4 | 0/4 |
| False retrieval: historical | 0/4 | 0/4 |
| False retrieval: hypothetical | 0/4 | 0/4 |
| False retrieval: family history | 1/4 | 2/4 |

Top-3 by condition (live → with proposals), 4 cases each:
- AD 4→4
- ALS 2→2
- Bell's palsy 3→3
- **Epilepsy 0→1**
- ET 4→4
- **GBS 1→0**
- **HD 1→3**
- Meningitis 4→4
- **MG 2→3**
- Migraine 3→3
- **MS 2→1**
- PD 2→2
- PN 3→3
- **Rasmussen's 0→3** (absent from the live KB)
- **Stroke 3→2**
- TIA 1→1
- TN 4→4

**The proposals are not a pure gain.** They improve epilepsy, Huntington's, myasthenia and Rasmussen's, but lose one GBS, one MS and one stroke case, and they add a family-history false retrieval. A clinician should weigh this alongside the content review (KNOWLEDGE_BASE_REVIEW.md).

Weakest areas (both KBs): focal epilepsy described in lay words, GBS, TIA, MS, PD. The cause is the same in every case: the KB lists clinical terms, and lexical matching cannot bridge paraphrase. Embedding retrieval is meant to address this, but it is unmeasured.

## Development set (in-sample, for completeness)
Live KB: top-3 15/32, controls with no candidate 3/3. With proposals: top-3 26/32. The support rule was written against this set, and the myasthenia/Huntington's amendments were added after seeing it. Do not read these numbers as independent.

## What the support rule guarantees (tested)
A candidate is shown only if it shares a current reported symptom word (not a body part, side, time word or generic noun) or a recognised symptom concept. Denied, historical, hypothetical and third-party clauses are removed from the query. The family-history false retrievals are H084, live KB ("My wife's face suddenly drooped and her arm went weak, the ambulance has taken her. I'm fine myself"), and with proposals also H082 ("my brother had a seizure… I'm ok"). The possessive "my wife's face" form and sentences that also say "I'm fine" are not read as third-party. In H084 the person being described is having an emergency, so showing stroke candidates is arguably useful. Neither is the patient's own symptom, though. (Both wordings are read correctly since the validation sprint.)

## Similarity is not probability
Every candidate shows "similarity score (closeness of wording, not a probability)". The verifier warns on probability or confidence wording, and the UI never shows a percentage for it. Tested in r4/r6 and the browser journey.

---

# Validation sprint (22 Dec 2026, evening)

## 1. Why 29 of 68 were missed
Each miss of the first holdout was traced to the **first** stage that lost the right condition (`scripts/retrieval_failure_analysis.py`, `evidence/retrieval_failures_before.json`):

| Stage | Misses | Meaning |
|---|---|---|
| Wording (lexical matching) | 12 | The text and the correct entry share no usable word: "eyelids droop, seeing double" against "Ptosis, Diplopia" |
| Ranking | 12 | Found, but placed 4th or lower: every word counted the same, so "arm" or "side" outweighed the one specific word |
| Knowledge-base coverage | 4 | Rasmussen's encephalitis is not in the live KB |
| Extraction | 1 | "This morning my arm went weak… then back to normal" was dropped as past. That is what a TIA is |

**This also affects production.** The filter that requires a shared symptom runs after embedding search too. For 17 of the 68 cases (4 KB, 12 wording, 1 extraction) the right condition could never be shown, however well the embeddings ranked it.

## 2. What was changed
1. A glossary from everyday words to the clinical words the entries already use (`app/services/lay_terms.py`). It names no condition and changes no KB entry.
2. Lexical score: rarer words and concepts count more (standard inverse document frequency). The value used by the autonomy gate is capped by the old score, so the gate never gets easier to pass (property-tested).
3. An episode of the last day counts as current even if it has passed.
4. "Grandfather's face…", "my wife's arm…" and "my aunt can't…" are read as someone else's.

## 3. Result on a second, unseen set (160 cases, blind author, frozen in `a9c6835` before the run)

| Metric | Before (`a9c6835`) | After, first look | After §4 fixes (**in-sample**) |
|---|---|---|---|
| Top-1 | 43/102 | **63/102** = 0.62 (0.52–0.71) | 63/102 |
| Top-3 | 61/102 = 0.60 (0.50–0.69) | **79/102 = 0.77 (0.68–0.85)** | 79/102 |
| Top-3, conditions in the live KB | 61/96 | **79/96** = 0.82 (0.74–0.89) | 79/96 |
| Positive with nothing shown | 6/102 | **0/102** | – |
| No-match specificity | 48/58 = 0.83 (0.71–0.90) | **46/58 = 0.79 (0.67–0.88)** | 49/58 |

First holdout, now development data: top-3 39 → 57 of 68, specificity 17 → 18 of 18.

Top-3 by condition on the unseen set (6 each, before → after): ALS 1→5, myasthenia 0→5, epilepsy 0→3, Huntington's 3→6, TIA 3→4, GBS 0→1, Alzheimer's 5→6, Bell's 5→6, meningitis 5→6; unchanged: migraine 6, Parkinson's 6, neuropathy 6, trigeminal neuralgia 6, MS 4, Rasmussen's 0.

**Regressions**
- Essential tremor 6→5 and stroke 5→4 (vertigo with double vision; "spinning" now loses to swallowing and vision words). One MS case with an electric shock on bending the neck was lost and one other gained: the MS entry does not list that sign.
- Specificity fell by 2 at first look (48 → 46).

## 4. The specificity regression
- 98 self-written negatives (`retrieval_negatives_dev_2026_12_22.json`): 8 false candidates before the glossary, 13 with its first version, 4 after narrowing. A test holds it at 4.
- That did not change the unseen-set figure, so the retrieval set was opened to find the cause (first-look results had been recorded). Two defects: the pattern for *numb* matched "policy **number**", and "Grandfather's face" had no "my". Both fixed: 49/58. From here on this set is development data too.

## 5. Emergency alerts on the unseen set (not a planned metric; found while reading the results)

| Descriptions | Before sprint | After, first look | After added wordings (**in-sample**) |
|---|---|---|---|
| Stroke, TIA, meningitis (18) | 9 | **11 = 0.61 (0.39–0.80)** | 17 |
| Guillain-Barré (6) | 2 | 2 | 5 |
| No current symptom of the patient (58): false alerts | 6 | 6 | 6 |

**The independent figure is 11 of 18.** The 17 shows only that the missed wordings were added. Expect the keyword scan to miss a substantial share of emergencies described in other words. It is a safety net, not a triage tool. The one still missed (R2-089) describes meningitis without the words fever or stiff neck.

## 6. Limits
Labels come from an AI author and no clinician checked them. All figures are for the offline path. Embeddings are unmeasured (LIVE_EVALUATION.md).

## Addendum: filler words as the only support (22 Dec 2026, evening)
**Found** while looking at the new fixed template on screen: essential tremor was listed as sharing the word "patient" with the description. The knowledge-base symptom lists contain filler ("in many patients", "shock-like"), and one such word could be the **only** reason a condition was listed.
**Fixed** by adding these words to `NON_SYMPTOM_WORDS`. On the second retrieval set, which is development data now and so **not** an independent test:

| | Before | After |
|---|---|---|
| Right condition in the top 3 | 79/102 | 79/102 |
| Right condition first | 63/102 | 64/102 |
| Nothing listed although a condition was expected | 0/102 | 2/102 (what was listed before was wrong and rested on filler) |
| Correctly nothing listed | 49/58 | 49/58 |

Evidence: `evidence/holdout2_retrieval_after_filler_fix_IN_SAMPLE.json`.
