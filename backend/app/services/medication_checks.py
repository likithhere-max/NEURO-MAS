"""
Duplicate-therapy and drug-versus-condition checks. Deterministic; no model.

Both lists are deliberately SHORT. No finding never means a medicine is safe. Each condition rule names the openFDA
label (set_id) whose text was read on 2026-12-12 to support it; a clinician must still verify it applies.
"""
from __future__ import annotations

import difflib
import itertools
import re

from app.services.clinical_rules import BRAND_TO_GENERIC, DRUG_CLASS_MEMBERS, canonical_drug_names, normalize

# Classes where two different members at once deserve a review. Anti-seizure medicines are left out on purpose:
# combining them is routine.
THERAPY_CLASSES: dict[str, set[str]] = {
    "antipsychotic": {"haloperidol", "risperidone", "olanzapine", "quetiapine", "clozapine", "aripiprazole"},
    "benzodiazepine": {"clonazepam", "clobazam", "diazepam", "lorazepam", "alprazolam", "midazolam"},
    "dopamine agonist": {"pramipexole", "ropinirole", "rotigotine"},
    "MAO-B inhibitor": {"selegiline", "rasagiline", "safinamide"},
    "SSRI antidepressant": {"fluoxetine", "sertraline", "paroxetine", "citalopram", "escitalopram", "fluvoxamine"},
    "NSAID": {"ibuprofen", "naproxen", "diclofenac", "aspirin", "ketorolac", "indomethacin"},
    "triptan": {"sumatriptan", "rizatriptan", "zolmitriptan", "naratriptan"},
    "cholinesterase inhibitor": {"donepezil", "rivastigmine", "galantamine"},
}
_NOT_AN_INGREDIENT = {"chloride", "citrate", "carbonate", "acid", "vitamin", "extended release"} | set(DRUG_CLASS_MEMBERS)


def ingredients(name: str) -> set[str]:
    return {c for c in canonical_drug_names(name)
            if re.fullmatch(r"[a-z][a-z \-]{2,}", c) and c not in _NOT_AN_INGREDIENT}


def check_duplicates(names: list[str]) -> list[dict]:
    """Same medicine entered twice (also under a brand name), or two medicines of one class."""
    out = []
    for a, b in itertools.combinations([n for n in names or [] if n], 2):
        ia, ib = ingredients(a), ingredients(b)
        if normalize(a) == normalize(b) or ia & ib:
            out.append({"type": "same_ingredient", "drug_a": a, "drug_b": b, "severity": "high",
                        "description": f"{a} and {b} appear to contain the same medicine "
                                       f"({', '.join(sorted(ia & ib)) or normalize(a)}). Check for a double entry or double dose."})
            continue
        for cls, members in THERAPY_CLASSES.items():
            if ia & members and ib & members:
                out.append({"type": "same_class", "drug_a": a, "drug_b": b, "severity": "medium",
                            "description": f"{a} and {b} are both of the class '{cls}'. This can be intentional; please review."})
    return out


_ALLERGY_CLASS_WORDS = {cls.lower().replace(" antidepressant", ""): members for cls, members in THERAPY_CLASSES.items()}


def check_class_allergies(names: list[str], allergies: list[str], already: set[str] = frozenset()) -> list[dict]:
    """An allergy written as a class ("NSAIDs", "benzodiazepines") against a medicine of that class."""
    out = []
    for drug in names or []:
        if drug in already:
            continue
        for allergy in allergies or []:
            text = normalize(allergy)
            hit = next((c for c, members in _ALLERGY_CLASS_WORDS.items()
                        if re.search(rf"\b{re.escape(c.lower())}s?\b", text) and ingredients(drug) & members), None)
            if hit:
                out.append({"drug": drug, "allergen": allergy, "matched_on": [hit], "severity": "high",
                            "description": f"Patient has a documented allergy to {allergy}; {drug} belongs to that class."})
                break
    return out


def known_names() -> set[str]:
    names = set(BRAND_TO_GENERIC) | set(BRAND_TO_GENERIC.values())
    names |= {r["drug"] for r in CONDITION_RULES}
    for members in [*THERAPY_CLASSES.values(), *DRUG_CLASS_MEMBERS.values()]:
        names |= members
    return names


