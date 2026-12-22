# Owner decisions on AI: consent (1) and fixed text (2)

**Status: decided by the owner on 22 Dec 2026 and implemented on the research branch. Not deployed; production still runs the old policy.**

- **Decision 1, option B:** every AI call on patient data needs the patient's own explicit consent. This replaces the setting of 24 Oct 2026 ("AI always on").
- **Decision 2:** when AI verification of an assessment did not complete, fixed template text is shown instead of model-written text.

## 1. The six calls
All go to Google Gemini through `app/ai/gemini_service.py`, masked first. Each re-reads the consent record immediately before the request, and again before every retry.

| # | Call | What is sent (masked) | Without consent the app uses |
|---|---|---|---|
| 1 | Symptom extraction | everything typed, with follow-up answers | the built-in phrase reader |
| 2 | Search embedding | the current-symptom part of the text | word-based search |
| 3 | Agent summaries (8 agents) | computed results: symptoms, conditions, scores, medicines | fixed sentences |
| 4 | Chat | the question, last messages, age, sex, conditions, latest assessment | an answer filled in from the record |
| 5 | Gap recognition | sentences not yet understood | rule-based detection only |
| 6 | AI output verification | patient sentences, agent outputs, check results | rule checks only, and the fixed template |

Knowledge-base ingestion also calls Gemini. It holds no patient data and stays separate (`privacy.system_scope`).

## 2. What counts as consent (`app/core/consent.py`)
All of these must hold; anything missing or unreadable means no:
1. the stored flag is exactly true;
2. who recorded it and when are stored;
3. a patient who has a login recorded it themselves. For a patient without a login, a clinician may record it after confirming that the patient was shown the text and agreed in person;
4. it is not older than `AI_CONSENT_VALID_FROM`, when that is set.

Signing up, signing in or accepting an account sets none of these. The API refuses agreement unless the request names the version of the consent text that was shown. Anyone who may edit the record can withdraw, at any time.

## 3. What the patient sees
- **Profile page:** the six uses, what masking does not remove, what works less well without consent, how to withdraw, and that text already sent cannot be recalled.
- **Symptom and chat screens:** one line saying whether AI processing is on, what that means, and a link to change it.

## 4. When the fixed template is used
Always, unless the AI review completed **and** the result was not blocked. That covers no consent, withdrawal, verification switched off, no model, timeout, invalid answer, model error, privacy failure and policy block. Details: AI_OUTPUT_VERIFICATION_REPORT.md, third addendum.

## 5. How I read three points you did not spell out
| Point | Choice made | Why |
|---|---|---|
| A review that completed but **blocked** the result | also uses the template | showing blocked model text would be worse |
| **Chat** answers written by the model | only when the latest assessment's review completed, and labelled "not checked by a second AI or a clinician" | the chat answer itself has no second check |
| Production startup with `REQUIRE_PATIENT_CONSENT=false` | refused | one wrong setting would undo decision 1 |

This is engineering information, not legal advice. Whether this consent wording meets the law that applies to you (for example India's DPDP Act), and what Google may do with the data on your API plan, needs someone qualified.
