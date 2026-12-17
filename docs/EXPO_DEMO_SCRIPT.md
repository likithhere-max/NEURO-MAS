# Expo demo script (about 2 to 3 minutes)

**Before the judge arrives:** run `START_DEMO.bat`. Tab 1: sign-in page. Tab 2: sign-in page. Restart the demo after
each full run-through so the data is fresh.

**Opening line:** "NeuroCare AI is a team of small software agents that helps a clinician review a neurology patient.
It does not diagnose. Everything you see uses an invented patient."

| Time | Do | Say |
|---|---|---|
| 0:00 | Tab 1: click **Patient: Asha** | "Asha is 64, invented, with Parkinson's on her record." |
| 0:15 | **Assess symptoms** → **Use the demo example** → **Analyze Symptoms** | "She describes her symptoms in normal words." |
| 0:30 | Point at **How the agents worked together** → **Replay step by step** | "An orchestrator runs them in order. These took milliseconds, so this replay is slowed down." |
| 1:00 | Scroll to **Medication safety** | "It flags that a recently added antipsychotic can work against her Parkinson's medicine." |
| 1:15 | **Risk and monitoring** | "Her walking speed is falling compared with her own past readings." |
| 1:25 | **Proposed next steps** | "The system only proposes. A clinician must approve." |
| 1:35 | **Back to Dashboard** → **Records** | "What she typed is kept in her history." |
| 1:45 | Tab 2: **Clinician: Dr. Demo** → **Open patient record** | "The doctor sees the same case." |
| 2:00 | **Notifications** → **Approve** | "Now the step is approved by a person." |
| 2:15 | Tab 1: **Assess symptoms**, type `My face is drooping and I cannot speak properly` → **Update Assessment** | "Possible stroke signs: a fixed rule warns at once. No AI decides this." |

**Closing line:** "It is a research prototype. It has not been clinically validated."

## Questions a judge may ask
| Question | Honest answer |
|---|---|
| Is this using AI now? | No language model in this demo, so it runs offline and no data leaves the laptop. The full app can use Gemini to read symptoms. |
| How accurate is it? | We have not measured clinical accuracy and do not claim any. The match score shows symptom overlap, not probability. |
| Why is Parkinson's first? | Her symptoms overlap with it, and it scores higher because it is already on her record. The screen says so. |
| How many drug interactions do you check? | A small table of 5 rules plus allergy matching. "Nothing found" never means safe. A licensed interaction database is future work. |
| How many conditions? | A curated list of 16, still waiting for clinician review. |
| Are these real agents or one prompt? | Separate modules with their own inputs, outputs, statuses and time limits. Today only the diagnostic agent scores conditions. |
| Does the doctor get a message? | No. No email or SMS channel is connected. Alerts appear inside the app. |
| Is patient data safe? | The real app uses sign-in and database row rules. This demo does not test those rules, and the live setup still has open security tasks. |
