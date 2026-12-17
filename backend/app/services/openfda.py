"""
openFDA drug-label source for the interaction checker. Looks up each drug's official label and reports an
interaction only when one label's "Drug Interactions" text names the other drug. It is NOT exhaustive: a label may
name a drug class instead of a drug, and brands sold only outside the US are not found. Only drug names are sent.
Off unless OPENFDA_ENABLED=true.
"""
from __future__ import annotations

import re
from typing import Callable

import httpx

from app.services.clinical_rules import BRAND_TO_GENERIC
from app.services.ddi import DDISource, normalize_name
from app.services.medication_checks import THERAPY_CLASSES

API = "https://api.fda.gov/drug/label.json"
_STRENGTH = re.compile(r"\b\d+(?:\s\d+)?\s*(?:mg|mcg|g|ml|iu|units?)\b|\b(?:tablets?|capsules?|syrup|injection|er|xr|sr|cr)\b|\b\d+\b")


def ingredient(name: str) -> str:
    """'Levodopa 100 mg tablet' -> 'levodopa'."""
    bare = " ".join(_STRENGTH.sub(" ", normalize_name(name)).split())
    return BRAND_TO_GENERIC.get(bare, bare)      # "Syndopa 110" is looked up as levodopa


def _fetch(drug: str) -> dict | None:
    q = " ".join(f'openfda.{f}:"{drug}"' for f in ("generic_name", "substance_name", "brand_name"))
    r = httpx.get(API, params={"search": q, "limit": 5}, timeout=5.0)
    if r.status_code == 404:           # openFDA's answer for "no label matches"
        return None
    r.raise_for_status()
    labels = r.json()["results"]
    with_text = [x for x in labels if x.get("drug_interactions")]
    return (with_text or labels)[0]


# How labels name a whole class. Only used when the label does not name the drug itself.
CLASS_PHRASES = {
    "MAO-B inhibitor": r"MAO(?:-B)? inhibitors?|MAOIs?|monoamine oxidase(?:\s\(MAO\))? inhibitors?",
    "SSRI antidepressant": r"SSRIs?|selective serotonin reuptake inhibitors?",
    "antipsychotic": r"antipsychotics?|neuroleptics?|dopamine antagonists?",
    "benzodiazepine": r"benzodiazepines?",
    "NSAID": r"NSAIDs?|nonsteroidal anti-inflammatory drugs?",
    "triptan": r"triptans?",
}
_SECTIONS = (("contraindications", "contraindications"), ("boxed_warning", "boxed warning"),
             ("drug_interactions", "drug interactions"))


def _mention(label: dict, term: str) -> tuple[str, str] | None:
    """(section name, sentence) for the first sentence matching `term`, most serious section first."""
    pattern = re.compile(rf"\b(?:{term})\b", re.I)
    for key, title in _SECTIONS:
        for sentence in re.split(r"(?<=[.;])\s+", " ".join(label.get(key) or [])):
            if pattern.search(sentence):
                return title, sentence.strip()[:300]
    return None


class OpenFDALabelSource(DDISource):
    source_id = "openfda_drug_label"
    version = "live"
    exhaustive_pairs = False

    def __init__(self, fetch: Callable[[str], dict | None] = _fetch):
        self._fetch = fetch
        self._cache: dict[str, dict | None] = {}

    def _label(self, drug: str) -> dict | None:
        key = ingredient(drug)
        if not key:
            return None
        if key not in self._cache:      # failures raise and are not cached
            self._cache[key] = self._fetch(key)
        return self._cache[key]

    def recognizes(self, drug: str) -> bool:
        return self._label(drug) is not None

    def lookup(self, a: str, b: str):
        pairs = [(ingredient(x), ingredient(y)) for x, y in ((a, b), (b, a))]
        labels = {one: self._label(one) or {} for one, other in pairs if one and other}

        def ref(one):
            return f"https://api.fda.gov/drug/label.json?search=set_id:%22{labels[one].get('set_id', '')}%22"

        for one, other in pairs:                                   # 1) the other drug is named
            found = one in labels and _mention(labels[one], re.escape(other))
            if found:
                title, sentence = found
                serious = title == "contraindications" and not re.search(r"hypersensitiv|allerg", sentence, re.I)
                return ("contraindicated" if serious else "unknown",
                        f"The FDA label for {one} mentions {other} under {title}"
                        f"{'' if serious else ' (severity not graded by the label)'}: \"{sentence}\"", ref(one))
        for one, other in pairs:                                   # 2) only the other drug's class is named
            for cls, members in THERAPY_CLASSES.items():
                if other in members and one in labels and cls in CLASS_PHRASES:
                    found = _mention(labels[one], CLASS_PHRASES[cls])
                    if found:
                        return ("unknown",
                                f"The FDA label for {one} mentions the class '{cls}' (which includes {other}) under "
                                f"{found[0]}; check whether it applies: \"{found[1]}\"", ref(one))
        return None
