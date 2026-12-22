"""
Medication / Drug Safety Agent (spec 6.7).
Runs deterministic interaction, contraindication and allergy checks against
the patient's active medication list. CRITICAL constraint enforced here in
code, not just docs: this agent NEVER proposes a dose change -- its only
output type is a "medication safety finding" that always carries
requires_human_review=True.

Gemini narrates ONLY the already-computed findings (interaction pairs,
allergy conflicts, adherence percentage) -- it never adds a finding, never
changes a severity, and is explicitly forbidden from suggesting or implying
any medication action. requires_human_review stays hardcoded True regardless
of narrative success/failure, unconditionally, exactly as before.
"""
from __future__ import annotations

import asyncio

from pydantic import BaseModel

from app.agents.base import BaseNeuroAgent
from app.ai.gemini_service import GeminiServiceError, generate_structured
from app.schemas.agent import AgentFinding, AgentResult, AgentStatus, AgentTask
from app.schemas.patient_state import PatientState
import math

import re

from app.services.clinical_rules import check_allergy_conflicts, check_interactions, unassessed_medications
from app.core.config import get_settings
from app.services.ddi import get_default_checker
from app.services.dose_check import check_doses, load_reference
from app.services.medication_checks import (
    check_class_allergies,
    check_condition_conflicts,
    check_duplicates,
    spelling_suggestions,
)
from app.services.medication_files import dose_reference_info


class _MedicationSafetyNarrative(BaseModel):
    explanation: str


async def _explain_medication_safety_with_gemini(
    active_med_count: int,
    interactions: list[dict],
    allergy_hits: list[dict],
    adherence: float | None,
    other_findings: list[str],
) -> str | None:
    """
    Gives Gemini ONLY the already-computed findings -- nothing else -- so it
    has nothing to fabricate. Returns None on any failure so the caller
    falls back to the template.
    """
    lines = [f"- {active_med_count} active medication(s) checked."]
    if interactions:
        for i in interactions:
            lines.append(f"- Interaction found: {i['drug_a']} + {i['drug_b']} ({i['severity']} severity): {i['description']}")
    else:
        lines.append("- No known drug-drug interactions found in the curated table.")
    if allergy_hits:
        for a in allergy_hits:
            lines.append(f"- Allergy conflict found: patient is on {a['drug']}, which is a documented allergy ({a['severity']} severity).")
    else:
        lines.append("- No allergy conflicts found.")
    lines.extend(f"- {text}" for text in other_findings)
    if adherence is not None:
        lines.append(f"- 30-day medication adherence estimated at {round(adherence * 100, 1)}%.")

    prompt = (
        "Here is an already-computed, deterministic medication safety check result:\n\n"
        + "\n".join(lines) + "\n\n"
        "Write a short (2-4 sentence) plain-language summary of these findings "
        "for a clinician reviewing this patient's medications."
    )
    system_instruction = (
        "You summarize already-computed medication safety check results for a "
        "clinical documentation assistant. Only describe what is explicitly "
        "listed above -- never invent an interaction, an allergy, a drug, or "
        "a value not given to you. You must NEVER propose, suggest, or imply "
        "any medication dose change, addition, discontinuation, or other "
        "action, under any circumstance -- that decision belongs to a "
        "clinician, never to you. Output only the summary text."
    )
    if not get_settings().agent_ai_summaries_enabled:      # the final explanation covers all agents in one call
        return None
    try:
        result = await asyncio.to_thread(
            generate_structured,
            prompt,
            _MedicationSafetyNarrative,
            system_instruction=system_instruction,
        )
        return result.explanation
    except GeminiServiceError:
        return None


def reconcile_mentions(mentioned: list[str], on_record: list[str]) -> dict:
    """Name-level comparison only (case-insensitive word overlap, e.g. "levetiracetam 500mg" ~ "Levetiracetam")."""
    def words(x: str) -> set[str]:
        return {w for w in re.findall(r"[a-z]{4,}", x.lower()) if w not in {"tablet", "tablets", "capsule", "daily"}}
    rec = [(r, words(r)) for r in on_record]
    matched, missing = [], []
    for m in mentioned:
        w = words(m)
        hit = next((r for r, rw in rec if w & rw), None)
        (matched if hit else missing).append(m if not hit else {"mentioned": m, "on_record": hit})
    return {"mentioned": mentioned, "matched_on_record": matched, "not_on_record": missing,
            "status": "patient_reported_unverified"}


