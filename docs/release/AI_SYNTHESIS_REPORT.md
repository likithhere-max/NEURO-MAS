# Final AI explanation: design and evaluation

Code: `app/services/ai_synthesis.py`, `safe_presentation.py`; screen: `FinalExplanation.tsx`.

## Design
- **Input:** numbered evidence items: the patient's sentences, symptoms, denied symptoms, conditions with shared words, knowledge-base passages, risk, medicines, trends, failed parts, recovery log, review findings.
- **Output:** short sentences in seven sections, each with the ids it rests on. The patient view and the clinician view show different sections. A button shows what each sentence rests on.
- **The model is not trusted.** Rules check every sentence:

| Fault | Consequence |
|---|---|
| diagnosis as fact, changed risk level, medicine instruction, playing down, denied symptom as present, false certainty, hidden failure, score as probability | the **whole** text is discarded, fixed text is shown |
| wrong number, side, condition, symptom or medicine; no valid reference; **a word that is neither in the cited items nor neutral** | that sentence is removed; the screen says how many |
| overview, findings or uncertainties left empty | whole text discarded |

- Emergency message, risk sentence and next steps are fixed server text. **In a possible emergency no AI text is written at all.**
- Structured results are never changed. A refused sentence is not stored.

## Evaluation of the sentence checks

Sets written by a separate AI agent from a brief, without sight of the code. No human or clinician checked the labels. Each was committed with its hash **before** its first run (`git log -- backend/data/synthetic`).

| Set | Checker at that time | Faulty sentences that passed | True sentences refused |
|---|---|---|---|
| 3rd (120) | lists of forbidden wording | 14/60 (23%) | 14/60 (23%) |
| 4th (120) | the same lists, extended after the 3rd | **19/60 (32%)** | 18/60 (30%) |
| **5th (120)** | whitelist of words from the evidence | **1/60 (1.7%, 95% CI 0.3 to 8.9%)** | 22/60 (37%) |

- Extending lists after the 3rd set did not help on the 4th. That is why the design changed to a whitelist.
- The 5th set was written in the style the prompt asks for (short, reusing the items' words). It measures that situation, not free prose.
- The one miss ("so you do not need to see a clinician") is now refused. All three sets are development data from here on; there is no unseen number for the final code.
- Refusing a true sentence costs a sentence. Passing a false one could mislead someone. The balance is deliberate.

## Known limits
- The checks do not understand meaning. A wrong statement built only from allowed words can pass.
- **The quality of real Gemini explanations has not been measured.** How often the text is discarded on the live service is only known from the few assessments in FINAL_RELEASE_STATUS.md.
