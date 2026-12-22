# Mathematical audit — every number that influences a decision or a display

> **Update, evening of 22 Dec 2026.** No formula, weight or threshold changed. New property tests: any changed number, side or risk level in the final explanation is refused (300 random cases); a recovered condition always has confidence 0; agent results are identical with AI on and off.

Date 22 Dec 2026.
Method: read each formula in code; write down the definition, range, missing-value handling, boundary and rounding behaviour; check against an independent implementation (numpy, scipy, set arithmetic on the raw JSON, hand derivations) and against property-based tests (Hypothesis) that include NaN, ±∞, negatives and out-of-range values.
Tests:
- `tests/research/test_r2_math_reference.py`
- `tests/research/test_r8_release_fixes.py`
- `tests/phase3/test_p3_reference_scoring.py`
- `tests/test_math_properties.py`
- `tests/test_longitudinal_math.py`
- `tests/test_metric_semantics.py`

**No parameter below is clinically validated.** Every weight and threshold is an engineering choice, and none is presented as a probability.

## A. Defects found and fixed today

| # | Defect | Effect before | Fix | Regression test |
|---|---|---|---|---|
| M1 | `legacy_gate_value(NaN)` raised ValueError; `+inf` gave 0.75 (the maximum) | A zero-norm embedding (pgvector returns NaN for cosine with a zero vector) crashed scoring; infinity passed as the best match | Non-finite or non-numeric → 0.0; the candidate is marked `score_invalid` and rejected with a reason | r8 `test_non_finite_similarity_never_reaches_the_gate`, Hypothesis property (400 cases), `test_nan_candidate_is_rejected_not_ranked` |
| M2 | A source with weight 0 / NaN / negative still counted as an independent source | Lifted a single real source to "2 independent sources", which satisfies the corroboration rule for autonomy | Zero-or-invalid-weight evidence is excluded, with reason `zero_or_invalid_reliability_weight` | r8 parametrised + Hypothesis property: action permitted ⇒ ≥ 2 sources |
| M3 | Risk inputs outside their domain were used as values | NaN adherence read as "not below 0.8" and counted as an available input; −0.2 added 0.35 seizure points; negative missed check-ins accepted | Adherence must be finite and in [0, 1]; missed check-ins finite and ≥ 0; otherwise the input is **missing** (`invalid_inputs`, warning) | r8 `test_out_of_domain_adherence_is_missing_not_a_value` (+ boundary cases 0.79/0.80/0/1 unchanged) |
| M4 | Consensus index rounded to nearest at 3 decimals, then compared with the 0.6 and 0.4 gates | 0.5996 passed as 0.600 and permitted autonomous low-risk action | Rounded **down** (`_floor3`) | r9 `test_rounding_cannot_carry_the_index_over_the_autonomy_gate` |
| M5 | An evidence group used its highest strength with the highest weight of **any** of its items | Strengths 0.9 (weight 0.1) and 0.2 (weight 0.9) in one group plus 0.3 (0.5) in another gave 0.686 instead of 0.400, and permitted action | The strongest item keeps its own weight | r9 `test_a_groups_strongest_item_keeps_its_own_weight` |
| M6 | Data quality rounded to nearest at 2 decimals before the 0.3 and 0.4 gates | 0.295 passed as 0.30 | Rounded down | reasoned from the same defect; covered by the existing intake tests, no dedicated test |
| (earlier today) | F12, F13, F15, F16, +0.15 history prior, rounding over the gate | See `docs/research/REPORT_2026-12-22.md` | Fixed | phase3, r2 |

## B. Formula register

