# AI fallback and recovery

Code: `app/services/ai_recovery.py`, `gap_recognition.py`, `app/agents/diagnostic.py`. Tests: `tests/test_ai_layer.py`, `tests/research/test_r3_gap_recognition.py`.

**Triggers are states, never confidence thresholds.**

| State | What happens | Result is marked |
|---|---|---|
| AI reader failed, off or not allowed | built-in phrase reader | partial |
| Neither reader worked | only the safety rules run | unresolved |
| A sentence was not understood | rules, then an AI pass that must quote the patient | recovered, or unresolved |
| Retrieval found no supported condition | AI may map the patient's **exact phrase** to a symptom term that **already exists** in the knowledge base; the normal search runs again | partial, or unresolved |
| Agent failed or timed out | **nothing replaces it** | unresolved; the reviewer and the reader are told |
| Candidate without support, contradiction, invalid output | the rule checks remove or flag it | in the check list |
| AI review or explanation failed | fixed text from the record | "AI verification was not completed" or "completed, but the explanation could not be used" |

## Limits built in
- The phrase must be in a current statement (not denied, past, hypothetical or about someone else), and the term must be in the knowledge base word for word. Anything else is rejected and recorded.
- A recovered condition is labelled on every screen, has confidence 0 and cannot help an action run by itself.
- The first, empty search result is kept.
- No search help in an emergency.
- The log (`verification.recovery`) stores component, trigger, what was done, evidence and state. It is saved with the assessment.

## Not measured
How often the real model maps a phrase correctly. The tests replace the model.
