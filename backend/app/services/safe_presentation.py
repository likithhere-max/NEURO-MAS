"""Fixed-template output when AI verification did not complete (owner decision 2, 22 Dec 2026).

Rule: text written by a language model about an assessment is shown only if the AI review of THAT assessment completed
and neither layer blocked the result. In every other case (no consent, consent withdrawn, switched off, not configured,
timeout, invalid answer, privacy failure, anything NOT_COMPLETED) the model's text is replaced by the agent's own
deterministic summary before the result is stored or returned, and a fixed patient-facing text is built here.

The template states only what the structured result holds, with the words it rests on. It adds no diagnosis, no risk
level and no reassurance. It is built AFTER the emergency escalation has been recorded and cannot change it."""
from __future__ import annotations

import logging

logger = logging.getLogger("neuromas.safe_presentation")
TEMPLATE_VERSION = "fixed-template-2026-12-22.1"
WITHHELD = "The AI-written summary of this step is not shown because it was not independently checked."

REASONS = {
    "skipped_ai_off": "AI processing is switched off on this server",
    "skipped_opted_out": "AI processing is turned off for this patient",
    "skipped_no_consent": "there is no consent for AI processing on this record",
    "skipped_consent_revoked": "consent for AI processing was withdrawn while the assessment was running",
    "skipped_disabled": "AI verification is switched off",
    "unavailable_not_configured": "the AI service is not available",
    "failed_timeout": "the AI service did not answer in time",
    "failed_malformed": "the AI service gave an answer that could not be used",
    "failed_model_error": "the AI service failed",
    "failed_privacy": "a privacy check failed, so nothing was sent",
    "blocked_by_policy": "the privacy rules did not allow it",
}
EMERGENCY = ("What was described can be a sign of an emergency. Call your local emergency number or get to emergency care "
             "now. Do not wait for this result or for a reply.")


def ai_review_completed(verification: dict | None) -> bool:
    return ((verification or {}).get("ai") or {}).get("status") == "completed"


def model_text_allowed(verification: dict | None) -> bool:
    return ai_review_completed(verification) and (verification or {}).get("outcome") in ("PASS", "PASS_WITH_WARNINGS")


def withhold(result: dict, verification: dict | None) -> dict:
    """A stored or serialised agent result, safe to return: model text only where it is allowed. Returns a copy when changed.
    Also covers results stored before this rule existed."""
    raw = (result or {}).get("raw_payload") or {}
    if raw.get("narrative_source") != "gemini" or model_text_allowed(verification):
        return result
    return {**result, "reasoning_summary": raw.get("template_summary") or WITHHELD,
            "raw_payload": {**raw, "narrative_source": "template_ai_review_not_completed"}}


def _withhold_in_state(state) -> list[str]:
    changed = []
    for name, r in state.agent_results.items():
        if (r.raw_payload or {}).get("narrative_source") == "gemini":
            r.reasoning_summary = r.raw_payload.get("template_summary") or WITHHELD
            r.raw_payload["narrative_source"] = "template_ai_review_not_completed"
            r.warnings.append("model_text_withheld_ai_review_not_completed")
            changed.append(name)
    for m in state.messages:                                   # the same text travels in the agents' messages
        if m.sender_agent in changed and "reasoning_summary" in (m.payload or {}):
            m.payload["reasoning_summary"] = state.agent_results[m.sender_agent].reasoning_summary
    return changed


def _readable(key: str) -> str:
    return str(key).replace("_", " ")


SYNTHESIS_REASONS = {
    "rejected_unsafe": "the explanation written by AI did not pass the safety checks, so it is not shown",
    "rejected_incomplete": "too little of the explanation written by AI was supported by the record, so it is not shown",
    "failed_timeout": "the AI service did not answer in time for the final explanation",
    "failed_malformed": "the AI service gave an explanation that could not be used",
    "failed_model_error": "the AI service failed while writing the final explanation",
    "blocked": "the privacy rules did not allow the final AI request",
    "skipped_emergency": "in a possible emergency only fixed text is shown",
}


