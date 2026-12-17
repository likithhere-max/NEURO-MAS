"""
Neuro-Diagnostic Agent (spec 6.3).

Performs symptom-based condition matching against the curated neurological
knowledge base, via real semantic search (Gemini embeddings + Supabase
pgvector -- see app/rag/knowledge_retriever.py), automatically falling back
to literal keyword overlap if the embedding/database pipeline is ever
unavailable. Either way, this stays a heuristic retrieval signal, NOT a
trained diagnostic classifier -- confidence is capped conservatively so the
system never "claims certainty from insufficient information."

Gemini's role in narrative generation is deliberately narrow, same principle
as the risk agent: it only turns the already-computed candidate list into a
plain-language explanation. It never adds a candidate, never changes a
confidence score, and never states a definitive diagnosis --
`requires_human_review` stays hardcoded True regardless of what Gemini says.
"""
from __future__ import annotations

import asyncio
import logging

from pydantic import BaseModel

from app.agents.base import BaseNeuroAgent
from app.core.evidence import Direction, EvidenceType, HypothesisEvidence
from app.ai.gemini_service import GeminiServiceError, generate_structured
from app.core.config import get_settings
from app.services import diagnosis_model, symptom_features, synthetic_research
from app.services.knowledge_base import get_knowledge_base
from app.core.messaging import EvidenceItem
from app.rag import knowledge_retriever
from app.schemas.agent import AgentFinding, AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import PatientState

logger = logging.getLogger("neuromas.agents.diagnostic")

MAX_HEURISTIC_CONFIDENCE = 0.75  # never let a retrieval-based score claim near-certainty


class _DiagnosisNarrative(BaseModel):
    """Gemini's structured output -- ONLY a narrative explanation of the
    candidate list we already computed. No numeric or candidate-list field
    exists on this schema, so Gemini has nothing to fabricate a diagnosis
    or confidence score into."""
    explanation: str


async def _explain_diagnosis_with_gemini(candidates: list[dict], red_flags: list[str]) -> str | None:
    """
    Best-effort: turns the already-computed, deterministic candidate list
    into a clinician-readable explanation. Returns None on any failure so
    the caller falls back to the plain template sentence -- this must never
    crash the agent or cause it to invent a candidate or confidence number.
    """
    candidate_lines = "\n".join(
        f"- {c['preferred_name']} (confidence={c['confidence']}, "
        f"matched symptoms: {', '.join(c['matched_terms']) or 'none'})"
        for c in candidates
    )
    # These are the knowledge base's generic "warning signs to check for" for the candidate conditions. They
    # are NOT findings detected in this patient, so the prompt must not let the model present them as such.
    red_flag_line = (
        "Generic warning signs a clinician should check for in these candidate conditions (taken from the "
        "knowledge base; NOT findings reported or detected in this patient, so never say the patient has "
        f"them): {', '.join(red_flags)}."
        if red_flags else "No warning-sign checklist is listed for these candidates."
    )

    prompt = (
        f"A symptom-retrieval heuristic (not you) produced these candidate neurological "
        f"conditions, ranked by confidence (capped at {MAX_HEURISTIC_CONFIDENCE} since this is "
        f"a retrieval heuristic, not a validated diagnostic model):\n{candidate_lines}\n\n{red_flag_line}\n\n"
        "Write a 2-4 sentence plain-language explanation for a clinician of what this candidate "
        "list suggests and why, based only on the information above. Do not add new candidate "
        "conditions, do not change or invent confidence numbers, and do not state a definitive "
        "diagnosis -- always make clear this requires clinician review."
    )
    try:
        result = await asyncio.to_thread(
            generate_structured,
            prompt,
            _DiagnosisNarrative,
            system_instruction=(
                "You explain already-computed differential-diagnosis candidates from a symptom "
                "retrieval heuristic in plain language for a clinician. You never add new "
                "candidates, never change confidence scores, and never assert a definitive "
                "diagnosis. This is a demo system, not medical advice, and all output requires "
                "clinician review."
            ),
        )
        return result.explanation
    except GeminiServiceError as exc:
        logger.warning("gemini_diagnosis_narrative_failed error=%s", type(exc).__name__)
        return None


