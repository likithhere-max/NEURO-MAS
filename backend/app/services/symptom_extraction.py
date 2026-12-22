"""
Natural-language symptom extraction (new feature, 2-day review sprint).

Turns a patient's free-text symptom description into the SAME structured
`SymptomIn` contract every existing agent already consumes
(app/schemas/api.py: name/severity/onset/free_text). This is deliberately a
translation layer only -- it does not replace, extend, or bypass
data_intake_agent / neuro_diagnostic_agent / risk_stratification_agent /
knowledge_agent, all of which are completely unchanged by this feature.

Uses the existing single Gemini access point (app/ai/gemini_service.py) --
no new model wiring. On any Gemini failure this raises SymptomExtractionError
rather than silently returning an empty/fabricated profile, so the caller
(the workflow route) can surface a real error instead of pretending
extraction happened.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import re

from app.ai.gemini_service import GeminiServiceError, generate_structured
from app.schemas.api import SymptomIn
from app.schemas.symptom_assessment import ExtractedSymptom, ExtractedSymptomProfile, SymptomAssessmentIn
from app.services import clinical_text, symptom_language

logger = logging.getLogger("neuromas.symptom_extraction")

SYSTEM_INSTRUCTION = (
    "You extract structured clinical features from a patient's own free-text "
    "description of their symptoms, for a neurological decision-support "
    "prototype. You are NOT diagnosing anything and must never name a "
    "disease, condition, or ICD code in your output -- only the symptoms, "
    "timing, and context the patient actually described. Rules: "
    "(1) Only include a symptom, duration, severity, or feature the patient "
    "explicitly stated or clearly implied -- never invent one. "
    "(2) If something is ambiguous or not stated (e.g. exact severity), "
    "leave the field empty/null and add a note to missing_information "
    "instead of guessing. "
    "(3) 'associated_features' means secondary symptoms mentioned alongside "
    "the primary complaint (e.g. stiffness, slowness) -- keep each one short "
    "(2-4 words). "
    "(4) Do not add medical interpretation, severity judgment, or urgency "
    "assessment beyond what the patient's own words support. "
    "(5) For every symptom copy the patient's exact words it comes from into evidence_quote (a verbatim substring). "
    "(6) Fill laterality (left, right, bilateral) and progression (worsening, improving, stable) only when the "
    "patient's words state it for that symptom; otherwise leave them null. "
    "(7) Include symptoms the patient denies, had only in the past, or mentions hypothetically, with status "
    "denied, past or hypothetical; status present only for what the patient has now. "
    "(8) Patients use everyday English, not medical words. Read what they mean: trouble with daily activities, tasks, "
    "money, recipes, words, names, places, moods or sleep is a symptom too. Give it a short plain name that keeps their "
    "meaning ('I sometimes struggle to follow familiar recipes' -> name 'difficulty following familiar tasks', frequency "
    "'sometimes', context 'familiar recipes'). Never replace their words with a disease or a stronger medical claim. "
    "(9) For each symptom fill onset, frequency, severity, progression, triggers (in context) and location only from the words "
    "about THAT symptom, copied as the patient said them (for example 'sometimes', 'for 18 months'). Do not copy a time or a "
    "course from one symptom to another. "
    "(10) 'Right' or 'left' is a side of the body only: 'the right words' and 'left the stove on' state no side. "
    "(11) If you are not sure what a statement means, use status uncertain and say why in missing_information."
)


class SymptomExtractionError(Exception):
    """Raised when Gemini extraction fails after retries. Callers must not
    fabricate a fallback structured profile -- surface this as a real error
    to the user instead (unlike the narrative-only Gemini call sites
    elsewhere in this codebase, there is no safe deterministic template for
    'guess what symptoms this paragraph describes')."""


def _build_prompt(payload: SymptomAssessmentIn) -> str:
    lines = [f'Patient\'s own description: "{payload.free_text.strip()}"']
    follow_ups = {
        "When did it start / has it changed?": payload.onset_answer,
        "Is it getting worse?": payload.worsening_answer,
        "How severe is it?": payload.severity_answer,
        "How often does it occur?": payload.frequency_answer,
        "Where does it occur?": payload.location_answer,
        "Anything that triggers it?": payload.triggers_answer,
        "Any associated symptoms?": payload.associated_symptoms_answer,
    }
    answered = {q: a for q, a in follow_ups.items() if a and a.strip()}
    if answered:
        lines.append("\nAdditional patient-provided answers to guided questions:")
        for q, a in answered.items():
            lines.append(f"- {q} -> {a.strip()}")
    lines.append(
        "\nExtract the structured clinical feature profile described above. "
        "Remember: no diagnosis, no invented facts, flag anything ambiguous "
        "in missing_information instead of guessing."
    )
    return "\n".join(lines)


def patient_text(payload: SymptomAssessmentIn) -> str:
    """Everything the patient typed, in one string: the text every extraction is checked against."""
    texts = [payload.free_text, payload.onset_answer, payload.worsening_answer, payload.severity_answer,
             payload.frequency_answer, payload.location_answer, payload.triggers_answer,
             payload.associated_symptoms_answer]
    return ". ".join(t.strip() for t in texts if t and t.strip())


async def extract_symptom_profile(payload: SymptomAssessmentIn) -> ExtractedSymptomProfile:
    prompt = _build_prompt(payload)
    try:
        profile = await asyncio.to_thread(
            generate_structured,
            prompt,
            ExtractedSymptomProfile,
            system_instruction=SYSTEM_INSTRUCTION,
        )
        return ground_profile(profile, patient_text(payload), source="extraction")
    except GeminiServiceError as exc:
        logger.error("symptom_extraction_failed error=%s", type(exc).__name__)
        raise SymptomExtractionError(
            "Could not extract structured symptoms from the description right now "
            "(the language model call failed). Please try again."
        ) from exc


_STATUSES = {"present", "denied", "past", "hypothetical", "uncertain"}
_LATERALITY = {"left", "right", "bilateral", "one_side", "mixed"}


def ground_profile(profile: ExtractedSymptomProfile, source_text: str, source: str = "extraction") -> ExtractedSymptomProfile:
    """Deterministic validation of an extraction against the patient's own text (audit F1). It never adds a symptom.
      * evidence_in_text: the quoted words really occur in the text.
      * status: normalised; a symptom the model calls present but whose quote sits in a denied/past/hypothetical clause
        takes the clause's status (the clause reader is evaluated; the model is not).
      * laterality / progression: kept only if the quote (or, without a quote, the text) states them; filled from the
        quote when the quote states them and the model left them empty.
      * origin: "reported" when the symptom is grounded in the patient's words, otherwise "inferred"."""
    text = source_text or ""
    clause_list = clinical_text.clauses(text)
    for sym in profile.symptoms:
        sym.source = source                                # set here, never by the model (it wrote "patient" or "text" itself)
        quote = (sym.evidence_quote or "").strip() or None
        if quote and not clinical_text.quote_in_text(quote, text):
            # a shortened or tidied quote is replaced by the patient's exact sentence; one that matches nothing is dropped
            quote = clinical_text.locate_quote(quote, clause_list)
            sym.evidence_quote = quote
        sym.evidence_in_text = clinical_text.quote_in_text(quote, text) if quote else False
        status = (sym.status or "present").strip().lower()
        status = status if status in _STATUSES else "uncertain"
        if sym.evidence_in_text:
            for c in clause_list:
                if clinical_text.quote_in_text(quote, c.text) and c.status in ("denied", "past", "hypothetical", "other") \
                        and status == "present":
                    status = "denied" if c.status == "other" else c.status   # someone else's symptom is not the patient's
                    break
        sym.status = status
        basis = quote if sym.evidence_in_text else text
        said_side = clinical_text.laterality(basis)
        side = (sym.laterality or "").strip().lower() or None
        if side and side not in _LATERALITY:
            side = None
        if side and said_side is None:
            side = None                                   # the words do not state a side: not kept
        sym.laterality = side or (said_side if sym.evidence_in_text else None)
        said_course = clinical_text.progression(basis)
        course = (sym.progression or "").strip().lower() or None
        sym.progression = course if (course and said_course) else (said_course if sym.evidence_in_text else None)
        if sym.evidence_in_text and not (sym.frequency or "").strip():
            sym.frequency = clinical_text.stated_frequency(quote, clause_list)
        if sym.severity and not clinical_text.severity_stated(sym.severity, quote if sym.evidence_in_text else text):
            sym.severity = None                          # a severity the words do not state is a judgement, not a report
        name_words = {w for w in re.findall(r"[a-z]+", sym.name.lower()) if len(w) > 3}
        grounded = sym.evidence_in_text or bool(name_words & set(re.findall(r"[a-z]+", text.lower())))
        sym.origin = "reported" if grounded else "inferred"
    return profile


