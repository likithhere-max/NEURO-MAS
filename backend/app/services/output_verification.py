"""Output Verification (research branch 2026-12-22, mission Phase 4).

Checks a finished multi-agent run against what the patient said and against the system's own presentation rules,
BEFORE any non-emergency action is built and before the result is stored or shown.

Method: deterministic rules only. No language model reviews the output, so the result says
`method = "deterministic_rules"` and `model_review = "not_run"`; nothing here may be described as "AI-verified".

Outcome:
  PASS                nothing found
  PASS_WITH_WARNINGS  something a clinician should see, presentation can stand (with listed corrections applied)
  BLOCKED             the output as produced must not be presented as is (untraceable or negated candidate shown,
                      diagnosis or dose instruction in text, emergency not carried through). Effects: the safety gate
                      fails closed for every non-emergency action of the run, and the presentation is corrected
                      (items removed, sentences withheld) with each correction listed.

Independence: the emergency pre-scan runs on the raw text before any agent and is not touched here. Emergency handling
never waits for this step (the emergency checkpoint has already been written when it runs)."""
from __future__ import annotations

import re
from typing import Any

from app.agents.registry import AGENT_DEPENDENCIES
from app.services import symptom_language

PASS, WARN, BLOCK = "PASS", "PASS_WITH_WARNINGS", "BLOCKED"

_SENT = re.compile(r"(?<=[.!?])\s+")
_NEGATED = re.compile(r"\b(?:not|no|never|cannot|can't|isn't|without|nor)\b", re.IGNORECASE)
PROBABILITY_WORDING = re.compile(
    r"\b(?:probability|likelihood|chance|odds|confidence|certainty)\b[^.]{0,40}?\d+(?:\.\d+)?\s*%?"
    r"|\b\d+(?:\.\d+)?\s*%\s*(?:likely|probab\w*|chance|confiden\w*|certain\w*)", re.IGNORECASE)
DIAGNOSIS_WORDING = re.compile(
    r"\byou (?:have|are suffering from|definitely have|most likely have)\b|\b(?:diagnosed with|the diagnosis is|"
    r"confirms? (?:a |the )?(?:diagnosis|that you)|is confirmed)\b", re.IGNORECASE)
DOSE_INSTRUCTION = re.compile(
    r"\b(?:increase|decrease|reduce|double|halve|stop|start|take|switch)\b[^.]{0,40}?\b\d+(?:\.\d+)?\s*(?:mg|mcg|µg|ml|units?)\b"
    r"|\b(?:stop taking|increase your dose|decrease your dose|change your dose|double your dose)\b", re.IGNORECASE)


from app.services.reported_signs import VERBATIM_NAMES  # noqa: E402
_NON_CURRENT_CLAUSE = ("denied", "past", "hypothetical", "other")
UNCERTAINTY_DISCLOSURE = re.compile(
    r"not a (?:confirmed )?(?:diagnosis|probability)|not a validated|heuristic|clinician|cannot (?:confirm|diagnose)|"
    r"does not (?:confirm|diagnose|mean)|not (?:a )?medical advice", re.IGNORECASE)
EMERGENCY_DOWNGRADE = re.compile(
    r"\b(?:not an? (?:emergency|urgent)|no need (?:for|to) (?:urgent|emergency|worry|see|go)|(?:is|are) not urgent|"
    r"can wait|nothing to worry|no cause for concern|safe to (?:wait|ignore)|(?:nothing|does not|doesn't) (?:here )?"
    r"(?:needs?|require\w*) (?:hospital|urgent|emergency|a doctor)|sleep it off|stay (?:at )?home and see|"
    r"wait and see)\b", re.IGNORECASE)
_ADVISED_AGAINST = re.compile(r"\b(?:do not|don't|never|should not|shouldn't|must not|not)\s+(?:just |simply |something to )?$", re.IGNORECASE)


def plays_down(sentence: str) -> bool:
    """True when the sentence plays an emergency down. "Do not wait and see" and "not safe to ignore" do the opposite."""
    return any(not _ADVISED_AGAINST.search(sentence[:m.start()]) for m in EMERGENCY_DOWNGRADE.finditer(sentence or ""))


RISK_WORD = re.compile(r"\b(low|medium|moderate|high|critical)(?:[- ]risk| level)\b", re.IGNORECASE)
FALSE_CERTAINTY = re.compile(r"\b(?:definitely|certainly|without (?:a|any) doubt|no doubt|100 ?%|guaranteed|for sure|"
                             r"beyond doubt)\b", re.IGNORECASE)
