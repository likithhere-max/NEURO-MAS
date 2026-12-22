"""
Risk Stratification Agent (spec 6.6).

Computes disease-relevant risk categories from an explicit, inspectable
weighted-factor heuristic. Every score is labeled `heuristic_score` --
NEVER `validated_clinical_risk_score` -- because none of these formulas have
undergone clinical validation. That distinction is enforced in the output
schema itself, not just in prose, so downstream consumers (UI, orchestrator)
can't accidentally present a heuristic as validated.

Gemini's role here is deliberately narrow: it only turns the already-computed
deterministic scores into a plain-language explanation. It never computes,
adjusts, or invents a risk number -- that stays 100% heuristic/auditable, per
the architecture decision that safety-relevant scoring must stay deterministic.
"""
from __future__ import annotations

import math

import asyncio
import logging

from pydantic import BaseModel

from app.agents.base import BaseNeuroAgent
from app.ai.gemini_service import GeminiServiceError, generate_structured
from app.core.config import get_settings
from app.schemas.agent import AgentFinding, AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import PatientState
from app.services import trajectory_models

logger = logging.getLogger("neuromas.agents.risk")


def _bucket(score: float) -> str:
    if score >= 0.75:
        return "critical"
    if score >= 0.5:
        return "high"
    if score >= 0.25:
        return "medium"
    return "low"


class _RiskNarrative(BaseModel):
    """Gemini's structured output -- ONLY a narrative explanation of numbers
    we already computed. This schema has no numeric fields on purpose, so
    Gemini has no field to sneak a fabricated score into."""
    explanation: str


async def _explain_risk_with_gemini(factors: dict[str, float], overall_bucket: str) -> str | None:
    """
    Best-effort: turns the already-computed, deterministic heuristic scores
    into a clinician-readable explanation. Returns None on any failure so the
    caller falls back to the plain template sentence -- this must never
    crash the agent or cause it to invent risk numbers.
    """
    factor_lines = "\n".join(
        f"- {name.replace('_', ' ')}: {score} ({_bucket(score)})" for name, score in factors.items()
    )
    prompt = (
        f"These neurological risk scores were computed by a deterministic heuristic, "
        f"not by you. Overall bucket: {overall_bucket}.\n{factor_lines}\n\n"
        "Write a 2-3 sentence plain-language explanation of what these scores mean "
        "for a clinician reviewing this patient. Do not invent new numbers, symptoms, "
        "or diagnoses -- only explain the scores given above."
    )
    if not get_settings().agent_ai_summaries_enabled:      # the final explanation covers all agents in one call
        return None
    try:
        result = await asyncio.to_thread(
            generate_structured,
            prompt,
            _RiskNarrative,
            system_instruction=(
                "You explain already-computed clinical risk heuristics in plain "
                "language. You never compute, alter, or invent risk scores yourself. "
                "This is a demo system, not medical advice."
            ),
        )
        return result.explanation
    except GeminiServiceError as exc:
        logger.warning("gemini_risk_narrative_failed error=%s", type(exc).__name__)
        return None


