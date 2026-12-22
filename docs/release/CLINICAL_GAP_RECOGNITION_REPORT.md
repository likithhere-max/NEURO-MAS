# Clinical Gap Recognition

> **Update, evening of 22 Dec 2026.** Defects found by a third unseen set and fixed in general form: "steady when they are resting" was read as a resting tremor (so "my hands shake when I drink tea" found nothing); "my face isn't drooping" was not read as a denial; "Mother keeps forgetting" was read as the patient's; "as a toddler" and "recovered fully" were not read as past; "which I always used to do" was read as past instead of lost now.

Code: `backend/app/services/gap_recognition.py`, `clinical_text.py`, `symptom_extraction.py` (grounding).
Tests: `tests/research/test_r3_gap_recognition.py` (25), r1, r8.

## What it does (in the real request path, before the agents)

1. **Grounding.** Every extracted symptom is checked against the patient's words:
   - the quote must occur in the text;
   - a side is kept only if the words state it;
   - the status of the clause the quote came from wins (denied, past, hypothetical, someone else's);
   - origin is set to `reported` or `inferred`.
2. **Deterministic detection** (always, no network). It finds:
   - current clauses with symptom content that no extracted symptom covers;
   - a stated side, course, severity or frequency the covering symptom lacks;
   - a stated duration the profile lacks;
   - **new today:** triggers ("when I chew", "triggered by bright lights") and relieving factors ("Ibuprofen helps", "gets better when I rest"), taken from every current clause.
3. **Deterministic repair, in the patient's exact words only:**
   - side, course and frequency, only when exactly one symptom covers the clause;
   - duration;
   - triggers and relief at profile level, without guessing which symptom they belong to;
   - a symptom from an uncovered clause only when the built-in reader recognises a concept there.

   Severity is never repaired: "terrible" is the patient's word, not a grade. Existing values are never overwritten, and duplicates are not added.
4. **Optional model pass.** It runs only for clauses still uncovered, only with the **patient's** consent (re-read before sending), never for urgent text, and as one request bounded to 6 s that cannot outlive its deadline. Every finding is validated:
   - the quote must be in a gap clause;
   - the side must be as stated;
   - the clause status wins;
   - condition names are rejected;
   - interpretations are kept apart as "inferred" and never sent as symptoms.
5. **Surfacing.** Statements still not understood are listed for the clinician (`unresolved_statements`). The output verifier independently re-checks coverage against what reached the agents and warns on each one.

Statuses: not_needed · repaired_deterministically · skipped_urgent · model_not_permitted · model_not_configured · model_failed · model_completed.

## Provenance kept
For every symptom:
- `evidence` (exact quote) and `evidence_in_text`;
- `origin` (reported or inferred) and `source` (extraction, built_in_reader, gap_recognition_rules or gap_recognition);
- `status` (present, uncertain, denied, past, hypothetical).

Not-current symptoms are kept in `narrative_context.not_current_symptoms` and are **not** given to the agents as symptoms.

## Defects found and fixed today
- Triggers and relieving factors were not checked at all. They are now detected, kept verbatim and tested.
- Third-party clauses with no recognised symptom ("My sister has jerky movements", found by the independent holdout) were read as the patient's. They are now `other`.
- "I don't take X" was not read as a denial, and "my mum takes X" was not read as someone else's.
- In a clause with two symptoms ("my right eyelid droops and I see double"), the side was reported as missing from the symptom it did not belong to (3 false positives in the holdout). Only clause-level gaps are now reported when nobody carries the attribute.
- The model pass used the global policy instead of patient consent, and retried after its deadline. It now needs patient consent, re-read before sending, and makes one request.

## Measured
- Unit and integration tests: 25 (r3) + r1 + r8, all passing.
- Holdout (independent): the deterministic verifier, which re-runs coverage, had 3/6 false positives on correct cases before the multi-symptom fix and 0/6 after. The "after" figure is in-sample now.
- Latency: about 1–3 ms per assessment (deterministic part).
- **Not measured:** the model pass on real Gemini (no access).

## Known limits
- Clause splitting is on sentence ends and contrast words only.
- "My father has a tremor and so do I" is now read as the patient's too (fixed in the validation sprint, with "never had a headache like this" and "no strength in my legs").
- The trigger and relief patterns are English and limited.
