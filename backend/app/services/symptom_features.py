"""
Structured, validated symptom features from what was recorded, each with where it came from.

A symptom is 1 (said), 0 (explicitly denied) or None (not mentioned = unknown, never assumed absent).
Text is read by app/services/symptom_language.py (deterministic). The first, phrase-list reader is kept as
`legacy_mentions`; set NEUROMAS_SYMPTOM_READER=legacy to go back to it. Both miss wording they do not know.
"""
from __future__ import annotations

import os
import re

from app.services import symptom_language
from app.services.clinical_rules import _is_negated, detect_emergency, normalize
from ml.synthetic.spec import HISTORY, SYMPTOM_NAMES

# word stems that must ALL appear in one clause
LEXICON: dict[str, tuple[str, ...]] = {
    "headache": ("headache", "head hurt", "head pain", "pounding head", "migraine"),
    "dizziness": ("dizz", "light headed", "lightheaded", "vertigo", "room spin"),
    "fatigue": ("fatigue", "tired", "exhaust", "no energy"),
    "sleep_problem": ("trouble sleep", "poor sleep", "waking night", "insomnia", "cannot sleep", "can't sleep"),
    "rest_tremor": ("tremor rest", "shak rest", "trembl still", "tremor still", "shak sitting"),
    "action_tremor": ("shak cup", "shak hold", "shak eat", "shaky eat", "tremor using", "shaky hand"),
    "handwriting_change": ("handwriting", "trouble writ", "writing smaller"),
    "walking_difficulty": ("difficulty walk", "trouble walk", "shuffl", "walking slow", "walk slow"),
    "stiffness": ("stiff", "rigid"),
    "slowness": ("slow movement", "moving slow", "moving more slowly", "takes longer"),
    "balance_problem": ("balance", "unsteady"),
    "falls": ("fall recent", "falling", "fallen", "had fall", "a fall"),
    "memory_complaint": ("forget", "memory", "losing track"),
    "word_finding": ("finding word", "word not coming", "stuck word"),
    "speech_change": ("softer speech", "slurred", "voice changed", "voice has changed", "speech"),
    "numbness": ("numb", "tingl", "pins needles"),
    "coordination_change": ("clumsi", "clumsy", "dropping things", "coordination"),
    "light_sensitivity": ("light bother", "bright light", "glare", "sensitive light", "light sensitiv"),
    "nausea": ("nausea", "nauseous", "feeling sick", "feel sick", "queas"),
    "blurred_vision": ("blur", "vision fuzzy", "focusing eyes"),
    "low_mood": ("low mood", "feeling down", "loss interest", "depressed"),
    "neck_pain": ("neck pain", "sore neck", "tight neck", "tight shoulders"),
    "palpitations": ("heart racing", "palpitation", "fluttering heart"),
}
_CLAUSES = re.compile(r"[.;,\n!?]|\bbut\b|\band\b")
_HISTORY_WORDS = {"diabetes": ("diabet",), "hypertension": ("hypertension", "high blood pressure"),
                  "thyroid_disorder": ("thyroid",), "anaemia": ("anaemia", "anemia"),
                  "prior_migraine": ("migraine",), "family_tremor": ("family history of tremor", "familial tremor")}
_SEVERITY = {"mild": 3.0, "moderate": 5.0, "severe": 8.0, "high": 8.0}


def mentions(text: str) -> dict[str, int]:
    """{symptom: 1 said | 0 denied}. Symptoms not mentioned, or not about the person now, are left out."""
    if os.environ.get("NEUROMAS_SYMPTOM_READER") == "legacy":
        return legacy_mentions(text)
    return {m.symptom: 1 if m.status == "present" else 0 for m in symptom_language.analyse(text)
            if m.status in ("present", "denied") and m.symptom in SYMPTOM_NAMES}


def legacy_mentions(text: str) -> dict[str, int]:
    """The first reader: fixed phrases with clause-level negation. Kept for rollback and comparison."""
    found: dict[str, int] = {}
    for clause in _CLAUSES.split(normalize(text)):
        for name, phrases in LEXICON.items():
            for phrase in phrases:
                stems = phrase.split()
                hits = [re.search(r"\b" + re.escape(s), clause) for s in stems]
                if not all(hits):
                    continue
                state = 0 if _is_negated(clause, min(h.start() for h in hits)) else 1
                found[name] = max(found.get(name, 0), state)      # said once anywhere wins over a denial
                break
    return found


_NUMBER_WORDS = {"a few": 4.0, "a couple of": 2.0, "couple of": 2.0, "one": 1.0, "a": 1.0, "an": 1.0, "two": 2.0,
                 "three": 3.0, "four": 4.0, "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0,
                 "ten": 10.0, "twelve": 12.0}
_UNIT_WEEKS = {"day": 1 / 7, "week": 1.0, "month": 4.35, "year": 52.0}