NOT_CURRENT = ("denied", "past", "hypothetical")


def narrative_context(profile: ExtractedSymptomProfile) -> dict:
    """Profile-level information that used to be dropped before the agents (audit F2). Patient-reported, unverified.
    Symptoms the patient denies, had only in the past or mentions hypothetically are listed here and NOT passed to the
    agents as symptoms, so no agent has to understand negation to avoid treating them as current."""
    return {
        "not_current_symptoms": [{"name": s.name, "status": s.status, "evidence": s.evidence_quote}
                                 for s in profile.symptoms if s.status in NOT_CURRENT],
        "inferred_symptoms": [s.name for s in profile.symptoms if s.origin == "inferred"],
        "duration": profile.duration, "progression": profile.progression,
        "triggers": list(profile.triggers), "relieving_factors": list(profile.relieving_factors),
        "relevant_history": list(profile.relevant_history), "medications_mentioned": list(profile.medications_mentioned),
        "missing_information": list(profile.missing_information),
    }


def extracted_profile_to_symptom_ins(
    raw_free_text: str, profile: ExtractedSymptomProfile
) -> list[SymptomIn]:
    """
    Converts the rich extraction into the plain SymptomIn list every
    existing agent already expects. Two important, deliberate choices:

    1. The FIRST entry carries the patient's raw, un-paraphrased free text
       verbatim in `free_text`. data_intake_agent's deterministic emergency
       keyword scanner (app/services/clinical_rules.detect_emergency) scans
       every symptom's free_text -- this guarantees the safety-critical scan
       always sees the patient's exact original wording, never a
       Gemini-paraphrased version of it.
    2. Associated features become their own SymptomIn entries too (not just
       metadata), because neuro_diagnostic_agent only looks at symptoms with
       modality=="symptom" when building its semantic-search query -- so a
       feature like "stiffness" or "slower movement" needs to be a real
       symptom entry to actually influence which conditions get retrieved.
    """
    out: list[SymptomIn] = [
        # model_construct: the person's own words are bounded at the API (20,000 characters) and must stay whole for the
        # emergency rules, so the shorter per-observation limit of the public endpoint does not apply here.
        SymptomIn.model_construct(
            name="patient-reported symptoms (verbatim)",
            severity=None,
            onset=(profile.duration or None) and profile.duration[:100],
            free_text=raw_free_text.strip(),
        )
    ]
    # 23 Dec 2026: the profile's overall duration and course used to be copied onto EVERY symptom without its own ("hand
    # weakness, worsening, 18 months" for something that happened today). They now stay at profile level (narrative_context)
    # unless there is only one symptom they can belong to.
    only_one = sum(1 for s in profile.symptoms if s.status not in NOT_CURRENT) == 1
    shared_onset = profile.duration if only_one else None
    shared_course = profile.progression if only_one else None
    for s in profile.symptoms:
        if s.status in NOT_CURRENT:          # kept in narrative_context(); never sent to the agents as a symptom
            continue
        detail_bits = [b for b in (s.location, s.frequency, s.context) if b]
        out.append(
            SymptomIn(
                name=s.name[:300],            # model output: clip rather than fail the whole assessment
                severity=s.severity[:50] if s.severity else None,
                onset=(s.onset or shared_onset or "")[:100] or None,
                free_text=(f"{s.name}" + (f" ({'; '.join(detail_bits)})" if detail_bits else ""))[:5000],
                laterality=s.laterality, location=(s.location or None) and s.location[:200],
                frequency=(s.frequency or None) and s.frequency[:200],
                progression=(s.progression or (shared_course if s.status in (None, "present") else None) or None)
                and str(s.progression or shared_course)[:50],
                status=s.status or "present", evidence=(s.evidence_quote or None) and s.evidence_quote[:1000],
                evidence_in_text=s.evidence_in_text, origin=s.origin, source=s.source or "extraction",
            )
        )
    for feature in profile.associated_features:
        grounded = clinical_text.quote_in_text(feature, raw_free_text)
        out.append(
            SymptomIn(
                name=feature[:300],
                severity=None,
                onset=None,
                free_text=feature[:5000],
                status="present", evidence=feature[:1000] if grounded else None, evidence_in_text=grounded,
                origin="reported" if grounded else "inferred", source="extraction",
            )
        )
    return out