| Quantity | Definition | Range / units | Missing & invalid | Boundary & rounding | Status |
|---|---|---|---|---|---|
| Semantic similarity `s` | `1 − cosine_distance(q,d)` = q·d for unit vectors (pgvector `<=>`) | [−1, 1], dimensionless; observed 0.6–0.8 | non-finite → invalid, rejected | displayed to 3 dp | verified with numpy, 200 random 768-d pairs |
| Lexical similarity (changed in the sprint) | Σ w(u) over query units found in the entry ÷ Σ w(u) over all query units; units = content words and recognised concepts; w(u) = ln(1 + N/max(df,1)) | [0, 1] | empty Q → no candidates | 3 dp; the gate uses min(this, the old plain share) | r9 properties: bounded, ordered, reproducible, gate never looser (300 + 200 random queries). `match_symptoms` with the old formula stays, checked by r2 |
| Support (shown or not) | ≥ 1 shared current symptom word (suffix-stemmed, not in the non-symptom list) **or** a recognised concept | boolean | — | — | engineering rule, no numeric threshold |
| Gate value | ⌊100 · 0.75 · clip(s,0,1) + 1e−9⌋ / 100 | [0, 0.75] | non-finite → 0 | rounded **down**, so it can never cross the 0.6 gate by rounding | hand cases + 5,000-sample and Hypothesis properties |
| Consensus support index | Σ s_g w_g / Σ w_g over independent groups (strongest item per group); w ∈ (0, 1] | [0, 1] | w ≤ 0 or non-finite → excluded (M2); strength non-finite → evidence not voting | 3 dp, **down** (M4) | reference tests phase3; r9 exact-fraction reference (300 random cases) |
| Contradiction / rank | rank = max(0, support − strongest contradiction) | [0, 1] | — | contradicted if contra ≥ support | phase3 |
| Disagreement | 1 − leader's index (1.0 if no leader) | [0, 1] | — | gate ≤ 0.4 | phase3 + Hypothesis bounds |
| Source spread | max − min of leader's independent group strengths, if ≥ 2 groups | [0, 1] or none | single source → none | 3 dp | r2 hand case |
| Autonomy (low-risk actions) | leader ∧ ≥ 2 independent sources ∧ disagreement ≤ 0.4 ∧ data quality ≥ 0.3 ∧ top index ≥ 0.6 ∧ verification not BLOCKED / NOT_COMPLETED | boolean | any non-finite gate input → human approval (fail closed) | — | gate thresholds are engineering choices |
| Fall score | 0.40·gait slowing + 0.25·tremor increase + 0.25·deteriorating trend + 0.10·[missed ≥ 3], cap 1 | [0, 1] | invalid missed → missing (M3) | buckets below | hand cases |
| Seizure score | 0.35·[adherence < 0.8] + min(0.1·recent, 0.4) + 0.30·[epilepsy emergency pattern], cap 1 | [0, 1] | invalid adherence → missing (M3) | 0.80 is not below the threshold | hand cases incl. boundary |
| Deterioration score | 0.50·[measured deteriorating trend] | {0, 0.5} | — | — | retrieval no longer contributes (F12) |
| Risk bucket | ≥ 0.75 critical, ≥ 0.50 high, ≥ 0.25 medium, else low; **insufficient information is shown as "could not be assessed"**, never "low" | — | — | lower-inclusive edges tested | UI tested |
| Risk "confidence" | share of risk inputs available | [0, 1], coverage | — | 2 dp | labelled coverage, not probability |
| Data quality | completeness × valid_fraction; completeness = 1 − missing/5 expected modalities | [0, 1] | no values → valid_fraction 1 | 2 dp, **down** (M6) | key name is historical; it is completeness × validity |
| Personalisation | plan items when fall or seizure score ≥ 0.50 | — | — | — | engineering threshold; confidence `not_measured` |
| Change classification | Δ = current − baseline; relative Δ/\|baseline\|; stable band 0.05, adverse 0.20 (configurable), or a clinician-approved MCID with float tolerance | — | missing → unknown; non-finite → invalid; baseline 0 → undefined | tolerance 1e−9·MCID + 8 ulp | phase3 D02, test_metric_semantics |
| Trend (Mann–Kendall) | S = Σ sign(y_j − y_i); Var(S) with tie correction; lag-1 autocorrelation inflation (ρ capped at 0.9); z continuity-corrected; two-sided p | — | n < 3 or all identical → not assessed | — | test_longitudinal_math |
| Personal anomaly | z = (x − mean)/sd vs t₀.₉₇₅,ₙ₋₁·√(1 + 1/n) prediction interval; tiny-sd guard (Phase 3 D07) | — | insufficient history → not assessed | t table, Cornish–Fisher for df > 30 | phase3 |
| Monitoring (multivariate) | IsolationForest score vs 2nd percentile of own history; robust z with MAD·1.4826 (sd, then 1, if 0) | — | — | random_state fixed | engineering choice |
| Evaluation intervals | Wilson 95% interval | — | n = 0 → none | 3 dp | used in every report |

## C. Invariants checked by property tests
- Gate value is always finite and in [0, 0.75], for any float, None or string.
- Consensus index and disagreement are always finite and in [0, 1]. "Action permitted" implies ≥ 2 independent, positively weighted sources.
- Ordering of candidates depends only on similarity, then name (stable). Record history never changes it.
- Risk boundaries: 0.80 adherence adds nothing; 0.79 adds 0.35. Buckets are lower-inclusive.

## D. Not done or limits
- None of the weights (0.40/0.25/0.10, 0.35/0.30, 0.50) or gates (0.4, 0.6, 0.3) has clinical validation. They can only route work to a human; no automated clinical decision depends on them. Removing them altogether would leave no risk display, so they are kept and labelled.
- Embedding similarity was verified mathematically, not empirically: no embedding-model access here (see GEMINI_EVALUATION_REPORT.md).
- The consensus reliability weights are informal per-agent constants.

## E. Recheck in the validation sprint (22 Dec 2026, evening)
- **M1, M2, M3 hold.** Their tests pass unchanged. M1: non-finite similarity gives 0 at the gate and an explicit rejection. M2: zero-weight sources do not count as corroboration. M3: risk inputs outside their range are missing.
- Three further defects of the same kind were found and fixed: M4, M5, M6. All three erred towards permitting autonomous low-risk action. Restricted actions (medicines, diagnosis) always need a clinician and were never affected.
- **Practical reach today:** autonomy also needs two independent sources, and normally only the diagnostic agent supplies evidence, so no current workflow is known to have acted on these values.
- Risk scores and buckets: formulas re-read against the register, no change.
- The consensus is now also checked against an independent implementation in exact fractions.