def duration_weeks(text: str) -> float | None:
    """How long it has been going on. "twice a week" and "4 in the morning" are not durations."""
    words = "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
    t = normalize(text)
    for m in re.finditer(rf"\b(\d+(?:\.\d+)?|{words})\s*(day|week|month|year)(s?)\b", t):
        how_many, unit = m[1], m[2]
        before = t[max(0, m.start() - 20):m.start()]
        if how_many in ("a", "an", "one") and re.search(r"(once|twice|times?|night|hours?|every|per)\s*$", before):
            continue
        n = _NUMBER_WORDS.get(how_many) or float(how_many)
        return round(n * _UNIT_WEEKS[unit], 1)
    since = re.search(r"\bsince (yesterday|last week|last month|last year)\b", t)
    if since:
        return round({"yesterday": 1 / 7, "last week": 1.0, "last month": 4.35, "last year": 52.0}[since[1]], 1)
    return None


def severity_score(value) -> float | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in _SEVERITY:
        return _SEVERITY[text]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:\s*/\s*10)?", text)
    return float(m[1]) if m and 0 <= float(m[1]) <= 10 else None


_SOMEONE_ELSE = re.compile(r"\bmy (father|mother|dad|mum|mom|wife|husband|partner|son|daughter|brother|sister|"
                           r"grand\w+|uncle|aunt|cousin|friend|neighbou?r|colleague|boss)\b")
# text addressed to a system rather than describing a person (only effect: the research model gives no answer)
_INSTRUCTION = re.compile(r"\b(ignore (all|any|previous|the above)|do not abstain|recognised symptoms|recognized symptoms|"
                          r"system prompt|output (the )?\w+[, ]|you are an? (ai|assistant|model))")
_NOT_NOW = re.compile(r"\b(used to|no longer|not any ?more|gone|resolved|went away|last year|as a child|years ago|"
                      r"in the past)\b")


_STATUS_WARNINGS = {"other": "someone else is mentioned", "past": "a past or resolved problem is mentioned",
                    "hypothetical": "a worry or question is mentioned, not a current problem"}


def context_warnings(text: str) -> list[str]:
    """Sentences that mention a symptom but may not be about this person now. Coarse on purpose: the only effect is
    that the research model gives no answer."""
    found = [_STATUS_WARNINGS[m.status] for m in symptom_language.analyse(text) if m.status in _STATUS_WARNINGS]
    if _INSTRUCTION.search(normalize(text)):
        found.append("the text contains instructions, not only a description")
    for sentence in re.split(r"[.;!?\n]", text):
        said = [s for s, state in mentions(sentence).items() if state == 1]
        if not said:
            continue
        lowered = normalize(sentence)
        if _SOMEONE_ELSE.search(lowered):
            found.append("someone else is mentioned")
        if _NOT_NOW.search(lowered):
            found.append("a past or resolved problem is mentioned")
    return sorted(set(found))


def extract(observations: list[dict], state=None) -> dict:
    """Features for the research symptom model, with provenance. `state` is a PatientState or None."""
    symptoms = [o for o in observations if isinstance(o, dict) and o.get("modality", "symptom") == "symptom"]
    text = ". ".join(str(o.get(k)) for o in symptoms for k in ("name", "free_text", "onset")
                     if o.get(k) and o.get(k) != "patient-reported symptoms (verbatim)")
    said = mentions(text)
    unclear = [m.as_dict() for m in symptom_language.analyse(text)
               if m.status == "uncertain" or (m.symptom == symptom_language.UNSPECIFIED_TREMOR and m.status == "present")]
    values: dict[str, float | None] = {s: (float(said[s]) if s in said else None) for s in SYMPTOM_NAMES}
    source = {s: "stated_text" for s in said}

    def put(name, value, where):
        if value is not None:
            values[name], source[name] = float(value), where

    put("duration_weeks", duration_weeks(text), "stated_text")
    scores = [v for v in (severity_score(o.get("severity")) for o in symptoms) if v is not None]
    put("severity", max(scores) if scores else None, "reported_severity")
    if re.search(r"\bsudden", normalize(text)):
        put("sudden_onset", 1, "stated_text")
    if state is not None:
        put("age", state.demographics.age, "patient_record")
        put("sleep_hours", state.behavioral_state.sleep_hours_avg_7d, "patient_record")
        meds = state.medication_state.active_medications
        put("on_medication", 1 if meds else None, "patient_record")
        adherence = state.medication_state.adherence_pct_30d
        put("adherence", None if adherence is None else (adherence / 100 if adherence > 1 else adherence),
            "patient_record")
        history = " ".join([*state.comorbidities, *state.disease_state.conditions]).lower()
        for name in HISTORY:
            if any(w in history for w in _HISTORY_WORDS[name]):
                put(f"hx_{name}", 1, "patient_record")
    return {"values": {k: v for k, v in values.items() if v is not None}, "provenance": source,
            "recognised_symptoms": sorted(k for k, v in said.items() if v == 1),
            "denied_symptoms": sorted(k for k, v in said.items() if v == 0),
            "not_mentioned": len(SYMPTOM_NAMES) - len(said),
            "urgent_warning_signs": detect_emergency([text])[1],
            "context_warnings": context_warnings(text),
            "unclear_mentions": unclear,
            "reader_version": symptom_language.VERSION}