# ---------------------------------------------------------------- built-in reader (no model, no network)
# Used only when SYMPTOM_READER_FALLBACK is on and the language model is unavailable or not permitted. It is the
# deterministic phrase reader in symptom_language, so it can only report what it recognises; the result says so.
BUILT_IN_READER_NOTE = ("read by the built-in phrase reader, not a language model: it recognises a limited list of "
                        "symptoms and may miss some of what was described")
READABLE_SYMPTOMS = {
    "rest_tremor": "resting tremor", "action_tremor": "tremor during movement", "unspecified_tremor": "tremor",
    "balance_problem": "balance problems", "blurred_vision": "blurred vision",
    "coordination_change": "coordination problems", "daily_task_difficulty": "difficulty following familiar tasks",
    "getting_lost": "getting lost", "dizziness": "dizziness", "falls": "falls", "fatigue": "fatigue",
    "handwriting_change": "handwriting change", "headache": "headache", "light_sensitivity": "light sensitivity",
    "low_mood": "low mood", "memory_complaint": "memory loss", "nausea": "nausea", "neck_pain": "neck pain",
    "numbness": "numbness or tingling", "palpitations": "palpitations", "sleep_problem": "sleep problems",
    "slowness": "slowness of movement (bradykinesia)", "speech_change": "speech difficulty", "stiffness": "stiffness (rigidity)",
    "walking_difficulty": "walking or gait changes", "word_finding": "word-finding difficulty",
}
_DURATION = re.compile(r"\b(?:for|since|over|past|last)\b[^.,;\n]{0,30}?\b(?:day|week|month|year)s?\b(?: ago)?",
                       re.IGNORECASE)