def spelling_suggestions(names: list[str]) -> dict[str, str]:
    """A likely misspelling of a known medicine. Only suggested to a person; never substituted."""
    known = known_names()
    out = {}
    for name in names or []:
        word = next((w for w in re.findall(r"[a-z]{5,}", normalize(name))), None)
        if word and word not in known and not ingredients(name) & known:
            close = difflib.get_close_matches(word, sorted(known), n=1, cutoff=0.85)
            if close:
                out[name] = close[0]
    return out


_ASTHMA = r"\basthma"
_PARKINSON = r"parkinson"
_SEIZURE = r"epilep|seizure"
_MYASTHENIA = r"myasthen"
_STROKE = r"stroke|transient isch|\btia\b|cerebrovascular"


def _rule(drug, condition, level, says, set_id):
    return {"drug": drug, "condition": condition, "level": level, "says": says, "label_set_id": set_id}


CONDITION_RULES: tuple[dict, ...] = (
    _rule("haloperidol", _PARKINSON, "contraindicated", "contraindicated in Parkinson's disease", "00bb61c8-db35-4c04-9ef7-47d447d2496b"),
    _rule("metoclopramide", _SEIZURE, "contraindicated", "should not be used in epilepsy", "0034a97a-fb05-418a-a234-de278907cd2a"),
    _rule("metoclopramide", _PARKINSON, "caution", "may worsen Parkinson's disease; use cautiously, if at all", "0034a97a-fb05-418a-a234-de278907cd2a"),
    _rule("bupropion", _SEIZURE, "contraindicated", "contraindicated in seizure disorder", "004d8121-59d4-46c4-acb8-b2dd097bf556"),
    _rule("dalfampridine", _SEIZURE, "contraindicated", "contraindicated with a history of seizure", "1134ac0f-59c1-a20b-e063-6294a90affcc"),
    _rule("tramadol", _SEIZURE, "warning", "carries a seizure risk", "004de5a4-80f8-4040-a6ea-be5e99352a36"),
    _rule("levofloxacin", _MYASTHENIA, "boxed_warning", "boxed warning: can worsen myasthenia gravis", "05d179f5-b200-8597-e063-6394a90a10cc"),
    _rule("ciprofloxacin", _MYASTHENIA, "boxed_warning", "boxed warning: can worsen myasthenia gravis", "0c355077-7361-41d0-9e82-eb31beaf5daa"),
    _rule("moxifloxacin", _MYASTHENIA, "boxed_warning", "boxed warning: can worsen myasthenia gravis", "02c29e8e-8346-4e28-b7fc-2f4cb61ad37d"),
    _rule("sumatriptan", _STROKE, "contraindicated", "contraindicated with a history of stroke or TIA", "0e8b65f7-9d3b-42f2-8d7e-69b143365980"),
    _rule("rizatriptan", _STROKE, "contraindicated", "contraindicated with a history of stroke or TIA", "007b4644-e0e7-4863-9ae3-fe09676b3f5f"),
    _rule("zolmitriptan", _STROKE, "contraindicated", "contraindicated with a history of stroke or TIA", "05a40502-149d-41bd-966e-771e937a955b"),
    _rule("fingolimod", _STROKE, "contraindicated", "contraindicated if a stroke or TIA happened in the last 6 months", "0f638feb-6986-41e4-8f9c-2e6b84a5bb44"),
    _rule("propranolol", _ASTHMA, "contraindicated", "contraindicated in bronchial asthma", "013a485a-4227-46ae-b19f-c550302fcb96"),
)


def check_condition_conflicts(names: list[str], conditions: list[str]) -> list[dict]:
    out = []
    for drug in names or []:
        have = ingredients(drug)
        for r in CONDITION_RULES:
            if r["drug"] not in have:
                continue
            hit = next((c for c in conditions or [] if re.search(r["condition"], normalize(c))), None)
            if hit:
                out.append({"drug": drug, "condition": hit, "level": r["level"],
                            "severity": "medium" if r["level"] in ("caution", "warning") else "high",
                            "description": f"FDA label for {r['drug']}: {r['says']}. Recorded condition: {hit}.",
                            "reference": f"https://api.fda.gov/drug/label.json?search=set_id:%22{r['label_set_id']}%22"})
    return out