PLACEHOLDER_SYMPTOM_NAMES = {"patient-reported symptoms (verbatim)"}


def _ask_about(candidates: list[dict], said: list[str]) -> dict[str, list[str]]:
    """For the leading candidates, listed symptoms the patient has not mentioned: questions for the clinician."""
    words = set(" ".join(said).lower().split())
    known = {d["preferred_name"]: d.get("symptoms") or [] for d in get_knowledge_base().list_all()}
    out = {}
    for c in candidates[:3]:
        missing = [s for s in known.get(c["preferred_name"], []) if not words & {w for w in s.lower().split() if len(w) > 3}]
        if missing:
            out[c["preferred_name"]] = missing[:4]
    return out


def _trained_model(text: str, age: int | None) -> tuple[dict | None, str | None]:
    folder = getattr(get_settings(), "diagnosis_model_path", "")
    if not folder:
        return None, None
    bundle, why = diagnosis_model.load(folder)
    if bundle is None:
        return None, why
    from ml.training.diagnosis import predict
    return predict(bundle, text, {"age": age}), None


class NeuroDiagnosticAgent(BaseNeuroAgent):
    name = "neuro_diagnostic_agent"
    capabilities = ["differential_diagnosis", "syndrome_matching"]
    reliability_weight = 0.65  # heuristic retrieval matcher -> moderate trust

    def research_view(self, state: PatientState, observations: list[dict] | None) -> dict | None:
        """SYNTHETIC research output for a clinician. Separate from execute(): nothing here becomes a finding, a
        confidence or a consensus input. None when the channel is off."""
        if not synthetic_research.enabled():
            return None
        if not observations:
            return {"label": synthetic_research.LABEL, "note": synthetic_research.NOTE, "status": "abstained",
                    "reason": "no saved symptom assessment yet"}
        return synthetic_research.signal("symptoms", features=symptom_features.extract(observations, state))

    async def execute(self, task: AgentTask, state: PatientState) -> AgentResult:
        observations = (task.input_payload or {}).get("observations", [])
        # Audit fix (High): `name or free_text` meant the placeholder name "patient-reported symptoms
        # (verbatim)" (see symptom_extraction) was used as the retrieval query while the patient's actual
        # words in free_text were IGNORED. Query with the real name AND the free text, never the placeholder.
        symptom_terms = []
        for o in observations:
            if not isinstance(o, dict) or o.get("modality") != "symptom":
                continue
            name = (o.get("name") or "").strip()
            if name and name.lower() not in PLACEHOLDER_SYMPTOM_NAMES:
                symptom_terms.append(name)
            free_text = (o.get("free_text") or "").strip()
            if free_text and free_text not in symptom_terms:
                symptom_terms.append(free_text)
        symptom_terms = [t for t in symptom_terms if t]
        known_conditions = state.disease_state.conditions or []

        if not symptom_terms:
            return AgentResult(
                agent_name=self.name,
                task_id=task.task_id,
                status=AgentStatus.INSUFFICIENT_DATA,
                confidence=0.0,
                warnings=["no_symptom_data"],
                requires_human_review=False,
                reasoning_summary="No symptom observations were provided; diagnostic matching skipped.",
                raw_payload={"candidate_conditions": [], "missing_information": ["symptoms"]},
            )

        candidates = await knowledge_retriever.match_symptoms(symptom_terms, known_conditions, top_k=5)

        evidence: list[EvidenceItem] = []
        red_flags: list[str] = []
        for c in candidates:
            if c["retrieval_method"] == "semantic_embedding":
                description = (
                    f"Semantic similarity {c['retrieval_score']} with {c['preferred_name']} "
                    f"(embedding-based retrieval)"
                )
            else:
                description = (
                    f"Symptom overlap with {c['preferred_name']}: {', '.join(c['matched_terms']) or 'none'} "
                    f"(lexical fallback -- semantic search unavailable)"
                )
            evidence.append(EvidenceItem(
                source_type="knowledge_base",
                description=description,
                reference=(c["source_urls"] or [None])[0],
                strength=round(min(max(c["retrieval_score"], 0.0), 1.0), 2),
            ))
            red_flags.extend(c["red_flags"])

        top_confidence = candidates[0]["confidence"] if candidates else 0.0
        used_fallback = any(c["retrieval_method"] == "lexical_fallback" for c in candidates)

        missing_info = []
        if not observations or len(observations) < 2:
            missing_info.append("Limited observation set; consider requesting EEG/EMG, imaging, or lab workup per differential.")

        findings = [
            AgentFinding(
                label=f"candidate:{c['preferred_name']}",
                detail=f"confidence={c['confidence']}, matched={c['matched_terms']}",
                severity="info",
                value=c["confidence"],
            )
            for c in candidates
        ]

        model_output, model_problem = await asyncio.to_thread(
            _trained_model, ". ".join(symptom_terms), state.demographics.age)
        for r in (model_output or {}).get("ranked", [])[:3]:
            findings.append(AgentFinding(
                label=f"model_candidate:{r['label']}",
                detail=f"trained model probability={r['probability']} (research use; not externally validated)",
                severity="info", value=r["probability"]))

        template_summary = (
            f"Matched {len(candidates)} candidate condition(s) via symptom retrieval "
            f"against the curated knowledge base. Top candidate confidence capped at "
            f"{MAX_HEURISTIC_CONFIDENCE} to reflect that this is a retrieval heuristic, not a "
            f"validated diagnostic model."
        )
        warnings = ["heuristic_retrieval_only_not_a_clinical_diagnosis"]
        if model_problem:
            warnings.append(f"trained_model_not_used:{model_problem}")
        if model_output:
            warnings.append("trained_model_not_externally_validated" if model_output["status"] != "abstained"
                            else f"trained_model_abstained:{model_output['reason']}")
        if used_fallback:
            warnings.append("semantic_search_unavailable_used_lexical_fallback")

        reasoning_summary = template_summary
        narrative_source = "template_fallback"
        if candidates:
            narrative = await _explain_diagnosis_with_gemini(candidates, sorted(set(red_flags)))
            if narrative:
                reasoning_summary = narrative
                narrative_source = "gemini"
            else:
                warnings.append("gemini_narrative_unavailable_used_template_summary")

        return AgentResult(
            agent_name=self.name,
            task_id=task.task_id,
            status=AgentStatus.COMPLETED,
            findings=findings,
            confidence=round(top_confidence, 2),
            evidence=evidence,
            warnings=warnings,
            hypothesis_evidence=[
                HypothesisEvidence(
                    source_agent=self.name, hypothesis=c["preferred_name"], evidence_type=EvidenceType.DIAGNOSTIC,
                    direction=Direction.SUPPORTS,
                    # retrieval evidence only: the patient-history prior (+0.15) is NOT symptom evidence (Phase 3, D09)
                    strength=float(c.get("retrieval_confidence", c.get("confidence", 0.0))),
                    score_kind="retrieval_confidence_capped",
                    # lexical and semantic retrieval read the SAME symptom text: one observation, not two
                    independence_group="symptom_text_retrieval",
                    provenance=f"{c.get('retrieval_method', 'unknown')}; curated KB; heuristic, not a validated classifier"
                               + ("; history_prior_excluded_from_strength" if c.get("history_prior_applied") else ""),
                    validated=False,
                )
                for c in candidates[:3]
            ],
            agent_version="diagnostic-retrieval-1.0",
            recommended_next_agents=["risk_stratification_agent", "longitudinal_agent"],
            requires_human_review=True,  # diagnostic output ALWAYS requires clinician review
            reasoning_summary=reasoning_summary,
            raw_payload={
                "candidate_conditions": candidates,
                "missing_information": missing_info,
                "ask_about": _ask_about(candidates, symptom_terms),
                "trained_model": model_output,
                "red_flags": sorted(set(red_flags)),
                "narrative_source": narrative_source,
                "retrieval_method": candidates[0]["retrieval_method"] if candidates else "n/a",
            },
        )