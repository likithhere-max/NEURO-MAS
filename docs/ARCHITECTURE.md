# NEURO-MAS Architecture

**A Multi-Agent Collaborative System for Autonomous and Personalized Neurological Healthcare**

This document is the target architecture for the build produced in this session. It exists so that
every design decision can be traced back to one of the project's three pillars: **multi-agent
collaboration**, **autonomous operation**, and **personalized neurological healthcare**. If a
component in this codebase can't be explained by at least one of those three, it shouldn't be here.

## 1. Why this codebase looks the way it does

No prior codebase was uploaded to this session (see the project's opening exchange) — only a
neurological disease knowledge-base seed pack (`backend/data/`). This is therefore a from-scratch
build of a **runnable skeleton**, not an audit/refactor of an existing system. Section 44 of the
original brief ("audit before rewriting") doesn't apply for that reason; instead this doc plays the
role the target-architecture section of that audit would have played.

Given the brief's own instruction not to over-engineer a student project (its section 29), this
build prioritizes: a working closed loop end-to-end, genuine multi-agent collaboration you can see
happen, and honesty about what's simulated. It deliberately does not implement everything in the
original 44-section brief in one pass — see `docs/ROADMAP.md` for what's deferred and why.

## 2. System diagram

```text
                         PATIENT / CAREGIVER / CLINICIAN
                                      |
                         Symptoms, medication logs, wearable
                         summaries, vitals, caregiver notes
                                      v
                         ┌─────────────────────────────┐
                         │      DATA INTAKE AGENT       │  <- normalizes, flags missing data,
                         └──────────────┬──────────────┘     deterministic urgency triage
                                        v
                         ┌─────────────────────────────┐
                         │  EMERGENCY ESCALATION AGENT │  <- deterministic red-flag phrase match
                         └──────────────┬──────────────┘     (never an LLM judgment call)
                                        v
              ┌─────────────────────────┼────────────────────────┐
              v                         v                        v
     ┌────────────────┐      ┌───────────────────┐     ┌────────────────────┐
     │  NEURO-         │      │  SIGNAL ANALYSIS   │     │                     │
     │  DIAGNOSTIC     │      │  AGENT             │     │                     │
     │  AGENT          │      │  (tremor/gait       │     │                     │
     │  (symptom-KB     │      │  threshold checks;  │     │                     │
     │  overlap)        │      │  MODEL_NOT_AVAILABLE│     │                     │
     └────────┬────────┘      │  for EEG/EMG/video) │     │                     │
              │                └──────────┬─────────┘     │                     │
              └─────────────┬─────────────┘               │                     │
                             v                             │                     │
              ┌────────────────────────────┐               │                     │
              │  LONGITUDINAL AGENT        │  <- baseline vs current trend       │
              │  MEDICATION SAFETY AGENT   │  <- interactions, allergies,        │
              │  KNOWLEDGE / RAG AGENT     │     adherence; source citations     │
              └──────────────┬─────────────┘               │                     │
                             v                                                    │
              ┌────────────────────────────┐                                     │
              │  RISK STRATIFICATION AGENT │  <- heuristic_score, never claimed  │
              └──────────────┬─────────────┘     "validated_clinical_risk_score" │
                             v
              ┌────────────────────────────┐
              │  PERSONALIZATION AGENT     │  <- ΔP vs this patient's own baseline
              └──────────────┬─────────────┘
                             v
                 ┌───────────────────────┐
                 │  CONSENSUS ENGINE     │  typed-evidence support INDEX (not a probability)
                 └──────────┬────────────┘
                             v
                 ┌───────────────────────┐
                 │  SAFETY POLICY ENGINE │  <- deterministic, catalog-driven, the ONLY
                 └──────────┬────────────┘     authority on autonomy levels 0-5
                             v
                 ┌───────────────────────┐
                 │  AUTONOMOUS ACTION    │  <- proposes/executes low-risk actions;
                 │  ENGINE               │     restricted actions ALWAYS need a clinician
                 └──────────┬────────────┘
                             v
        PATIENT UI      CAREGIVER ALERT      CLINICIAN DASHBOARD
                             |
                             v
                    AUDIT LOG (every step, every agent, every decision)
```

## 3. Why an explicit async state machine instead of LangGraph

Section 34 of the brief allows substituting "another orchestration framework" if it's already better
integrated, and explicitly says not to add frameworks the project doesn't need (section 33). This
build implements `WorkflowState` (`backend/app/orchestrator/orchestrator.py`) as a plain dataclass
threaded through an async scheduler over the agent dependency graph `AGENT_DEPENDENCIES`
(`agents/registry.py`): agents run concurrently up to `MAX_AGENT_CONCURRENCY`, each under a timeout
bounded by the global `WORKFLOW_DEADLINE_SECONDS`; a dependency is an *ordering* edge, not a success
requirement; a timed-out/failed agent is recorded with a typed status and never silently dropped; the
deterministic emergency pre-scan runs first and is checkpointed before slow agents start. It produces the same properties a
LangGraph `StateGraph` would give here — typed state, an inspectable step-by-step trail, resumability
in principle — without adding a graph-execution dependency to a project whose actual complexity is in
the *agents and safety logic*, not the control flow between them. If the project later needs
conditional branching, cyclic re-analysis requests, or multi-turn human-in-the-loop pauses baked into
the graph itself, LangGraph becomes worth its weight — that's listed in `docs/ROADMAP.md`.

## 4. Agent responsibilities (implemented)

| Agent | File | Reliability weight | What it actually does |
|---|---|---|---|
| Data Intake | `agents/data_intake.py` | 0.90 | Normalizes raw input, computes `data_quality`, deterministic urgency triage |
| Emergency Escalation | `agents/emergency.py` | 1.00 | Deterministic red-flag phrase match only — no model in the safety-critical path |
| Neuro-Diagnostic | `agents/diagnostic.py` | 0.65 | Symptom-term overlap against the curated KB; confidence capped at 0.75 |
| Signal Analysis | `agents/signal_analysis.py` | 0.60 | Threshold checks on pre-extracted wearable summaries; `MODEL_NOT_AVAILABLE` for EEG/EMG/video/voice |
| Longitudinal / Biomarker | `agents/longitudinal.py` | 0.75 | Polarity-aware change classification plus per-metric within-person analysis (`app/ml/longitudinal.py`: Student-t point test, Theil–Sen/Mann–Kendall, self-starting CUSUM/EWMA); methods the data cannot support are `not_assessed`; `insufficient_data` with no history |
| Medication Safety | `agents/medication.py` | 0.85 | Allergy check and interaction lookup through the `DDISource` interface with seven distinct statuses (absence of a finding is never "safe"); **never** proposes a dose |
| Knowledge / RAG | `agents/knowledge.py` | 0.80 | Lexical retrieval over the curated, source-tagged disease KB |
| Risk Stratification | `agents/risk.py` | 0.70 | Weighted-factor `heuristic_score` (fall/seizure/deterioration) |
| Personalization | `agents/personalization.py` | 0.70 | ΔP-driven monitoring/education plan, tied to this patient's own data |
| Patient Copilot (excluded, not registered) | `agents/copilot.py` | – | Unused; see release/COPILOT_DECISION.md |

The **Orchestrator** (`orchestrator/orchestrator.py`) is not itself an agent in the registry — it's
the conductor that routes tasks, aggregates results into `upstream_results` for downstream agents (the
shared blackboard), runs consensus, and hands off to the safety engine.

## 5. Consensus and disagreement

Implemented in `core/consensus.py::compute_evidence_consensus`; full design in `docs/phase2/CONSENSUS_DESIGN.md`.
Agents contribute **typed, hypothesis-specific evidence** (`core/evidence.py`); a scalar confidence is never
reinterpreted as support. Only `completed` agents vote; correlated items share an independence group and count once;
knowledge retrieval is context only; contradiction is explicit. The result is an **uncalibrated support index**
(`score_kind = "uncalibrated_support_index"`, `calibrated = false`, `probability = null`) that *orders* hypotheses.
Ties give no leader. `disagreement = 1 − rank(leader)` (1.0 with no unique leader) and gates autonomy together with
data quality (`consensus_disagreement_threshold`, default 0.4). Today only the diagnostic agent supplies
rankable evidence, so the "consensus" is that agent's ranking and says so (`independent_sources = 1`). The legacy
`compute_consensus` formula remains in the module for compatibility only. Nothing here is clinically validated.

## 6. Safety architecture

`core/safety.py` is the single choke point every proposed action passes through — no agent, and no
LLM output, can bypass it. Rules are plain Python if/else (see `evaluate_action`), so the entire
decision space is unit-testable (`backend/tests/test_safety.py` exhaustively covers it):

1. Restricted action types (`prescription_modification`, `medication_initiation`,
   `diagnosis_confirmation`, `invasive_intervention`) **always** require clinician authorization —
   no confidence score, consensus, or emergency flag overrides this.
2. Clinician-defined per-patient restrictions override everything else.
3. The dedicated `emergency_escalation` action type executes immediately, independent of
   consensus/disagreement — but critically, this is scoped to that one action type. An active
   emergency does **not** silently reclassify unrelated low-risk actions (a medication reminder)
   as an escalation; those still pass their own confidence/disagreement gate. (This was a real bug
   caught and fixed during this session's own integration testing — see git history / test
   `test_active_emergency_does_not_reclassify_unrelated_low_risk_action`.)
4. Low-risk actions need confidence, data quality, and disagreement all within configured bounds.
5. Notification-only (RECOMMEND-level) actions are permitted more liberally since they only inform
   a human, never act on the patient directly.

## 7. Data model

`backend/app/schemas/patient_state.py` implements the P_t = [D_t, S_t, M_t, R_t, B_t, C_t, A_t, E_t]
vector from section 36 as named, inspectable sub-objects (not an opaque float array), persisted in **Supabase (Postgres)** through `backend/app/services/repository.py`
(`profiles`, `patients`, `conditions`, `observations`, `medications`, `allergies`, `longitudinal_metrics`,
`metric_readings`, `workflows`, `agent_event_log`, `alerts`, `actions`, `audit_events`, `symptom_assessments`, `chat_messages`). The schema and Row-Level-Security policies
live in the Supabase project and are **not in this repository** (see `docs/audit/OUTSTANDING_ISSUES.md` O1).
The earlier SQLAlchemy/SQLite layer was dead code and was removed. Writes are several separate inserts, not one transaction.

## 8. Title-lock check for this build

- **Multi-agent**: 10 agents with typed messages (`core/messaging.py`), a shared blackboard
  (`upstream_results` passed stage-to-stage), a consensus engine that can detect disagreement between
  agents, and a UI that visibly separates each agent's status/confidence/reasoning.
- **Autonomous**: explicit `AutonomyLevel` enum (0–5), an action catalog that maps every action type
  to a level, and a safety engine that is the sole authority on what executes without a human.
- **Personalized**: the Personalization Agent's output is provably a function of *this patient's*
  adherence/risk/longitudinal data (see `personalization_reasons` in its output), not a
  condition-name template.
- **Neurological-only**: the knowledge base (`backend/data/diseases_curated.json`) covers only
  neurological conditions (epilepsy, Parkinson's, Alzheimer's, stroke, peripheral neuropathy, MS,
  ALS, Huntington's, myasthenia gravis, Guillain-Barré); no other specialty was introduced anywhere
  in the schema, agents, or UI.

## 9. Synthetic research channel (added 2026-12-13)
```text
seeds -> ml/synthetic (generator) -> ml/research/train.py, progression_neural.py
                                        -> ml/research_artifacts/<task> (hash, card, gate)
                                                                   |
                         services/synthetic_research.py (hash, data kind, gate, abstention, versions)
                             |                          |                              |
          GET /patients/{id}/research-signal    GET /model-registry        POST /research-sandbox/{task}
                             |                  (Models page)              (generated input, or typed made-up text)
          Orchestrator.research_review
             |                        |
     DiagnosticAgent.research_view   LongitudinalAgent.research_view
          (clinicians only, computed on request, never stored; only if SYNTHETIC_RESEARCH_ENABLED)
```
**The research views are separate from the agents' work.** `execute()` of every agent, the consensus, the risk level,
actions, alerts and messages do not use any research model. The research views have no way to write a finding or a
score. Patients can read their own stored records and workflow responses, so research output is kept out of both.
The orchestrator review reports what was raised and what gave no answer, says that this is not reassurance, and
leaves a recorded urgent or high risk as it is. Tests run the seven agents with the channel off and on, compare the
results, and check that nothing research-related is stored. Data Intake records `structured_features` (stated,
denied or unknown symptoms, with provenance, urgent-warning and context notes).

The neural course model is served by a numpy forward pass (`ml/research/gru_numpy.py`), so the app needs no PyTorch.

## Model lifecycle and monitoring (2026-12-13)
Training writes candidates; `ml/research/registry.py` checks, promotes, archives and rolls back served models.
`app/services/model_monitor.py` counts outcomes in memory (no inputs or identifiers) for the clinician-only
`/model-monitoring` route. Symptom text is read by `app/services/symptom_language.py` before any model sees it.

## Expo additions (December 2026)

```text
START_DEMO.bat -> demo/start.py
                    |-- demo/demo_server.py : real FastAPI app + in-memory database + demo sign-in (127.0.0.1:8000)
                    |-- next start          : real web app (127.0.0.1:3000)
```

- **Demo mode** is announced by the server (`GET /api/v1/system/demo`, present only in the demo server). The web app
  then shows a permanent banner and one-click sign-in. Language-model calls are switched off.
- **Built-in symptom reader** (`app/services/symptom_extraction.py`, on top of `symptom_language.py`): used only when
  `SYMPTOM_READER_FALLBACK=true` (default off) and the language model is blocked or fails. The response says which
  reader was used (`extraction_method`) and the screen repeats it.
- **Agent pipeline view** (`frontend/components/AgentPipeline.tsx`): draws the statuses and times the server streams.
  The optional replay is labelled as slowed down.