class MedicationSafetyAgent(BaseNeuroAgent):
    name = "medication_safety_agent"
    capabilities = ["interaction_check", "allergy_check", "duplicate_check", "condition_check", "adherence_check"]
    reliability_weight = 0.85  # deterministic rule-table lookups -> high trust for what it covers

    async def execute(self, task: AgentTask, state: PatientState) -> AgentResult:
        active_meds = [m.get("name") for m in state.medication_state.active_medications if m.get("name")]
        allergies = state.medication_state.allergies or []

        findings = []
        # audit F2: medicines the patient MENTIONED in free text. Unverified -- never added to the medication list and
        # never treated as taken; only compared with the record so a clinician can reconcile the difference.
        intake = ((task.input_payload or {}).get("upstream_results") or {}).get("data_intake_agent") or {}
        context = ((intake.get("raw_payload") or {}).get("narrative_context") or {}) if isinstance(intake, dict) else {}
        mentioned = [str(m).strip() for m in (context.get("medications_mentioned") or []) if str(m).strip()][:20]
        reconciliation = reconcile_mentions(mentioned, active_meds)
        for m in reconciliation["not_on_record"]:
            findings.append(AgentFinding(
                label=f"medication_mentioned_not_on_record:{m}",
                detail=f'The patient mentioned "{m}", which is not on the recorded medication list. Patient-reported and '
                       "unverified; to be reconciled by a clinician.",
                severity="medium"))
        recorded_pairs = {(i["drug_a"], i["drug_b"]) for i in check_interactions(active_meds)}
        unrecorded_pairs = [i for i in check_interactions(active_meds + reconciliation["not_on_record"])
                            if (i["drug_a"], i["drug_b"]) not in recorded_pairs]
        for i in unrecorded_pairs:
            findings.append(AgentFinding(
                label=f"possible_interaction_with_mentioned_medication:{i['drug_a']}+{i['drug_b']}",
                detail=f"{i['description']} One of these medicines is only patient-mentioned, not on record (unverified).",
                severity=i["severity"]))
        interactions = check_interactions(active_meds)
        for i in interactions:
            findings.append(AgentFinding(
                label=f"interaction:{i['drug_a']}+{i['drug_b']}",
                detail=i["description"],
                severity=i["severity"],
            ))

        allergy_hits = check_allergy_conflicts(active_meds, allergies)
        allergy_hits += check_class_allergies(active_meds, allergies, {a["drug"] for a in allergy_hits})
        for a in allergy_hits:
            findings.append(AgentFinding(
                label=f"allergy_conflict:{a['drug']}",
                detail=a["description"],
                severity=a["severity"],
            ))

        duplicates = check_duplicates(active_meds)
        for d in duplicates:
            findings.append(AgentFinding(label=f"duplicate_therapy:{d['drug_a']}+{d['drug_b']}",
                                         detail=d["description"], severity=d["severity"]))
        condition_hits = check_condition_conflicts(active_meds, state.disease_state.conditions)
        for c in condition_hits:
            findings.append(AgentFinding(label=f"condition_conflict:{c['drug']}",
                                         detail=f"{c['description']} Source: {c['reference']}", severity=c["severity"]))

        dose_path = getattr(get_settings(), "dose_reference_path", "")
        dose_info = dose_reference_info(dose_path)
        doses = check_doses(state.medication_state.active_medications, load_reference(dose_path),
                            state.demographics.age, dose_info["status"])
        for d in doses:
            if d["status"] == "above_reference":
                findings.append(AgentFinding(
                    label=f"dose_above_reference:{d['drug']}",
                    detail=f"{d['daily_mg']} mg a day is above the reference limit of {d['max_daily_mg']} mg "
                           f"(source: {d['source']}).", severity="high"))
        spelled = spelling_suggestions(active_meds)
        for name, guess in spelled.items():
            findings.append(AgentFinding(
                label=f"check_spelling:{name}", severity="info",
                detail=f"'{name}' is not recognised. If it means '{guess}', correct the record; the checks did not assume it."))

        adherence = state.medication_state.adherence_pct_30d
        warnings_extra: list[str] = []
        if adherence is not None and (not isinstance(adherence, (int, float)) or not math.isfinite(adherence) or not (0.0 <= adherence <= 1.0)):
            # Audit fix: 60 (percent) used to be silently treated as 6000% and never flagged.
            warnings_extra.append(f"adherence_value_invalid_expected_fraction_0_to_1:{adherence!r}")
            adherence = None
        if adherence is not None and adherence < 0.8:
            findings.append(AgentFinding(
                label="adherence_below_threshold",
                detail=f"30-day adherence estimated at {round(adherence*100,1)}%, below the 80% monitoring threshold.",
                severity="medium",
                value=adherence,
            ))

        # Honest coverage: how many active medications are even mentioned in the curated rule table?
        unassessed = unassessed_medications(active_meds)
        assessed_n = len(active_meds) - len(unassessed)
        # Not a probability: fraction of active medications the curated table can say anything about.
        confidence = round(assessed_n / len(active_meds), 2) if active_meds else 0.0
        if unassessed:
            warnings_extra.append("medications_not_covered_by_interaction_table:" + ",".join(unassessed))
            findings.append(AgentFinding(
                label="interaction_check_incomplete",
                detail=f"{len(unassessed)} of {len(active_meds)} active medication(s) are not covered by the curated "
                       f"interaction table ({', '.join(unassessed)}); absence of a finding does NOT mean they are safe together.",
                severity="info",
            ))

        # Source-aware pairwise check with distinct statuses (app/services/ddi.py). It ADDS the per-pair status and
        # the incomplete-data warning; the legacy lists above stay for compatibility.
        ddi = await asyncio.to_thread(get_default_checker().check, active_meds)   # a source may use the network
        incomplete_pairs = [p for p in ddi.pairs if p.status.value not in ("known_interaction", "no_interaction_found_in_source")]
        if incomplete_pairs and not unassessed:
            findings.append(AgentFinding(
                label="interaction_check_incomplete",
                detail=f"{len(incomplete_pairs)} of {len(ddi.pairs)} medication pair(s) could not be fully assessed by the "
                       f"available interaction source(s) {ddi.status_counts()}; no finding does NOT mean the combination is safe.",
                severity="info",
            ))
        for p in ddi.known:     # interactions found by sources other than the curated table above
            for a in p.assessments:
                if a.status.value == "known_interaction" and a.source_id != "curated_illustrative_table":
                    findings.append(AgentFinding(label=f"interaction:{p.drug_a}+{p.drug_b}",
                                                 detail=f"{a.description} Source: {a.reference or a.source_id}",
                                                 severity="medium"))
        warnings_extra.extend(w for w in ddi.warnings if w.startswith("ddi_"))

        # What each check can and cannot say. "nothing_found" is not "safe".
        counts = ddi.status_counts()
        evidence_status = {
            "interactions": "found" if (interactions or ddi.known) else
                            "unknown" if incomplete_pairs or unassessed else
                            "nothing_found_in_checked_sources" if ddi.pairs else "not_applicable",
            "allergies": "found" if allergy_hits else "nothing_found" if allergies else "unknown_no_allergy_list",
            "conditions": "found" if condition_hits else
                          "no_rule_matched" if state.disease_state.conditions else "unknown_no_conditions_recorded",
            "duplicates": "found" if duplicates else "nothing_found",
            "dose": "above_reference" if any(d["status"] == "above_reference" for d in doses) else
                    "unknown" if not doses or any(d["status"] == "unknown" for d in doses) else "within_reference",
            "interaction_pair_counts": counts,
        }

        template_summary = (
            f"Checked {len(active_meds)} active medication(s) against a curated interaction/"
            f"allergy table. Found {len(interactions)} interaction(s), {len(allergy_hits)} "
            f"allergy conflict(s), {len(duplicates)} possible duplicate(s) and "
            f"{len(condition_hits)} condition conflict(s). No dose changes are proposed by this agent under any circumstance."
        )

        if dose_info["status"] not in ("current", "not_configured"):
            warnings_extra.append(f"dose_reference_{dose_info['status']}")
        warnings = ["curated_interaction_table_is_illustrative_not_exhaustive", "confidence_is_rule_table_coverage_not_probability"] + warnings_extra
        narrative = await _explain_medication_safety_with_gemini(
            len(active_meds), interactions, allergy_hits, adherence,
            [x["description"] for x in duplicates + condition_hits],
        )
        if narrative:
            reasoning_summary = narrative
            narrative_source = "gemini"
        else:
            reasoning_summary = template_summary
            narrative_source = "template_fallback"
            warnings.append("gemini_narrative_unavailable_used_template_summary")

        no_data = not active_meds and not findings and not mentioned
        if no_data:
            warnings.append("no_active_medication_list_on_record: unknown, not 'none'")
        return AgentResult(
            agent_name=self.name,
            task_id=task.task_id,
            status=AgentStatus.INSUFFICIENT_DATA if no_data else AgentStatus.COMPLETED,
            findings=findings,
            confidence=confidence,
            warnings=warnings,
            recommended_next_agents=["risk_stratification_agent"],
            requires_human_review=True,  # ALL medication safety findings require clinician review, always
            reasoning_summary=reasoning_summary,
            raw_payload={
                "interactions": interactions,
                "unassessed_medications": unassessed,
                "ddi_report": ddi.as_dict(),
                "rule_table_size": 5,
                "allergy_conflicts": allergy_hits,
                "duplicate_therapy": duplicates,
                "condition_conflicts": condition_hits,
                "dose_checks": doses,
                "dose_reference": dose_info,
                "spelling_suggestions": spelled,
                "evidence_status": evidence_status,
                "adherence_pct_30d": adherence,
                "action_restriction": "MEDICATION_CHANGES_REQUIRE_CLINICIAN_AUTHORIZATION",
                "narrative_source": narrative_source, "template_summary": template_summary,
                "medications_mentioned_by_patient": reconciliation,
                "possible_interactions_with_mentioned_medications": unrecorded_pairs,
            },
        )