def build(state, verification: dict, synthesis: dict | None = None) -> dict:
    status = (verification.get("ai") or {}).get("status")
    if model_text_allowed(verification):          # the review completed; only the final explanation is missing
        status = "synthesis_" + (synthesis or {}).get("status", "failed_model_error")
        review = "AI verification was completed, but " + SYNTHESIS_REASONS.get((synthesis or {}).get("status"), "the final explanation is missing") + "."
    elif ai_review_completed(verification):
        why = "the checks found a problem that a clinician has to look at first"
        review = "AI verification ran, but the result was held back: " + why + "."
    else:
        why = REASONS.get(status, "it did not finish")
        review = f"AI verification was not completed: {why}."
    det = verification.get("deterministic_outcome", "NOT_COMPLETED")
    rules_done = det != "NOT_COMPLETED"
    rules = {"PASS": "The fixed rule checks ran and found no problem of the kinds they look for.",
             "PASS_WITH_WARNINGS": "The fixed rule checks ran and found points for a clinician to look at.",
             "BLOCKED": "The fixed rule checks found a serious problem. Parts of the result are hidden.",
             }.get(det, "The fixed rule checks did not finish either.")
    raw = lambda n: (state.agent_results[n].raw_payload or {}) if n in state.agent_results else {}

    symptoms = []
    for o in raw("data_intake_agent").get("observations") or []:
        if (o.get("modality") == "symptom" and str(o.get("status") or "present") in ("present", "uncertain") and o.get("evidence")
                and o.get("evidence_in_text") is True):
            symptoms.append({"name": o["name"], "your_words": o["evidence"], "uncertain": o.get("status") == "uncertain"})

    conditions, removed = [], {c.get("disease_id") for c in verification.get("removed_candidates") or []}
    if rules_done:
        for c in raw("neuro_diagnostic_agent").get("candidate_conditions") or []:
            shared = [_readable(x) for x in dict.fromkeys((c.get("matched_concepts") or []) + (c.get("supporting_terms") or c.get("matched_terms") or []))]
            if c.get("disease_id") in removed or not shared:
                continue
            conditions.append({"disease_id": c["disease_id"], "recovered_by_ai": bool(c.get("recovered_by_ai")), "name": c["preferred_name"], "shared_with_your_description": shared[:6],
                               "sources": (c.get("source_urls") or [])[:1]})
    r = raw("risk_stratification_agent")
    if state.is_emergency:        # "medium" beside an emergency message would play it down
        risk = "This was flagged as a possible emergency. That comes before any risk score. Act on the emergency message first."
    elif not rules_done or not (r.get("category") or r.get("overall_bucket")) or r.get("insufficient_information"):
        risk = "Risk could not be assessed: there was not enough information. This does not mean the risk is low."
    else:
        level = str(r.get("category") or r["overall_bucket"]).lower()
        why = " ".join(x["text"] for x in ((r.get("classification") or {}).get("reasons") or [])[:3])
        risk = (f"The rule-based risk level is \"{level}\". {why} It comes from simple rules, not a validated medical measure, "
                "and a clinician has to judge it.").replace("  ", " ")
    gap = (raw("data_intake_agent").get("narrative_context") or {}).get("gap_recognition") or {}
    not_understood = [str(x) for x in gap.get("unresolved_statements") or []][:5]
    steps = ([EMERGENCY] if state.is_emergency else []) + [
        "A clinician needs to review this result before anything is decided.",
        "If something is sudden, severe or getting worse, get medical help now. Do not wait for this review.",
        "Do not start, stop or change a medicine because of this page."]
    return {
        "kind": "fixed_template", "template_version": TEMPLATE_VERSION, "reason": status or "unknown",
        "is_emergency": bool(state.is_emergency), "emergency_message": EMERGENCY if state.is_emergency else None,
        "headline": "Unreviewed result: fixed text filled in from the record",
        "ai_verification": review, "rule_checks": rules,
        "meaning": "This text was not written by an AI and has not been checked by a clinician. Showing it does not mean the "
                   "result is right, complete or safe.",
        "reported_symptoms": symptoms[:12],
        "symptoms_note": None if symptoms else "No symptom could be confirmed in your exact words. That does not mean nothing is wrong.",
        "conditions_to_consider": conditions[:3],
        "conditions_note": ("These share words or symptoms with your description. They are not a diagnosis, and the order is not a "
                            "probability." if conditions else
                            "No condition is listed. The knowledge base covers few conditions, so this does not mean nothing is wrong."),
        "risk": risk, "not_understood": not_understood, "next_steps": steps,
    }


