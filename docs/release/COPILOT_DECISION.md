# PatientCopilotAgent: excluded from the release candidate

Decision, 22 Dec 2026: **excluded**. It is no longer in the agent registry. The file `backend/app/agents/copilot.py` stays, unused.

## What was found
- No workflow ever ran it: it was in the registry but not in `AGENT_DEPENDENCIES`. `/api/v1/agents/status` still listed it, so the app presented ten agents while nine work.
- It had no tests.
- If called, its text would reach a patient **without** output verification: the verifier checks results of the nine workflow agents only.
- It reports a fixed `confidence = 1.0` ("generation succeeded"), which reads as certainty.
- Its Gemini path would be one more external call under the global consent setting. Its "Anthropic" provider is a stub that returns the template.
- What it was meant to do (plain-language explanation) is already done by the patient chat, which has an emergency scan, wording filters, a citation check and a fallback.

## Before adding it back
1. A clear need that chat and the agent summaries do not meet.
2. Its text goes through `output_verification` like every other agent summary.
3. The patient's own consent, re-read before sending (`require_consent=True`).
4. No `confidence` value.
5. Tests for failure, refusal, denied symptoms and emergency wording, then clinician review of sample texts.

Guard: `test_copilot_is_not_presented_as_a_working_agent` checks that the registry lists exactly the agents that run.
