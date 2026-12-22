# AI architecture (22 Dec 2026, evening)

**Principle.** Agents, machine-learning models, rules and retrieval produce the results. AI sits above them: it helps where they could not finish, reviews what they produced, and explains it. It never replaces a result, a score or a rule.

## Order of one assessment

| # | Step | Who does it | If it fails |
|---|---|---|---|
| 1 | Emergency scan of the raw words | rules, no network | cannot be skipped or delayed by AI |
| 2 | Reading the words | Gemini reader; built-in phrase reader as the second way | built-in reader, marked "partial" |
| 3 | Gap recognition | rules, then one AI pass on sentences nobody understood | sentence stays "not understood" and is shown |
| 4 | Nine internal agents (table below) | rules, ML, retrieval | the agent is marked failed or timed out; the others go on |
| 5 | Search help | AI, only if retrieval found nothing supported | "no condition" stands |
| 6 | Rule checks of every result against the words | rules | outcome NOT_COMPLETED, actions held |
| 7 | Emergency action recorded | rules | – |
| 8 | **Independent AI review** | Gemini, separate prompt and context | "not completed", fixed text |
| 9 | Final safety gate | rules | non-emergency actions held |
| 10 | **Final AI explanation** | Gemini, then rule checks on every sentence | fixed text |
| 11 | Saving, showing | – | – |

Step 8 is asked for in every assessment while AI is on. Step 10 follows when the review completed without a block and there is no emergency; otherwise fixed text is shown. Both are called in `app/orchestrator/orchestrator.py`; no route can skip them.

## Which agents really execute

| Agent | Method | Model or data |
|---|---|---|
| data_intake | rules | structured symptoms, data quality |
| emergency_escalation | rules | red-flag wording |
| neuro_diagnostic | retrieval (embeddings, else weighted word overlap) + support rule | knowledge base, 16 conditions |
| medication_safety | rules; optional openFDA label lookup | interaction and allergy tables |
| longitudinal | statistics and ML | baseline comparison, personal anomaly detection |
| signal_analysis | signal processing | wearable or uploaded signals, only if present |
| knowledge | lookup | sources of the listed conditions |
| risk_stratification | formula | not clinically validated |
| personalization | rules | proposed steps for a clinician |

"Seven roles" on the poster are these nine modules grouped. Agents with no input report "insufficient data"; that is not a success. One AI summary per agent existed before; on the hosted server it is off (`AGENT_AI_SUMMARIES_ENABLED=false`), because one reviewed explanation at the end needs one request instead of eight.

## External requests of one assessment (hosted settings)

| Purpose | When | Limit | Retry |
|---|---|---|---|
| Reading | always | 30 s budget of the reader | transient errors only |
| Embedding of the current symptoms | always | – | transient errors only |
| Gap pass | sentences left over | 8 s | no |
| Search help | nothing found, not an emergency | 10 s | once, transient, if at least half the time is left |
| Review | always | 20 s | same |
| Explanation | review completed, not blocked, not an emergency | 25 s | same |

## The policy (owner decision, replaces consent-first for the college prototype)

| Setting | Hosted value | Meaning |
|---|---|---|
| `AI_PROCESSING_ENABLED` | true | **the one switch.** false: no request, no retry, no embedding, no chat model; built-in reader and fixed text; every screen says so. Read again before each request and each retry |
| `PROTOTYPE_FICTIONAL_DATA_ONLY` | true | notice on every page; sign-up asks for "invented information only" |
| `REQUIRE_PATIENT_CONSENT` | false | AI is on unless the record says no. **This is a setting, not consent; nothing is written as consent.** `true` brings back the patient's own consent for every call. Production refuses `false` unless the prototype flag is true |

A patient (or clinician) can turn AI off for one patient. Masking, minimisation and the privacy gate are unchanged: every request passes `app/core/privacy.py`. Masked text is not anonymous.

## What this does not show
Nothing here is clinical validation. "PASS" means that no fault of the known kinds was found.