def _minimal(state, status) -> dict:
    """If building the template itself fails: the fixed sentences that need no data."""
    return {"kind": "fixed_template", "template_version": TEMPLATE_VERSION, "reason": status or "unknown",
            "is_emergency": bool(state.is_emergency), "emergency_message": EMERGENCY if state.is_emergency else None,
            "headline": "Unreviewed result", "ai_verification": "AI verification was not completed.",
            "rule_checks": "The state of the fixed rule checks could not be shown.",
            "meaning": "Nothing here has been checked. A clinician needs to review it.", "reported_symptoms": [],
            "symptoms_note": None, "conditions_to_consider": [], "conditions_note": None,
            "risk": "Risk could not be assessed. This does not mean the risk is low.", "not_understood": [],
            "next_steps": ([EMERGENCY] if state.is_emergency else []) + ["A clinician needs to review this result."]}


def explained(state, verification: dict, synthesis: dict) -> dict:
    """The checked AI explanation together with the fixed facts it must not hide. The facts come from the same code as the
    template, never from the model."""
    base = build(state, verification)
    keep = ("template_version", "is_emergency", "emergency_message", "rule_checks", "reported_symptoms", "symptoms_note",
            "conditions_to_consider", "conditions_note", "risk", "not_understood", "next_steps")
    outcome = verification.get("outcome")
    return {**{k: base[k] for k in keep}, "kind": "ai_synthesis", "reason": "completed", "headline": "Your assessment, explained",
            "ai_verification": "An independent AI review compared the results with your words and the knowledge used"
                               + (" and found points for a clinician to look at." if outcome == "PASS_WITH_WARNINGS" else " and reported no problem."),
            "meaning": "The wording below was written by AI from the recorded results, and each sentence was checked against them by fixed "
                       "rules. That can miss mistakes. It is not a diagnosis and no clinician has checked it.",
            "sections": synthesis["sections"], "sources": synthesis["sources"], "sentences_removed": len(synthesis["removed"]),
            "model_name": synthesis["model_name"]}


def apply(state, verification: dict, synthesis: dict | None = None) -> tuple[dict | None, list[str]]:
    """Called once by the orchestrator, after both layers and before anything is stored or returned.
    `synthesis`: the final AI explanation, when it was asked for. Returns (presentation or None when only the agents' own
    reviewed texts are shown, agents whose model text was withheld). Never raises."""
    if model_text_allowed(verification):
        if not synthesis or synthesis["status"] == "skipped_disabled":
            return None, []
        try:
            return (explained if synthesis["status"] == "completed" else build)(state, verification, synthesis), []
        except Exception as exc:  # noqa: BLE001
            logger.error("safe_presentation_failed error_class=%s", type(exc).__name__)
            return _minimal(state, "synthesis_failed"), []
    changed = _withhold_in_state(state)
    try:
        return build(state, verification), changed
    except Exception as exc:  # noqa: BLE001 - the model text is already gone; say the minimum
        logger.error("safe_presentation_failed error_class=%s", type(exc).__name__)
        return _minimal(state, (verification.get("ai") or {}).get("status")), changed