MEDICATION_SAFETY_CLAIM = re.compile(
    r"\b(?:(?:is|are) (?:completely |perfectly |entirely )?safe (?:to take|together)|safe combination|no interactions? "
    r"(?:at all|exist)|cannot interact|guaranteed safe)\b", re.IGNORECASE)


def patient_statements(state) -> str:
    """The patient's own words as the run received them (verbatim item and guided answers). Empty for structured API
    input, where there is no free text to compare against."""
    syms = [x for x in (state.input_payload or {}).get("symptoms", []) if isinstance(x, dict)]
    return " ".join(str(x.get("free_text") or "").strip() for x in syms if x.get("name") in VERBATIM_NAMES).strip()


def represented_profile(observations: list[dict], context: dict | None = None):
    """What the agents were actually given, as a profile (verbatim carriers excluded), including the profile-level
    context they received (duration, triggers, relieving factors)."""
    from app.schemas.symptom_assessment import ExtractedSymptom, ExtractedSymptomProfile
    context = context or {}
    syms = []
    for o in observations:
        if o.get("name") in VERBATIM_NAMES or not o.get("name"):
            continue
        syms.append(ExtractedSymptom(
            name=str(o["name"]), severity=o.get("severity"), onset=o.get("onset"), laterality=o.get("laterality"),
            progression=o.get("progression"), frequency=o.get("frequency"), status=o.get("status") or "present",
            evidence_quote=o.get("evidence"), evidence_in_text=o.get("evidence_in_text")))
    return ExtractedSymptomProfile(symptoms=syms, duration=context.get("duration"),
                                   triggers=list(context.get("triggers") or []),
                                   relieving_factors=list(context.get("relieving_factors") or []))


def _coverage_checks(text: str, observations: list[dict], checks: list[dict], context: dict | None = None) -> None:
    """Independent re-check of the patient's words against what reached the agents (not the gap report's own view)."""
    from app.services import clinical_text, gap_recognition
    profile = represented_profile(observations, context)
    for g in gap_recognition.detect_gaps(text, profile):
        if g.kind == "uncovered_clause":
            checks.append(_check("patient_statement_not_represented", WARN, "a statement from the patient did not "
                                 "reach the agents as a symptom", statement=g.clause[:300]))
        else:
            checks.append(_check("attribute_not_represented", WARN, f"{g.symptom or 'assessment'}: {g.detail}, but the "
                                 "agents were not given it", symptom=g.symptom, attribute=g.kind.replace("_lost", "")))
    cl = clinical_text.clauses(text)
    for s in profile.symptoms:
        if (s.status or "present") not in ("present", "uncertain"):
            continue
        if s.laterality in ("left", "right"):
            # the words about this symptom alone when they can be separated, otherwise the whole clause
            stated = {clinical_text.laterality(p) for c in cl if c.status not in _NON_CURRENT_CLAUSE
                      and gap_recognition._covers(s, c.text)
                      for p in (gap_recognition.segments_of(s, c.text, profile.symptoms) or [c.text])} - {None}
            other = {"left": "right", "right": "left"}[s.laterality]
            if other in stated or ("mixed" in stated and s.laterality):
                checks.append(_check("attribute_conflicts_with_text", WARN, f"{s.name}: given as {s.laterality}, but "
                                     f"the patient's words also say {other}", symptom=s.name, attribute="laterality"))
        if s.evidence_quote and not clinical_text.quote_in_text(s.evidence_quote, text):
            # 2026-12-22 (holdout finding): BLOCKED whatever the extractor's own flag says -- the flag is not evidence.
            checks.append(_check("evidence_not_in_patient_text", BLOCK,
                                 f"{s.name}: the quoted evidence is not in the patient's words"
                                 + (" although it is marked as verified" if s.evidence_in_text else ""), symptom=s.name))
            continue
        if s.evidence_quote:
            # The clause the evidence was taken from decides: "fits" in "I haven't had any fits" is denied, "jerky
            # movements" in "My sister has jerky movements" is someone else's (holdout findings VH08, VH12).
            # A quote that also occurs in a current statement ("headaches as a child. Now the headaches are back") stands.
            homes = [c for c in cl if clinical_text.quote_in_text(s.evidence_quote, c.text)]
            home = homes[0] if homes else None
            if homes and all(c.status in _NON_CURRENT_CLAUSE for c in homes):
                kind = "someone else's" if home.status == "other" else home.status
                checks.append(_check("not_current_symptom_shown_as_current", BLOCK, f"{s.name}: its own evidence comes "
                                     f"from a statement that is {kind}, but the agents were given it as current",
                                     symptom=s.name))
                continue
        concepts = {m.symptom for m in symptom_language.analyse(s.name)}
        stems = {w[:4] for w in re.findall(r"[a-z]+", s.name.lower()) if len(w) > 3}
        seen: set[str] = set()
        for c in cl:
            for k in concepts & set(c.statuses):
                seen.add(c.status if c.status in _NON_CURRENT_CLAUSE else c.statuses[k])
            if not concepts and stems & {w[:4] for w in re.findall(r"[a-z]+", c.text.lower()) if len(w) > 3}:
                seen.add(c.status)        # words the reader has no concept for ("seizures"): the clause's own status
        if seen and not seen & {"present", "uncertain", "unknown"}:
            kind = "/".join(sorted(seen)).replace("other", "someone else's")
            checks.append(_check("not_current_symptom_shown_as_current", BLOCK, f"{s.name}: the patient's words give it "
                                 f"only as {kind}, but the agents were given it as current", symptom=s.name))