# Medicine NAMES only, to notice a mention for reconciliation (never treated as taken, never dosed). The rule tables'
# names plus common generics; a name not listed here is simply not noticed (the Gemini extractor has no such list).
_COMMON_GENERICS = ("ibuprofen paracetamol acetaminophen aspirin naproxen diclofenac codeine tramadol levetiracetam "
                    "topiramate gabapentin pregabalin phenytoin lacosamide clonazepam diazepam lorazepam sumatriptan "
                    "rizatriptan propranolol amitriptyline nortriptyline duloxetine sertraline fluoxetine donepezil "
                    "rivastigmine galantamine memantine riluzole baclofen tizanidine prednisolone prednisone "
                    "methylprednisolone ropinirole pramipexole rasagiline selegiline amantadine primidone metformin "
                    "insulin atorvastatin simvastatin clopidogrel apixaban rivaroxaban dabigatran").split()


@functools.lru_cache(maxsize=1)
def _medicine_names() -> frozenset[str]:
    from app.services import clinical_rules as cr
    names = set(_COMMON_GENERICS) | set(cr.BRAND_TO_GENERIC) | set(cr.BRAND_TO_GENERIC.values()) | cr.covered_drug_terms()
    for members in cr.DRUG_CLASS_MEMBERS.values():
        names |= set(members)
    return frozenset(n for n in names if len(n) >= 5 and n.isalpha())


def mentioned_medicines(text: str) -> list[str]:
    """Medicine names the patient wrote in CURRENT clauses ("I stopped taking X years ago" is still a mention the
    clinician may want, so past clauses count; denied and hypothetical ones do not)."""
    found: list[str] = []
    for c in clinical_text.clauses(text):
        if c.status in ("denied", "hypothetical", "other"):
            continue
        for w in re.findall(r"[a-z]+", c.text.lower()):
            if w in _medicine_names() and w not in found:
                found.append(w)
    return found


def extract_with_built_in_reader(payload: SymptomAssessmentIn) -> ExtractedSymptomProfile | None:
    """None when nothing is recognised, so the caller keeps its normal "could not read this" behaviour."""
    text = patient_text(payload)
    found: dict[str, str] = {}
    for mention in symptom_language.analyse(text):
        if mention.status == "present":
            found.setdefault(mention.symptom, mention.evidence)
    if not found:
        return None
    duration = _DURATION.search(text)
    profile = ExtractedSymptomProfile(
        symptoms=[ExtractedSymptom(name=READABLE_SYMPTOMS.get(k, k.replace("_", " ")),
                                   context=f'patient wrote "{evidence}"', status="present",
                                   source="built_in_reader") for k, evidence in found.items()],
        duration=duration.group(0) if duration else None,
        progression=clinical_text.progression(clinical_text.current_text(text)),
        medications_mentioned=mentioned_medicines(text),
        missing_information=[BUILT_IN_READER_NOTE],
    )
    # the reader normalises spelling, so its evidence is located through the clause that holds it
    for sym, (k, evidence) in zip(profile.symptoms, found.items()):
        clause = next((c for c in clinical_text.clauses(text) if c.statuses.get(k) == "present"), None)
        sym.evidence_quote = clause.text if clause else None
    return ground_profile(profile, text, source="built_in_reader")