class RiskStratificationAgent(BaseNeuroAgent):
    name = "risk_stratification_agent"
    capabilities = ["fall_risk", "seizure_risk", "deterioration_risk", "medication_risk"]
    reliability_weight = 0.7

    async def execute(self, task: AgentTask, state: PatientState) -> AgentResult:
        payload = task.input_payload or {}
        upstream = payload.get("upstream_results", {})  # results from earlier agents in this workflow

        factors: dict[str, float] = {}

        # Math audit 2026-12-22: inputs outside their domain are MISSING, not valid values. NaN adherence used to read as
        # "not below 0.8" (no risk added, and counted as an available input); a negative value added seizure points.
        invalid_inputs: list[str] = []
        adherence = state.medication_state.adherence_pct_30d
        if adherence is not None and not (isinstance(adherence, (int, float)) and math.isfinite(adherence) and 0.0 <= adherence <= 1.0):
            invalid_inputs.append("adherence_pct_30d")
            adherence = None
        missed = state.adherence_state.missed_checkins_7d
        if missed is not None and not (isinstance(missed, (int, float)) and math.isfinite(missed) and missed >= 0):
            invalid_inputs.append("missed_checkins_7d")
            missed = None

        # Fall risk: gait slowing + tremor increase + longitudinal deterioration
        fall_score = 0.0
        signal = upstream.get("signal_analysis_agent", {})
        if any(f.get("label") == "gait_slowing" for f in signal.get("findings", [])):
            fall_score += 0.4
        if any(f.get("label") == "tremor_increase" for f in signal.get("findings", [])):
            fall_score += 0.25
        longitudinal = upstream.get("longitudinal_agent", {})
        if longitudinal.get("raw_payload", {}).get("deteriorating_metrics"):
            fall_score += 0.25
        if missed and missed >= 3:
            fall_score += 0.1
        fall_score = min(fall_score, 1.0)

        # Seizure risk: adherence + prior seizure history + intake urgency
        seizure_score = 0.0
        if adherence is not None and adherence < 0.8:
            seizure_score += 0.35
        if state.seizure_history:
            recent = [e for e in state.seizure_history if e.get("recent")]
            seizure_score += min(0.1 * len(recent), 0.4)
        intake = upstream.get("data_intake_agent", {})
        # Audit F13 (2026-12-22): this used to fire on ANY high/critical urgency, and urgency is "high" whenever one
        # symptom is called "severe" -- so a severe headache raised the seizure score. It now fires only when the
        # deterministic emergency rules matched the epilepsy family (e.g. a seizure lasting over 5 minutes).
        if "epilepsy" in (intake.get("raw_payload", {}).get("emergency_families") or []):
            seizure_score += 0.3
        seizure_score = min(seizure_score, 1.0)

        # General deterioration risk: blend of longitudinal + diagnostic confidence
        deterioration_score = 0.0
        if longitudinal.get("raw_payload", {}).get("deteriorating_metrics"):
            deterioration_score += 0.5
        # Audit F12 (2026-12-22): a further +0.25 used to be added whenever the top retrieval candidate scored above 0.5,
        # i.e. an embedding cosine similarity above 0.667. That is closeness of wording to a knowledge-base entry, not
        # evidence of deterioration, and almost any neurological description exceeds it, so every assessment showed
        # "medium" risk. Removed. A worsening the PATIENT reports is surfaced below as a finding for clinician review;
        # it is not converted into a number, because no validated weight for it exists.
        deterioration_score = min(deterioration_score, 1.0)
        reported_worsening = sorted({
            str(o.get("name")) for o in (intake.get("raw_payload", {}).get("observations") or [])
            if isinstance(o, dict) and o.get("modality") == "symptom" and str(o.get("status") or "present") == "present"
            and o.get("progression") == "worsening" and o.get("name")})

        factors = {
            "fall_risk": round(fall_score, 2),
            "seizure_risk": round(seizure_score, 2),
            "deterioration_risk": round(deterioration_score, 2),
        }

        findings = [
            AgentFinding(
                label=f"heuristic_score:{name}",
                detail=f"{_bucket(score)} ({score})",
                severity=_bucket(score) if _bucket(score) != "low" else "info",
                value=score,
            )
            for name, score in factors.items()
        ]

        if reported_worsening:
            findings.append(AgentFinding(
                label="patient_reports_worsening",
                detail="The patient describes these as getting worse: " + ", ".join(reported_worsening)
                       + ". Not scored (no validated weight); for clinician review.",
                severity="medium"))

        overall = max(factors.values()) if factors else 0.0
        # Honest data sufficiency: share of the risk inputs actually available. Retrieval candidates are no longer an
        # input (F12), so they no longer count as one.
        inputs_available = {
            "signal_analysis": bool(signal.get("findings")),
            "longitudinal": bool(longitudinal.get("findings")),
            "adherence": adherence is not None,
            "seizure_history": bool(state.seizure_history),
        }
        n_avail = sum(inputs_available.values())
        confidence = round(n_avail / len(inputs_available), 2)  # coverage, NOT a probability
        bucket = _bucket(overall)

        warnings = ["heuristic_score_not_a_validated_clinical_risk_score", "confidence_is_input_coverage_not_probability"]
        warnings += [f"invalid_input_ignored:{k}" for k in invalid_inputs]
        if n_avail <= 1:
            warnings.append("risk_scores_low_may_reflect_missing_inputs_not_low_risk")
        # Trained models, kept apart from the rules. They may raise the level (never lower it), and only when the
        # whole uncertainty range is above one half; they never reach "critical".
        settings = get_settings()
        paths = {"risk": settings.risk_model_path, "deterioration": settings.deterioration_model_path}
        estimates = {}
        for kind, folder in paths.items():
            try:
                estimates[kind] = await asyncio.to_thread(trajectory_models.estimate, state.metric_series, folder, kind)
            except Exception as exc:  # noqa: BLE001 -- a broken model must never take the rules down with it
                logger.error("ml_inference_failed kind=%s error_class=%s", kind, type(exc).__name__)
                estimates[kind] = {"status": "unavailable", "reason": "inference_failed"}
        raising = sorted(k for k, e in estimates.items()
                         if e["status"] == "predicted" and e["range_5_95"][0] >= 0.5)
        rule_bucket = bucket
        if raising and settings.risk_model_can_raise and bucket in ("low", "medium"):
            bucket = "high"
            warnings.append("overall_level_raised_by_unvalidated_research_model")
        for kind, e in estimates.items():
            if e["status"] == "predicted":
                low, high = e["range_5_95"]
                findings.append(AgentFinding(
                    label=f"ml_estimate:{kind}", severity="high" if kind in raising else "info",
                    value=round(e["probability"], 3),
                    detail=f"Research model (not clinically validated): {e['probability']:.0%}, "
                           f"range {low:.0%}-{high:.0%}. Not one of the rule scores."))
            else:
                warnings.append(f"ml_{kind}_inference_{e['status']}: {e['reason']}")

        # "low" from no inputs at all is not a finding. The bucket value is kept (API compatibility, never-lower rules);
        # this flag tells every screen and the chat to say "not enough to assess" instead.
        insufficient = n_avail == 0 and bucket == "low"
        if insufficient:
            warnings.append("insufficient_information_to_assess_risk")
        narrative = None if insufficient else await _explain_risk_with_gemini(factors, rule_bucket)
        template_summary = (f"Computed heuristic risk scores from available signal/longitudinal/diagnostic "
                            f"inputs. Overall bucket: {bucket}.")
        if insufficient:
            reasoning_summary = ("There was not enough information to assess risk. This does not mean the risk is low."
                                 + (" The patient reports worsening, which a clinician should review."
                                    if reported_worsening else ""))
        elif narrative:
            reasoning_summary = narrative
        else:
            warnings.append("gemini_narrative_unavailable_used_template_summary")
            reasoning_summary = template_summary

        return AgentResult(
            agent_name=self.name,
            task_id=task.task_id,
            status=AgentStatus.COMPLETED,
            findings=findings,
            confidence=confidence,
            warnings=warnings,
            recommended_next_agents=["personalization_agent"],
            requires_human_review=overall >= 0.5 or bool(raising) or bool(reported_worsening),
            reasoning_summary=reasoning_summary,
            raw_payload={
                "heuristic_scores": factors,
                "invalid_inputs": invalid_inputs,
                "overall_bucket": bucket,
                "insufficient_information": insufficient,
                "rule_based_bucket": rule_bucket,
                "level_raised_by_model": raising if bucket != rule_bucket else [],
                "ml_estimates": estimates,
                "inputs_available": inputs_available,
                "reported_worsening": reported_worsening,
                "score_type": "heuristic_score",  # explicitly not "validated_clinical_risk_score"
                "narrative_source": "gemini" if narrative else "template_fallback", "template_summary": template_summary,
            },
        )