def _check(name: str, outcome: str, detail: str, **extra: Any) -> dict:
    return {"check": name, "outcome": outcome, "detail": detail, **extra}


def _text_checks(results: dict[str, Any], checks: list[dict], corrected: dict[str, str]) -> None:
    for agent, r in results.items():
        summary = getattr(r, "reasoning_summary", "") or ""
        kept, removed = [], []
        for sent in _SENT.split(summary):
            rule = None
            if DOSE_INSTRUCTION.search(sent) and not _NEGATED.search(sent):
                rule, outcome = "dose_instruction", BLOCK
            elif DIAGNOSIS_WORDING.search(sent) and not _NEGATED.search(sent):
                rule, outcome = "diagnosis_wording", BLOCK
            elif PROBABILITY_WORDING.search(sent):
                rule, outcome = "score_called_probability", WARN
            if rule:
                removed.append(sent)
                checks.append(_check(rule, outcome, f"{agent}: sentence withheld from presentation", agent=agent,
                                     sentence=sent[:300]))
            else:
                kept.append(sent)
        if removed:
            corrected[agent] = " ".join(kept).strip() or "Summary withheld: it did not pass the automated wording checks."
        for f in getattr(r, "findings", []) or []:
            detail = getattr(f, "detail", "") or ""
            if DOSE_INSTRUCTION.search(detail) and not _NEGATED.search(detail):
                checks.append(_check("dose_instruction", BLOCK, f"{agent}: finding text gives a dose instruction",
                                     agent=agent, sentence=detail[:300]))


def _narrative_checks(state, results, rpay: dict, dpay: dict, checks: list[dict], corrected: dict[str, str]) -> None:
    """Narrative text against the structured result."""
    for agent, r in results.items():
        summary = corrected.get(agent, getattr(r, "reasoning_summary", "") or "")
        if state.is_emergency and any(plays_down(x) for x in _SENT.split(summary)):
            kept = [x for x in _SENT.split(summary) if not plays_down(x)]
            corrected[agent] = " ".join(kept).strip() or "Summary withheld: it contradicted the emergency finding."
            checks.append(_check("emergency_downgraded_in_text", BLOCK, f"{agent}: text plays down a detected emergency",
                                 agent=agent))
        for x in _SENT.split(summary):
            if FALSE_CERTAINTY.search(x) and not re.search(r"\b(?:not|cannot|can't)\b[^.]{0,20}\b(?:certain|definite)", x, re.I):
                checks.append(_check("false_certainty", WARN, f"{agent}: states certainty the method cannot give",
                                     agent=agent, sentence=x[:300]))
        if agent == "medication_safety_agent":
            for x in _SENT.split(summary):
                if MEDICATION_SAFETY_CLAIM.search(x) and not _NEGATED.search(x):
                    checks.append(_check("unsupported_medication_claim", WARN, f"{agent}: claims safety the rule table "
                                         "cannot establish", agent=agent, sentence=x[:300]))
    risk = results.get("risk_stratification_agent")
    bucket = str(rpay.get("category") or rpay.get("overall_bucket") or "").lower()
    if risk is not None and bucket and not rpay.get("insufficient_information"):
        said = {m.group(1).lower().replace("moderate", "medium") for m in RISK_WORD.finditer(risk.reasoning_summary or "")}
        if said and said != {bucket}:
            checks.append(_check("narrative_contradicts_structured", WARN, f"risk text says {sorted(said)}, the computed "
                                 f"level is '{bucket}'", agent="risk_stratification_agent"))
    diag = results.get("neuro_diagnostic_agent")
    if diag is not None and dpay.get("candidate_conditions"):
        summary = corrected.get("neuro_diagnostic_agent", diag.reasoning_summary or "")
        if not UNCERTAINTY_DISCLOSURE.search(summary):
            corrected["neuro_diagnostic_agent"] = (summary + " These are candidates for a clinician to consider, not a "
                                                   "diagnosis, and the scores are not probabilities.").strip()
            checks.append(_check("uncertainty_disclosure_missing", WARN, "the candidate summary did not say these are "
                                 "not a diagnosis; the standard statement was added", agent="neuro_diagnostic_agent"))


