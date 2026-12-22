"""
Longitudinal / Biomarker Agent (spec 6.5).

Answers "how is this patient changing over time?" using two independent
deterministic signals:

  1. Baseline-vs-current percentage-change heuristic (unchanged from before --
     explicitly not a validated statistical change-point model), computed
     from `longitudinal_metrics` (one manually-set baseline + current value
     per metric).
  2. Personalized within-patient anomaly detection (Roadmap item 6, Track 1):
     real z-score statistics over THIS patient's own historical
     `metric_readings`, computed in repository.build_patient_state() via
     app/ml/personalized_anomaly.py and attached to each LongitudinalTrend.
     Never a population model -- only ever compares a patient's own history
     against their own history.

Gemini narrates ONLY the already-computed signals -- it never reclassifies a
metric, changes a delta, or invents a z-score. Skipped entirely when there's
nothing to explain (no trend history at all).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from pydantic import BaseModel

from app.agents.base import BaseNeuroAgent
from app.services import symptom_history, synthetic_research
from app.core.config import get_settings
from app.ai.gemini_service import GeminiServiceError, generate_structured
from app.core.metric_semantics import classify_change
from app.schemas.agent import AgentFinding, AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import PatientState

DETERIORATION_THRESHOLD = 0.20  # 20% adverse change vs baseline triggers a flag


def _anomaly_direction_adverse(t) -> bool | None:
    """True/False if the anomaly's direction is known adverse/favourable; None if polarity/direction unknown.

    Uses the structured report's signals when present (any adverse signal wins); falls back to the sign of the
    legacy point z-score otherwise."""
    from app.core.metric_semantics import metric_polarity
    rep = getattr(t, "anomaly_report", None)
    if rep and rep.get("signals"):
        adv = [s.get("adverse") for s in rep["signals"]]
        if any(a is True for a in adv):
            return True
        if adv and all(a is False for a in adv):
            return False
        return None
    pol = metric_polarity(t.metric)
    if pol == "unknown" or t.anomaly_z_score is None:
        return None
    return (t.anomaly_z_score > 0) == (pol == "higher_worse")


def _signal_text(rep: dict) -> str:
    parts = []
    for s in rep.get("signals", []):
        adv = s.get("adverse")
        tag = "adverse" if adv is True else "favourable" if adv is False else "direction-unclassified"
        parts.append(f"{s['method']} ({s['kind']}, {s.get('direction')}, {tag})")
    return "; ".join(parts)


class _TrendNarrative(BaseModel):
    explanation: str


async def _explain_trends_with_gemini(trend_summaries: list[dict]) -> str | None:
    """
    Gives Gemini ONLY the already-computed classification and/or personal-
    anomaly result per metric -- nothing else -- so it has nothing to
    reclassify or fabricate. Returns None on any failure so the caller falls
    back to the template.
    """
    lines = []
    for t in trend_summaries:
        if t["classification"] is not None:
            lines.append(
                f"- {t['metric']}: {t['baseline_value']} -> {t['current_value']} "
                f"({t['delta_pct']}% change over {t['window']}), classified as {t['classification']}"
            )
        if t["is_personal_anomaly"]:
            lines.append(
                f"- {t['metric']}: statistical signal(s) on this patient's own readings: "
                f"{t.get('signal_text') or 'point outlier'} "
                f"(based on {t['readings_available']} reading(s) from this same patient; "
                f"a signal is a prompt for clinician review, not a diagnosis)"
            )
    prompt = (
        "Here is an already-computed longitudinal trend/anomaly comparison for a patient:\n\n"
        + "\n".join(lines) + "\n\n"
        "Write a short (2-4 sentence) plain-language summary of these trends for "
        "a clinician reviewing this patient's progress over time."
    )
    system_instruction = (
        "You summarize already-computed longitudinal trend data for a clinical "
        "documentation assistant. Only describe what is explicitly listed above "
        "-- never invent a metric, a value, a classification, or a z-score not "
        "given to you. Do not make or imply a diagnosis. Output only the summary text."
    )
    if not get_settings().agent_ai_summaries_enabled:      # the final explanation covers all agents in one call
        return None
    try:
        result = await asyncio.to_thread(
            generate_structured,
            prompt,
            _TrendNarrative,
            system_instruction=system_instruction,
        )
        return result.explanation
    except GeminiServiceError:
        return None


class LongitudinalAgent(BaseNeuroAgent):
    name = "longitudinal_agent"
    capabilities = ["trend_detection", "baseline_comparison", "personal_anomaly_detection"]
    reliability_weight = 0.75

    def research_view(self, state: PatientState) -> dict | None:
        """SYNTHETIC research output about the recorded series, for a clinician. Separate from execute(): the
        baseline and trend rules below do not see it. None when the channel is off."""
        return synthetic_research.signal("series", series=state.metric_series)

    @staticmethod
    def _history_findings(history: dict | None, series: dict | None = None) -> list[AgentFinding]:
        if not history or not history["comparable"]:
            return []
        out = [AgentFinding(label="compared_with_last_report", detail=symptom_history.summary(history), severity="info")]
        if series:
            out.append(AgentFinding(label="all_visits_compared", detail=symptom_history.series_summary(series), severity="info", value=series["visits"]))
        if history["earlier_emergency_at"]:
            out.append(AgentFinding(label="earlier_report_was_an_emergency", severity="medium",
                                    detail=f"An earlier report ({str(history['earlier_emergency_at'])[:16].replace('T', ' ')} UTC) was flagged as "
                                           "a possible emergency. This report does not cancel it."))
        return out

    async def execute(self, task: AgentTask, state: PatientState) -> AgentResult:
        trends = state.longitudinal_trends or []
        # The saved symptom descriptions are compared first: no hand-entered number is needed for that.
        payload = task.input_payload or {}
        history = symptom_history.compare([o for o in payload.get("observations") or [] if isinstance(o, dict)],
                                          payload.get("previous_assessments") or [])
        series = symptom_history.series(
            {"assessed_at": payload.get("visit_date") or datetime.now(timezone.utc).isoformat(),
             "symptoms": [o for o in payload.get("observations") or [] if isinstance(o, dict)],
             "said": symptom_history.said(" ".join(str(o.get("free_text") or "") for o in payload.get("observations") or []
                                                   if isinstance(o, dict) and "(verbatim)" in str(o.get("name"))), payload.get("quick_check"))},
            payload.get("previous_assessments") or [])
        history_findings = self._history_findings(history, series)
        if not trends and history:
            text = symptom_history.summary(history) + (" " + symptom_history.series_summary(series) if series else "")
            return AgentResult(
                agent_name=self.name, task_id=task.task_id,
                status=AgentStatus.COMPLETED if history["comparable"] else AgentStatus.INSUFFICIENT_DATA,
                findings=history_findings, confidence=0.0,
                warnings=["no_measured_readings_so_no_trend_was_calculated"], reasoning_summary=text
                + " No measured readings exist, so no trend was calculated.",
                requires_human_review=bool(history["earlier_emergency_at"]),
                recommended_next_agents=["risk_stratification_agent", "personalization_agent"],
                raw_payload={"trend_summary": [], "symptom_history": history, "visit_history": series, "narrative_source": "template_fallback",
                             "template_summary": text})
        if not trends:
            return AgentResult(
                agent_name=self.name,
                task_id=task.task_id,
                status=AgentStatus.INSUFFICIENT_DATA,
                confidence=0.0,
                warnings=["no_baseline_history_available"],
                reasoning_summary="No longitudinal history exists yet for this patient; "
                                   "this workflow run establishes the first data point.",
                raw_payload={"trend_summary": []},
            )

        findings = list(history_findings)
        deteriorating, improving, stable, unclassified = [], [], [], []
        personal_anomalies = []
        insufficient: list[str] = []
        dq_warnings: set[str] = set()
        trend_summaries = []
        for t in trends:
            classification = None
            delta_pct = None

            if t.baseline_value is not None and t.current_value is not None:
                ch = classify_change(t.metric, t.baseline_value, t.current_value)
                classification = ch["classification"]
                delta_pct = ch["delta_pct"]
                if classification == "deteriorating":
                    deteriorating.append(t.metric); sev = "high"
                elif classification == "improving":
                    improving.append(t.metric); sev = "info"
                elif classification == "stable":
                    stable.append(t.metric); sev = "info"
                elif classification in ("changed_direction_unknown", "baseline_zero_undefined"):
                    unclassified.append(t.metric); sev = "medium"
                else:  # invalid / unknown
                    unclassified.append(t.metric); sev = "low"
                pct_txt = f"{round(delta_pct*100,1)}%" if delta_pct is not None else f"abs change {ch['delta_abs']}"
                findings.append(AgentFinding(
                    label=f"trend:{t.metric}",
                    detail=f"{t.baseline_value} -> {t.current_value} ({pct_txt}) over {t.window}; "
                           f"{classification}" + (f" [{ch['note']}]" if ch["note"] else ""),
                    severity=sev,
                    value=round(delta_pct, 3) if delta_pct is not None else None,
                ))

            rep = t.anomaly_report or {}
            if rep.get("data_quality_warnings"):
                for w in rep["data_quality_warnings"]:
                    dq_warnings.add(f"{t.metric}:{w.split(':')[0]}")
            if t.is_personal_anomaly:
                personal_anomalies.append(t.metric)
                if rep.get("signals"):
                    detail = (
                        f"{t.metric}: {_signal_text(rep)} on this patient's own series "
                        f"({t.readings_available} reading(s); method {rep.get('method_version')}). "
                        "A statistical signal, not a diagnosis; thresholds are provisional."
                    )
                else:  # legacy structure without a report
                    detail = (
                        f"Latest reading for {t.metric} is a statistical outlier vs this "
                        f"patient's own history (z-score {t.anomaly_z_score}, based on "
                        f"{t.readings_available} prior reading(s))"
                    )
                findings.append(AgentFinding(
                    label=f"personal_anomaly:{t.metric}",
                    detail=detail,
                    severity="high" if _anomaly_direction_adverse(t) is not False else "medium",
                    value=t.anomaly_z_score,
                ))
            elif rep.get("detection_status") == "insufficient_data":
                insufficient.append(t.metric)

            if classification is not None or t.is_personal_anomaly:
                trend_summaries.append({
                    "metric": t.metric,
                    "baseline_value": t.baseline_value,
                    "current_value": t.current_value,
                    "delta_pct": round(delta_pct * 100, 1) if delta_pct is not None else None,
                    "window": t.window,
                    "classification": classification,
                    "is_personal_anomaly": t.is_personal_anomaly,
                    "anomaly_z_score": t.anomaly_z_score,
                    "readings_available": t.readings_available,
                    "signal_text": _signal_text(t.anomaly_report) if t.anomaly_report else None,
                })

        # Not a probability: share of tracked metrics that could be evaluated (coverage).
        evaluable = sum(1 for t in trends if (t.baseline_value is not None and t.current_value is not None) or t.is_personal_anomaly or t.anomaly_method == 'z_score')
        confidence = round(evaluable / len(trends), 2) if len(findings) > len(history_findings) else 0.0
        names = lambda xs: ", ".join(xs) or "none"       # the screens replace metric keys with display names
        template_summary = (
            f"Compared {len(trends)} tracked metric(s) to patient baseline. "
            f"Deteriorating: {names(deteriorating)}. Improving: {names(improving)}. "
            f"Stable: {names(stable)}."
            + (f" Changed but not classifiable (unregistered metric polarity or zero baseline; clinician review needed): {names(unclassified)}." if unclassified else "")
            + (f" Personal statistical anomalies detected in: {names(personal_anomalies)}." if personal_anomalies else "")
        )

        if history:
            template_summary += " " + symptom_history.summary(history) + (" " + symptom_history.series_summary(series) if series else "")

        warnings = ["confidence_is_metric_coverage_not_probability"]
        if insufficient:
            warnings.append(f"insufficient_history_for_personal_analysis:{sorted(insufficient)}")
        warnings.extend(sorted(f"longitudinal_data_quality:{w}" for w in dq_warnings))
        if findings:
            narrative = await _explain_trends_with_gemini(trend_summaries)
            if narrative:
                reasoning_summary = narrative
                narrative_source = "gemini"
            else:
                reasoning_summary = template_summary
                narrative_source = "template_fallback"
                warnings.append("gemini_narrative_unavailable_used_template_summary")
        else:
            reasoning_summary = template_summary
            narrative_source = "not_applicable_no_valid_trends"

        return AgentResult(
            agent_name=self.name,
            task_id=task.task_id,
            status=AgentStatus.COMPLETED,
            findings=findings,
            confidence=confidence,
            warnings=warnings,
            recommended_next_agents=["risk_stratification_agent", "personalization_agent"],
            requires_human_review=bool(deteriorating) or bool(personal_anomalies),
            reasoning_summary=reasoning_summary,
            raw_payload={
                "deteriorating_metrics": deteriorating,
                "improving_metrics": improving,
                "stable_metrics": stable,
                "unclassified_metrics": unclassified,
                "personal_anomalies": personal_anomalies,
                "insufficient_history_metrics": insufficient,
                "anomaly_reports": {t.metric: t.anomaly_report for t in trends if t.anomaly_report},
                "narrative_source": narrative_source, "template_summary": template_summary,
                "symptom_history": history, "visit_history": series,
            },
        )