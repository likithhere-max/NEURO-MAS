# System inventory — NEURO-MAS release candidate

> **Update, evening of 22 Dec 2026** (`release/ai-layer-2026-12-22`). New modules: `ai_synthesis.py` (final explanation), `ai_recovery.py` (help when the search finds nothing, recovery log), `api/routes/system.py` (public AI settings). New screens: prototype notice, final explanation, recovery log, step list. Order of steps, agents, requests and settings: **AI_ARCHITECTURE.md**, which wins over this file where they differ.

Date 22 Dec 2026 · branch `research/gap-verification-2026-12-22` · production runs `c768b9f` (untouched).
Traced from code, not from earlier reports. "Invoked" means reached on a real request path, verified by the end-to-end and browser runs (END_TO_END_TEST_REPORT.md).

## 1. Request paths

| Path | Entry | Steps actually executed |
|---|---|---|
| Symptom assessment (main patient path) | `POST /api/v1/workflows/symptom-assessment/{patient_id}` (and `/stream`) | load patient (RLS-scoped client) → idempotent replay check → extraction (Gemini with patient consent, else built-in reader if `SYMPTOM_READER_FALLBACK`) → grounding against the patient's words → Clinical Gap Recognition (deterministic; model pass only with patient consent, non-urgent) → `run_workflow` → persistence → observations → assessment row → notifications → response |
| Structured assessment | `POST /api/v1/workflows/neurological-assessment/{patient_id}` | structured symptoms → `run_workflow` → persistence |
| Chat | `POST /api/v1/patients/{id}/chat` (routes/chat.py) | case context from stored results → Gemini (patient consent and a reviewed latest assessment) or a fixed answer from the record → wording filter |
| Reports | routes/reports.py | PDF/image upload → OCR/parse → reviewed save |
| Monitoring, history, alerts, actions, caregivers, auth | routes/*.py | CRUD through RLS-scoped clients; auth via Supabase Auth |

`run_workflow` (app/orchestrator/orchestrator.py), in order:
1. deterministic emergency pre-scan on the raw text → durable checkpoint `prescan`
2. nine agents in dependency order (timeouts, global deadline, bounded concurrency)
3. consensus over typed hypothesis evidence
4. deterministic output verification
5. emergency escalation action built → checkpoint `emergency_action`
6. AI output verification (patient consent only; consent re-read just before sending)
7. final safety gate (BLOCKED / NOT_COMPLETED → every non-emergency action needs a human)
8. non-emergency actions
9. post-action emergency check → combined verification
10. fixed template instead of model text unless the AI review completed and nothing was blocked (`safe_presentation`)

## 2. Agents

| Agent (registry name) | Invoked | Depends on | Output used by | Model use |
|---|---|---|---|---|
| data_intake_agent | yes | — | all | narrative only (template fallback) |
| emergency_escalation_agent | yes | data_intake | orchestrator (OR with pre-scan; failure → emergency) | none |
| neuro_diagnostic_agent | yes | data_intake | knowledge, risk, consensus, verifier | embeddings (retrieval) + narrative |
| signal_analysis_agent | yes (skips without signals) | data_intake | risk | narrative |
| longitudinal_agent | yes (insufficient_data without series) | data_intake | risk, personalization | narrative |
| medication_safety_agent | yes | data_intake | personalization, verifier | narrative |
| knowledge_agent | yes | neuro_diagnostic | verifier | narrative |
| risk_stratification_agent | yes | intake, diagnostic, signal, longitudinal, emergency | personalization, verifier | narrative |
| personalization_agent | yes | risk, longitudinal, medication | actions | narrative |
| patient_copilot_agent | **excluded**: removed from the registry on 22 Dec 2026 (COPILOT_DECISION.md); file kept, unused | — | — | — |
| Notifier | service, not an agent; channel `none` by default | — | — | none |
| Gap recognition | service, before the agents | — | narrative_context, verifier | optional, consent-gated |
| Deterministic output verification | service, in orchestrator | — | gate, UI | none |
| AI output verification | service, in orchestrator | — | gate, UI | Gemini, consent-gated, redacted |

A failed or timed-out agent is recorded in `failed_agents` and makes the run `degraded`; it is reported as absent, never negative. A crash of the emergency agent fails closed (emergency). The verifier reports `agent_failed` and `agent_missing`. Agents only read their dependencies' results (`_upstream_view`) and write their own `AgentResult`. No agent writes another agent's result. The orchestrator copies, and does not edit.

## 3. External AI calls (all through `app/ai/gemini_service.py` → `privacy.authorize_external_call`)

| Caller | Purpose | Function | Consent required | Retries | Timeout | Output check |
|---|---|---|---|---|---|---|
| symptom_extraction | free text → profile | generate_structured | **patient consent**, re-read before each send and retry | 3, transient only | 30 s/request; 8 s budget if urgent | schema + grounding against text |
| gap_recognition | uncovered clauses → findings | generate_json_with_meta (one shot) | **patient consent**, re-read before send | none | 6 s | strict parse + evidence validation |
| ai_output_verification | independent review | generate_json_with_meta (one shot) | **patient consent**, re-read before send, redaction mandatory | none | 20 s | strict schema + evidence + correction rules |
| knowledge_retriever | query embedding | embed_text | **patient consent**, same | 3 | 30 s | vector length; lexical fallback |
| 8 agent narratives | phrasing of computed results | generate_structured | **patient consent**, same | 3 | 30 s | template fallback on any failure |
| chat_assistant | patient/clinician chat | generate_structured | **patient consent**, same; and a completed review of the latest assessment | 3 | 30 s | wording filter, consent-aware fallback |
| llm_provider (copilot) | unused | — | — | — | — | — |

No module other than `gemini_service.py` imports the Google SDK (checked by grep). Logs carry model, latency, token counts and error class, never prompt or response text.

## 4. Data stores
- **Supabase Postgres** (production `neuro-mas`): profiles, patients and patient-scoped tables, workflows, agent_event_log, audit_events, actions, alerts, symptom_assessments, chat_messages, observations, caregiver_links, notifications, knowledge_chunks (16 rows, pgvector 768). Migrations are in `backend/scripts/migration_*.sql`, applied in the order of `tests/local_db/stack.py::MIGRATIONS`.
- **Knowledge base source**: `backend/data/diseases_curated.json` (16 entries, live). Unreviewed proposals are in `backend/data/kb_proposals/2026-12-22.json` and are loaded only with `KB_INCLUDE_PROPOSALS=true` (default false).
- **Uploaded report files are not stored.** They are read in memory; only the values the person confirms are saved, with a file hash. The application does not use Supabase Storage (an earlier version of this inventory said it did).

## 5. Configuration that changes behaviour (no secrets listed)

| Setting | Default | Production | Note |
|---|---|---|---|
| EXTERNAL_PROCESSING_MODE | redacted | redacted | the verifier refuses anything else |
| REQUIRE_PATIENT_CONSENT | **true** | old code: false. New code refuses to start in production without true | all six patient-data calls |
| AI_CONSENT_VALID_FROM | empty | not deployed | older consent records no longer count |
| AI_OUTPUT_VERIFICATION_ENABLED | true | not deployed | new |
| AI_VERIFIER_TIMEOUT_S | 20 | not deployed | new |
| KB_INCLUDE_PROPOSALS | false | must stay false | proposals unreviewed |
| SYMPTOM_READER_FALLBACK | **true** | must be true | built-in reader without consent or without Gemini; required by the setting above |
| ALLOW_UNVERIFIED_EMAIL_SIGNUP | false | true (owner decision) | |
| SERVER_CONTROLLED_RESULTS | — | true | |

## 6. Deployment (read only; nothing changed)
- Render `neuro-mas-api`: Docker, single `uvicorn` process (Dockerfile CMD). Concurrency depends on the event loop not being blocked (see PERFORMANCE_REPORT.md).
- Netlify `nuromass`: static and SSR Next.js; `NEXT_PUBLIC_API_BASE_URL` is set at build time.
- Supabase `neuro-mas` (`cnopzywbjkhkcgqyunpu`); test project `rtzpezgkjzsrsouihkhf` (fictional data).