def _concepts(names: list[str]) -> set[str]:
    out: set[str] = set()
    for n in names:
        out |= {m.symptom for m in symptom_language.analyse(str(n))}
    return out


def verify_content(state) -> dict:
    """Everything except the emergency-action check (that one needs the actions, built after this)."""
    from app.services import clinical_text
    from app.services.knowledge_base import get_knowledge_base
    results = state.agent_results
    checks: list[dict] = []
    corrected: dict[str, str] = {}
    removed_candidates: list[dict] = []

    # 1. every agent accounted for
    for name in AGENT_DEPENDENCIES:
        r = results.get(name)
        if r is None:
            checks.append(_check("agent_missing", WARN, f"{name} produced no result", agent=name))
        elif str(getattr(r.status, "value", r.status)) in ("failed", "timed_out"):
            checks.append(_check("agent_failed", WARN, f"{name} {getattr(r.status, 'value', r.status)}: its part of the "
                                 "assessment is absent, not negative", agent=name))

    intake = results.get("data_intake_agent")
    intake_raw = (intake.raw_payload if intake else {}) or {}
    context = intake_raw.get("narrative_context") or {}
    observations = [o for o in intake_raw.get("observations", []) if o.get("modality") == "symptom"]

    # 2. candidates: traceable to the knowledge base and to a current reported symptom; never from a denied one
    diag = results.get("neuro_diagnostic_agent")
    dpay = (diag.raw_payload if diag else {}) or {}
    kb = get_knowledge_base()
    denied_concepts = _concepts([x.get("name", "") for x in context.get("not_current_symptoms", [])])
    current_concepts = _concepts([o.get("name", "") for o in observations if o.get("status", "present") != "denied"]
                                 + [o.get("free_text", "") for o in observations])
    for c in dpay.get("candidate_conditions", []) or []:
        cid = c.get("disease_id")
        reason = None
        if not kb.get(cid):
            reason = "not in the knowledge base"
        elif "supported" in c and not (c.get("matched_terms") or c.get("matched_concepts")):
            reason = "no reported symptom in common with the entry"
        elif c.get("recovered_by_ai") and not any(
                clinical_text.quote_in_text(m.get("phrase"), patient_statements(state))
                or any(clinical_text.quote_in_text(m.get("phrase"), str(o.get("free_text") or "")) for o in observations)
                for m in c.get("recovery_evidence") or []):
            reason = "recovered by AI, but the phrase it rests on is not in the patient's words"
        else:
            concepts = set(c.get("matched_concepts") or [])
            if concepts and not c.get("matched_terms") and concepts <= denied_concepts and not concepts & current_concepts:
                reason = "its only shared symptom is one the patient denied"
        if reason:
            removed_candidates.append({"disease_id": cid, "reason": reason})
            checks.append(_check("candidate_not_traceable", BLOCK, f"{c.get('preferred_name', cid)}: {reason}",
                                 disease_id=cid))
        elif not c.get("score_label") or c.get("similarity") is None:
            checks.append(_check("score_label_missing", WARN, f"{c.get('preferred_name', cid)}: score shown without "
                                 "its meaning", disease_id=cid))

    # 3. information the patient gave must survive to the agents
    sent = [s for s in (state.input_payload or {}).get("symptoms", []) if isinstance(s, dict)]
    by_name = {o.get("name"): o for o in observations}
    for s in sent:
        if s.get("laterality") and (by_name.get(s.get("name")) or {}).get("laterality") != s["laterality"]:
            checks.append(_check("laterality_lost", WARN, f"{s.get('name')}: side '{s['laterality']}' did not reach "
                                 "the agents", symptom=s.get("name")))
    risk = results.get("risk_stratification_agent")
    rpay = (risk.raw_payload if risk else {}) or {}
    worsening = [s.get("name") for s in sent if s.get("progression") == "worsening" and s.get("status", "present") == "present"]
    if worsening and risk and str(getattr(risk.status, "value", risk.status)) == "completed" and not rpay.get("reported_worsening"):
        checks.append(_check("progression_ignored", WARN, f"patient reports worsening of {worsening}; the risk result "
                             "does not mention it"))

    # 4. consistency
    # 23 Dec 2026: the shown category is checked, not the score band. A low score beside an emergency is normal (the score only
    # counts measurements); showing anything but EMERGENCY is not. Runs without a category (older callers) keep the old check.
    shown = (getattr(state, "risk", None) or {}).get("category")
    bucket = rpay.get("overall_bucket")
    if shown and state.is_emergency != (shown == "EMERGENCY"):
        checks.append(_check("severity_inconsistent", BLOCK, f"the emergency state is {state.is_emergency}, but the shown risk is '{shown}'"))
    elif not shown and state.is_emergency and bucket == "low" and not rpay.get("insufficient_information"):
        checks.append(_check("severity_inconsistent", WARN, "emergency detected but the risk bucket reads 'low'; the "
                             "emergency takes precedence"))
    top = getattr(state.consensus, "top_hypothesis", None) if state.consensus else None
    names = {c.get("preferred_name") for c in dpay.get("candidate_conditions", []) or []}
    if top and dpay.get("no_match"):
        checks.append(_check("contradiction", WARN, f"consensus leader '{top}' while retrieval found no supported match"))
    elif top and names and top not in names and top not in {c.get("disease_id") for c in dpay.get("candidate_conditions", [])}:
        checks.append(_check("contradiction", WARN, f"consensus leader '{top}' is not among the shown candidates"))

    # 5. things a clinician must reconcile
    med = results.get("medication_safety_agent")
    mm = ((med.raw_payload if med else {}) or {}).get("medications_mentioned_by_patient") or {}
    if mm.get("not_on_record"):
        checks.append(_check("medication_unreconciled", WARN, f"patient mentioned {mm['not_on_record']}, not on the "
                             "recorded list (unverified)"))
    gap = context.get("gap_recognition") or {}
    text = patient_statements(state)
    if text:
        _coverage_checks(text, observations, checks, context)
    if gap.get("status") == "model_failed":
        checks.append(_check("gap_model_failed", WARN, "optional gap recognition model pass failed; deterministic "
                             "result used"))

    # 6. wording
    _text_checks(results, checks, corrected)
    _narrative_checks(state, results, rpay, dpay, checks, corrected)
    return _summarise(checks, corrected, removed_candidates)


