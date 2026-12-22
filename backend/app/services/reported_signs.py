"""What the patient's own words (and the optional quick check) say about the inputs the risk rules look for.

Answers one question per input: reported, denied, or not mentioned. Deterministic. It reads the same clause statuses as the
rest of the app, so "my sister has fits", "I used to shake" and "no seizures" are not current symptoms."""
from __future__ import annotations

import re

from app.services import clinical_text, symptom_language

VERBATIM_NAMES = ("patient-reported symptoms (verbatim)", "patient answers to guided questions")
_CONCEPTS = {
    "walking": ("walking_difficulty", "balance_problem", "falls"),
    "shaking": ("rest_tremor", "action_tremor", "unspecified_tremor"),
}
_SEIZURE = re.compile(r"\b(?:seizures?|convulsions?|(?:a|the|my|any|no|having|had|get|more) fits?\b(?! (?:in|into|of|for))|fits,|fits or|(?:or|and) fits\b|"
                      r"black(?:ed|ing)? ?outs?|epileptic|jerking episodes?)\b|"
                      r"\bepisodes?\b[^.;!?]{0,40}\b(?:body|whole body) (?:\w+ )?(?:shakes?|jerks?|stiffens?)\b", re.IGNORECASE)
_FINE = {
    "walking": re.compile(r"\b(?:walk\w*|balance|gait)\b[^.;,!?]{0,20}\b(?:fine|normal(?:ly)?|ok(?:ay)?|unchanged|as (?:before|usual)|good)\b|"
                          r"\bno (?:trouble|problems?|difficulty|change\w*) (?:with |in )?(?:my )?(?:walking|balance)\b|\bno falls\b|"
                          r"\b(?:not|never|haven't) fallen\b", re.IGNORECASE),
    "shaking": re.compile(r"\bno (?:shak\w+|tremors?|trembling)\b|\b(?:do not|don't|not) (?:shake|tremble|shaking)\b|\bhands? (?:are|is) steady\b", re.IGNORECASE),
}
_SEVERE = re.compile(r"\b(?:severe(?:ly)?|unbearable|excruciating|agonising|agonizing|worst)\b", re.IGNORECASE)
_NOT_MINE = ("denied", "past", "hypothetical", "other")


def read(text: str, quick_check: dict | None = None) -> dict:
    """{"walking"|"shaking"|"seizures": "reported"|"denied"|None, "trend": "worsening"|"improving"|"stable"|None,
        "words": {input: the patient's words}, "contradictions": [...]}"""
    out: dict = {"walking": None, "shaking": None, "seizures": None, "trend": None, "severe": None, "words": {}, "contradictions": []}
    clause_list = clinical_text.clauses(text or "")
    for name, concepts in _CONCEPTS.items():
        said = {}
        for c in clause_list:
            for k in concepts:
                if k in c.statuses:
                    said.setdefault(c.statuses[k], c.text)
        if "present" in said:
            out[name], out["words"][name] = "reported", said["present"]
        elif "denied" in said:
            out[name], out["words"][name] = "denied", said["denied"]
        elif m := _FINE[name].search(text or ""):
            out[name], out["words"][name] = "denied", m.group(0)
    for c in clause_list:
        m = _SEIZURE.search(c.text)
        if not m:
            continue
        before = c.text[:m.start()]
        denied = c.status == "denied" or bool(re.search(r"\b(?:no|not|never|without|haven't|hasn't|don't|didn't|denies)\b[^.;!?]{0,60}$", before, re.I)) \
            and not re.search(r"\b(?:stopped|stop|controlled)\b", c.text, re.I)
        if denied:
            out["seizures"] = out["seizures"] or "denied"
        elif c.status not in _NOT_MINE:
            out["seizures"], out["words"]["seizures"] = "reported", c.text
            break
        out["words"].setdefault("seizures", c.text)
    out["severe"] = next((c.text for c in clause_list if c.status == "present" and (m := _SEVERE.search(c.text))
                          and not re.search(r"\b(?:no|not|never|isn't|less|without)\b[^.;,!?]{0,15}$", c.text[:m.start()], re.I)), None)
    course = [clinical_text.progression(c.text) for c in clause_list if c.status not in _NOT_MINE]
    course = [x for x in course if x]
    if course:
        # worse in any current statement wins: "my memory is worse, my headache is better" is not reassurance
        out["trend"] = "worsening" if "worsening" in course else "improving" if "improving" in course else "stable"
        out["words"]["trend"] = next(c.text for c in clause_list if clinical_text.progression(c.text) == out["trend"] and c.status not in _NOT_MINE)
        if "worsening" in course and "improving" in course:
            out["contradictions"].append("The description says some things are getting worse and others better. The worse one counts.")
    labels = {"walking": "walking or balance", "shaking": "shaking", "fits": "fits or seizures"}
    for q, answer in (quick_check or {}).items():
        key = {"fits": "seizures", "worse": "trend"}.get(q, q)
        if key not in out or answer not in ("yes", "no"):
            continue
        if key == "trend":
            if answer == "yes":
                if out["trend"] in ("improving", "stable"):
                    out["contradictions"].append("The quick check says it is getting worse, the description does not. Getting worse counts.")
                out["trend"] = "worsening"
            elif out["trend"] == "worsening":
                out["contradictions"].append("The description says it is getting worse, the quick check says no. Getting worse counts.")
            else:
                out["trend"] = out["trend"] or "stable"
            continue
        said = "reported" if answer == "yes" else "denied"
        if out[key] and out[key] != said:
            out["contradictions"].append(f"The description and the quick check disagree about {labels.get(q, q)}. The reported sign counts.")
        out[key] = "reported" if "reported" in (out[key], said) else said
        out["words"].setdefault(key, f"quick check: {answer}")
    return out