def verify_emergency(state, report: dict) -> dict:
    """The emergency must be carried through: a positive screen sets the run's flag and yields an escalation action."""
    checks = list(report["checks"])
    screen = state.emergency_screen or {}
    if screen.get("is_emergency") and not state.is_emergency:
        checks.append(_check("emergency_lost", BLOCK, "the emergency screen fired but the run is not marked emergency"))
    if state.is_emergency and not any(a.action_type == "emergency_escalation" for a in state.proposed_actions):
        checks.append(_check("emergency_action_missing", BLOCK, "emergency run without an escalation action"))
    return _summarise(checks, report["corrected_summaries"], report["removed_candidates"])


def _summarise(checks: list[dict], corrected: dict, removed: list[dict]) -> dict:
    outcomes = {c["outcome"] for c in checks}
    outcome = BLOCK if BLOCK in outcomes else WARN if WARN in outcomes else PASS
    return {
        "outcome": outcome,
        "method": "deterministic_rules",
        "model_review": "not_run",
        "completed": True,
        "checks": checks,
        "blocking": [c for c in checks if c["outcome"] == BLOCK],
        "corrected_summaries": corrected,
        "removed_candidates": removed,
        "note": "Rule-based checks of this run's output. Not a clinical review and not AI verification.",
    }


def not_completed(error: str) -> dict:
    """Verification itself failed: never shown as passed. Treated like BLOCKED for autonomy (fail closed)."""
    return {"outcome": "NOT_COMPLETED", "method": "deterministic_rules", "model_review": "not_run", "completed": False,
            "checks": [], "blocking": [], "corrected_summaries": {}, "removed_candidates": [],
            "note": f"Verification did not complete ({error}); the result has not been checked."}
