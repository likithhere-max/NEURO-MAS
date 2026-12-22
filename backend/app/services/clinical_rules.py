"""
Deterministic clinical safety rules.

Per spec section 12 ("The LLM must NOT be the final safety authority") and
section 6.11 ("Do NOT make a generative LLM the sole emergency detector"),
every emergency/urgency judgment in NEURO-MAS is made here, with plain
if/else logic over structured fields -- not by asking a model to "decide."

These rules are intentionally simple and clearly not a substitute for
clinical triage protocols; see docs/SIMULATED_VS_REAL.md.
"""
from __future__ import annotations

import re
import unicodedata

from app.core.config import get_settings
from app.services.medication_files import supplied_brands

# Deterministic emergency keyword triggers, one entry per primary condition
# family. Matching is done on normalized (lowercased) observation text.
EMERGENCY_KEYWORDS: dict[str, list[str]] = {
    "epilepsy": [
        "status epilepticus", "seizure not stopping", "seizure over 5 minutes",
        "repeated seizures", "seizure cluster", "not regaining consciousness",
    ],
    "stroke": [
        "face drooping", "facial droop", "face is drooping",
        "arm weakness", "leg weakness",
        "slurred speech", "difficulty speaking", "trouble speaking",
        "cannot speak", "can't speak", "cant speak",
        "sudden vision loss", "trouble seeing", "sudden trouble seeing",
        "worst headache of my life",
        "sudden confusion",
        "one sided weakness", "one-sided weakness",
        "weakness on one side", "weakness on the left side", "weakness on the right side",
        "left side weakness", "right side weakness",
        "left-sided weakness", "right-sided weakness",
        "sudden weakness",
        "sudden numbness", "numbness on one side",
    ],
    "myasthenia_gravis": [
        "trouble breathing", "difficulty breathing", "myasthenic crisis",
        "can't swallow", "cannot swallow",
    ],
    "guillain_barre": [
        "ascending weakness", "weakness spreading upward", "trouble breathing",
        "rapidly worsening weakness",
    ],
    "general": [
        "unresponsive", "not breathing", "loss of consciousness",
        "severe head injury",
    ],
}


# ---------------------------------------------------------------------------
# Text normalisation (audit fix C/H: curly apostrophes, double spaces, hyphens)
# ---------------------------------------------------------------------------
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "´": "'", "`": "'"})
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, unify apostrophes, collapse whitespace. Never raises on None."""
    return _WS.sub(" ", (text or "").translate(_APOSTROPHES).strip().lower())


# ---------------------------------------------------------------------------
# Emergency detection
# ---------------------------------------------------------------------------
# Regex triggers for natural phrasings (added after the audit showed 14/15
# realistic emergency phrasings were missed by literal substring matching).
# Design stance: over-triage is acceptable for a safety net, under-triage is
# not. These patterns are NOT a validated triage protocol (see
# docs/SIMULATED_VS_REAL.md); recall/precision on real patient text is
# unmeasured. Each pattern is tagged with a family label for auditability.
_CANT = r"(?:can't|cant|cannot|can not|couldn't|could not|unable to|not able to|no longer able to)"
_NUM_MIN = r"(?:5|6|7|8|9|\d{2,}|five|six|seven|eight|nine|ten|fifteen|twenty|thirty)"

EMERGENCY_PATTERNS: list[tuple[str, str]] = [
    # --- stroke (FAST + other sudden focal deficits) ---
    ("stroke", r"\b(?:face|facial|mouth|smile|lip)\b[^.;,]{0,25}\b(?:droop\w*|drop(?:ped|ping|s)?|crooked|uneven|sagg\w+|lopsided)\b"),
    ("stroke", r"\b(?:droop\w*|crooked|lopsided)\b[^.;,]{0,15}\b(?:face|mouth|smile)\b"),
    ("stroke", r"\b(?:slurr\w*|slurs|slurred)\b"),
    ("stroke", r"\b(?:speech|words?|talking)\b[^.;,]{0,25}\b(?:slur\w*|garbl\w*|jumbl\w*|mumbl\w*|nonsense|gibberish)\b"),
    ("stroke", _CANT + r"[^.;,]{0,10}\b(?:speak|talk|get (?:my|the) words out|form words|find (?:my|the) words|understand (?:what|words?))\b"),
    ("stroke", r"\b(?:difficulty|trouble|hard(?: to)?|struggling(?: to)?)\s+(?:speaking|talking|speak|talk|finding words|getting words out)\b"),
    ("stroke", _CANT + r"[^.;,]{0,12}\b(?:move|lift|raise|feel|use)\b[^.;,]{0,25}\b(?:arm|leg|hand|foot|face|side|limb)s?\b"),
    ("stroke", r"\b(?:arm|leg|hand|foot|face|side|limb)s?\b[^.;,]{0,20}\b(?:went|gone|is|has gone|feels?|became|suddenly)\s+(?:weak|limp|numb|dead|paraly\w+)\b"),
    ("stroke", r"\b(?:paraly\w+|paresis|hemiplegi\w+)\b"),
    ("stroke", r"\b(?:lost|losing|loss of|lose)\b[^.;,]{0,12}\b(?:vision|sight|eyesight)\b"),
    ("stroke", _CANT + r"\s+see\b[^.;,]{0,20}\b(?:out of|with|in)\s+(?:one|my left|my right|either)\b"),
    ("stroke", r"\b(?:thunderclap|worst (?:headache|pain|head pain))\b"),
    ("stroke", r"\bsudden(?:ly)?\b[^.;,]{0,20}\b(?:confus\w+|weak\w*|numb(?:ness|ed|ing)?|vision|dizz\w+|loss of balance|trouble (?:walking|seeing|speaking))\b"),
    # --- epilepsy ---
    ("epilepsy", r"\bstatus epilepticus\b"),
    ("epilepsy", r"\b(?:seizures?|convulsions?|convulsing)\b[^.;]{0,40}\b" + _NUM_MIN + r"\s*\+?\s*(?:min|mins|minutes)\b"),
    ("epilepsy", r"\b(?:seizures?|convulsions?)\b[^.;]{0,30}\b(?:won't|will not|not|isn't|hasn't|doesn't)\s+(?:stop\w*|ended|end)\b"),
    ("epilepsy", r"\b(?:seizures?|convulsions?)\b[^.;]{0,30}\b(?:back[- ]to[- ]back|in a row|one after (?:the )?another|without (?:waking|regaining)|cluster)\b"),
    ("epilepsy", r"\b(?:repeated|multiple|several|recurrent|cluster of|serial|continuous)\s+(?:seizures?|convulsions?)\b"),
    ("epilepsy", r"\bkeeps? (?:seizing|convulsing)\b"),
    ("epilepsy", r"\bnot (?:regaining|waking|responding|rousable)\b"),
    # --- breathing / neuromuscular crisis (MG, GBS, bulbar) ---
    ("breathing", r"\b" + _CANT + r"[^.;,]{0,8}\bbreath\w*\b"),
    ("breathing", r"\b(?:trouble|difficulty|hard|struggling|labou?red)\b[^.;,]{0,10}\bbreath\w*\b"),
    ("breathing", r"\b(?:short(?:ness)? of breath|breathless\w*|gasping|choking|turning blue|blue lips)\b"),
    ("breathing", r"\b(?:too weak|unable|can't|cannot)\b[^.;,]{0,10}\b(?:to )?(?:cough|swallow|hold (?:my|his|her|their) head up|lift (?:my|his|her|their) head)\b"),
    ("breathing", r"\b" + _CANT + r"\s+swallow\b"),
    ("breathing", r"\bmyasthenic crisis\b"),
    ("gbs", r"\b(?:ascending|rapidly (?:worsening|progressing)|spreading (?:upward|up))\s+weakness\b|\bweakness spreading\b"),
    # --- consciousness / general ---
    ("general", r"\b(?:passed out|blacked out|black out|fainted|collaps\w+|unconscious|unresponsive|not responding|won't wake|will not wake|not waking|can't wake|cannot wake|loss of consciousness|lost consciousness|not breathing|stopped breathing|severe head injury|head trauma)\b"),
]
# Second set (17 December 2026), added after a developer-written list showed plain emergency sentences being missed:
# meningitis signs, "fit" meaning seizure, head injury with warning features, bladder/leg loss, several stroke and
# breathing phrasings, and statements of suicidal intent. These only ADD alerts. NOT clinically reviewed.
_SUDDEN = r"\b(?:sudden(?:ly)?|all of a sudden|out of nowhere)\b"
_NO_DENIAL = r"(?:(?!\b(?:no|not|without)\b)[^.;!?])"          # filler that may not cross a denial
# 22 Dec 2026 (found by an independently written holdout case): "my neck is too stiff to bend" and "can't move my neck"
# were missed. Added "too/really/extremely", "can't/unable to bend|move", and a stated temperature reading.
_STIFF_NECK = (r"\b(?:stiff neck|neck (?:is |has become |feels |was |got )?(?:very |so |too |really |extremely |quite )?"
               r"(?:stiff|rigid)|stiffness (?:in|of) (?:the |my |his |her )?neck|(?:cannot|can't|cant|unable to|can not) "
               r"(?:bend|move|turn) (?:my|his|her|their) neck)\b")
_FEVER = r"\b(?:fever\w*|high temperature|(?:temperature|temp) (?:of |is )?(?:3[89]|4[0-2])(?:\.\d)?)(?![\d])"
_NECK_PAIN_BENDING = r"\bneck (?:aches|hurts|is sore|is painful|pain)\b[^.;,]{0,12}\b(?:when|if|to)\b[^.;,]{0,10}\b(?:bend|move|turn|look down)\b"
_NO_DENIAL_LONG = r"(?:(?!\b(?:no|not|without)\b).){0,220}?"      # may cross sentences, never a denial
_FEVER_LAY = r"(?:" + _FEVER + r"|\bburning up\b)"
_NECK_RIGID = (r"\bneck\b(?:'s)?[^.;,!?]{0,25}?\b(?:won't bend|will not bend|can't bend|cannot bend|won't move|gone rigid|gone stiff|"
               r"very tight|rigid|so stiff)\b")
_LEGS_FAILING = r"\b(?:legs?|knees)\b[^.;,!?]{0,25}\b(?:weak\w*|jelly|given (?:out|way)|gave way|buckl\w*|won't hold)\b"
_A_FIT = r"(?:(?:\b(?:a|the|his|her|my)|'s) fit\b(?! of)|\bfitting\b(?! (?:in|into|room)))"
_LIMB = r"\b(?:arm|leg|hand|foot|face|side)s?\b"
EMERGENCY_PATTERNS += [
    ("meningitis", _FEVER + _NO_DENIAL + r"{0,80}" + _STIFF_NECK),
    ("meningitis", _STIFF_NECK + _NO_DENIAL + r"{0,80}" + _FEVER),
    # 22 Dec 2026 (first retrieval holdout, H058/H060): "purple spots that dont fade", and fever with a neck that hurts to bend.
    ("meningitis", r"\b(?:rash|spots|blotches)\b[^.;,]{0,25}\b(?:does not|doesn't|doesnt|do not|don't|dont|won't|wont|will not|not) fad(?:e|es|ing)\b"),
    ("meningitis", _FEVER + _NO_DENIAL + r"{0,80}" + _NECK_PAIN_BENDING),
    ("meningitis", _NECK_PAIN_BENDING + _NO_DENIAL + r"{0,80}" + _FEVER),
    ("epilepsy", _A_FIT + r"[^.;]{0,40}\b" + _NUM_MIN + r"\s*\+?\s*(?:min|mins|minutes)\b"),
    ("epilepsy", _A_FIT + r"[^.;]{0,30}\b(?:won't|will not|not|isn't|hasn't|doesn't)\s+(?:stop\w*|ended|end)\b"),
    ("epilepsy", r"\bkeeps? having (?:fits|seizures|convulsions)\b|\b(?:fits?|seizures?) (?:one after (?:the )?another|back[- ]to[- ]back)\b"),
    ("epilepsy", r"\bfirst(?: ever| time)?\b[^.;,]{0,8}\b(?:seizure|convulsion|a fit)\b|\b(?:seizure|convulsion|a fit) for the first time\b"),
    ("head_injury", r"\b(?:hit|banged|struck|injured|bumped)\b[^.;]{0,25}\bhead\b" + _NO_DENIAL
                    + r"{0,80}\b(?:vomit\w*|drows\w+|sleepy|confus\w+|seizure|bleed\w*|blacked out|unconscious)\b"),
    # the same head-injury rule with the warning feature said first
    ("head_injury", r"\b(?:vomit\w*|drows\w+|confus\w+|blacked out|unconscious)\b" + _NO_DENIAL + r"{0,40}\b(?:after|since)\b"
                    + _NO_DENIAL + r"{0,30}\b(?:hit|banged|struck|injured|bumped)\b[^.;]{0,25}\bhead\b"),
    ("general", r"\b(?:hard|difficult|impossible) to wake (?:him|her|them)\b|\b(?:drowsy|sleepy)\b[^.;]{0,25}\bhard to wake\b"),
    ("spine", r"\b(?:no|lost|losing)\b[^.;,]{0,12}\b(?:control|feeling|sensation)\b[^.;,]{0,25}\b(?:bladder|bowels?|legs?|below)\b"),
    ("stroke", _LIMB + r"[^.;]{0,30}\b" + _CANT + r" (?:move|lift|feel|use) (?:it|them)\b"),
    ("stroke", r"\b(?:half|one side|left side|right side) of (?:my|his|her|their) (?:body|face)\b[^.;,]{0,25}\b(?:numb(?:ness|ed|ing)?|weak\w*|paraly\w+|droop\w*|stopped working)\b"),
    ("stroke", _LIMB + r"[^.;,]{0,20}\bstopped working\b"),
    ("stroke", _SUDDEN + r"[^.;]{0,30}\b" + _CANT + r"[^.;,]{0,10}\b(?:understand|see|walk|stand|speak|grip|grasp)\b"),
    ("stroke", _SUDDEN + r"[^.;]{0,30}\b(?:double vision|seeing double|heavy|numb(?:ness|ed|ing)?|weak\w*|confus\w+)\b"),
    ("stroke", r"\bheadache\b[^.;]{0,30}\bworst\b[^.;]{0,12}\blife\b|\bmost (?:violent|severe|intense|painful) headache (?:i have|i've|of my)\b"),
    ("stroke", r"\bone eye\b[^.;,]{0,20}\b(?:went|gone) (?:black|dark|blind)\b|\b(?:black|dark|blind)\w*\b[^.;,]{0,12}\bin one eye\b"),
    # 22 Dec 2026 (H038, H037): weakness that climbs from the legs, and a curtain or shutter over the sight of an eye (H050).
    ("gbs", r"\bweak\w*\b[^.;]{0,60}\b(?:moving|spreading|climbing|creeping|going|working its way|travelling) "
            r"(?:up|upwards?|(?:in)?to my (?:arms?|hands?|chest))\b"),
    ("gbs", r"\blegs?\b[^.;]{0,30}\bweak\w*\b[^;]{0,60}\bspreading (?:up|in ?to my (?:arms?|hands?|chest))\b"),
    # 22 Dec 2026 (second retrieval holdout: 7 of 18 stroke, TIA and meningitis descriptions raised no alert). Only ADD alerts.
    ("meningitis", _FEVER_LAY + _NO_DENIAL_LONG + _NECK_RIGID),
    ("meningitis", _NECK_RIGID + _NO_DENIAL_LONG + _FEVER_LAY),
    ("gbs", _LEGS_FAILING + r"[^!?]{0,120}\b(?:arms?|hands?|face)\b[^.;!?]{0,25}\b(?:weak|going|starting|same way|tingl\w*)\b"),
    ("gbs", _LEGS_FAILING + r"[^!?]{0,60}\b(?:moving|spreading|climbing|creeping|going) (?:up|upwards?)\b"),
    ("stroke", r"\bwrong words? (?:comes?|came|keeps? coming|are coming) out\b"),
    ("stroke", _CANT + r" make sense of what\b[^.;]{0,25}\b(?:say\w*|said|telling)\b"),
    ("stroke", r"\b(?:arm|leg|hand)\b[^.;,]{0,20}\b(?:useless|(?:simply |just |suddenly )(?:dropped|gave way|stopped))\b"),
    ("stroke", r"\bhalf of (?:everything|what) i (?:look at|see)\b[^.;,]{0,20}\b(?:missing|gone|black|blank)\b"),
    ("stroke", r"\bside of (?:my|his|her|their) (?:body|face)\b[^.;,]{0,25}\b(?:heavy|numb(?:ness)?|weak\w*|tingl\w*|dead)\b"),
    ("stroke", r"\b(?:curtain|shutter|shade|blind)\b[^.;,]{0,25}\b(?:over|across|down)\b[^.;,]{0,15}\b(?:eye|eyes|vision|sight)\b"),
    ("breathing", r"\b" + _CANT + r" catch (?:my|his|her|their) breath\b"),
    ("breathing", r"\bbreathing (?:is|has become|is getting) (?:very )?(?:hard|difficult|laboured|labored)\b"),
    ("breathing", r"\bswallow(?:ing)?\b[^.;,]{0,20}\bimpossible\b"),
    # "die" only after "want": "am I going to die?" is a question about an illness, not a statement of intent.
    ("self_harm", r"\b(?:want|wants|going|planning) to (?:end (?:my|his|her|their) (?:own )?life|kill (?:myself|himself|herself|themselves))\b|\bwants? to die\b"),
    # "don't want to live" only when the sentence stops there, or says "any more": "... to live in this flat" is not it.
    ("self_harm", r"\b(?:don't|dont|do not|no longer) want(?:s)? to (?:be alive\b|live(?: any ?more\b|(?=\s*(?:$|[.;,!?]))))|\b(?:doesn't|does not) want to (?:be alive\b|live(?: any ?more\b|(?=\s*(?:$|[.;,!?]))))"),
    ("self_harm", r"\b(?:thinking (?:about|of)|thoughts of) (?:suicide|killing myself|ending my life|ending it all)\b|\bsuicidal\b"),
]
_COMPILED_PATTERNS = [(fam, re.compile(pat)) for fam, pat in EMERGENCY_PATTERNS]

# Narrow, explicit negation cues that must appear shortly BEFORE the match in
# the SAME clause. Deliberately minimal: a missed negation costs a false alarm,
# a wrongly-applied negation costs a missed emergency.
_NEGATION_CUE = re.compile(
    r"(?:\bno\b|\bnot\b|\bnone\b|\bnever\b|\bwithout\b|\bdenies\b|\bdenied\b|\bdeny\b|\bnegative for\b|"
    r"\bfree of\b|\bno history of\b|\bno signs? of\b|\bno evidence of\b|\brules? out\b|\bno complaints? of\b)"
    r"[\w\s'/-]{0,25}$"
)
# "and my ...", "because ...", "yet ..." start a new statement, so a "no" or "not" before them does not apply after.
# "and slurred speech" does not: in "no drooping and slurred speech" both are denied.
_CLAUSE_SPLIT = re.compile(r"[.;,\n!?]|\bbut\b|\bhowever\b|\balthough\b|\byet\b|\bbecause\b"
                           r"|\band\b(?=\s+(?:now|then|suddenly|i|i'm|my|his|her|he|she|they)\b)")
# Words that contain "no", "not" or "without" and deny nothing about the symptom that follows.
_NOT_A_DENIAL = re.compile(r"\b(?:no idea|no clue|not sure|not certain|no (?:apparent |obvious )?reason|nobody|no[- ]?one\b(?![- ]sided)"
                           r"|(?:without (?:any )?|with no )warning\b(?! signs?)|not a joke|no joke|not only)\b")
# "never ... until now", "never ... like this": it is happening for the first time.
_FIRST_TIME = re.compile(r"\b(?:until (?:now|today|this)|before (?:now|today)|like this)\b")


def _is_negated(text: str, start: int) -> bool:
    clause_start = max((m.end() for m in _CLAUSE_SPLIT.finditer(text[:start])), default=0)
    prefix = _NOT_A_DENIAL.sub(" ", text[clause_start:start])
    if _FIRST_TIME.search(_CLAUSE_SPLIT.split(text[start:])[0]):
        prefix = prefix.replace("never", " ")
    return bool(_NEGATION_CUE.search(prefix))


def detect_emergency_detailed(observation_texts: list[str]) -> dict:
    """Deterministic emergency scan with auditable output.

    Returns {"is_emergency", "matched" (list of matched surface strings),
    "families" (sorted unique), "negated" (matches suppressed by an explicit
    negation cue -- reported, never silently dropped)}.
    """
    matched: list[str] = []
    families: set[str] = set()
    negated: list[str] = []
    for raw in observation_texts or []:
        text = normalize(raw if isinstance(raw, str) else str(raw))
        if not text:
            continue
        for fam, rx in _COMPILED_PATTERNS:
            for m in rx.finditer(text):
                surface = m.group(0).strip()
                if _is_negated(text, m.start()):
                    negated.append(surface)
                else:
                    matched.append(surface)
                    families.add(fam)
        # Legacy literal phrases (kept so no previously-detected phrase regresses).
        for fam, phrases in EMERGENCY_KEYWORDS.items():
            for phrase in phrases:
                idx = text.find(phrase)
                while idx != -1:
                    if _is_negated(text, idx):
                        negated.append(phrase)
                    else:
                        matched.append(phrase)
                        families.add(fam)
                    idx = text.find(phrase, idx + 1)
    seen: set[str] = set()
    uniq = [m for m in matched if not (m in seen or seen.add(m))]
    return {"is_emergency": bool(uniq), "matched": uniq, "families": sorted(families), "negated": negated}


def detect_emergency(observation_texts: list[str]) -> tuple[bool, list[str]]:
    """Back-compatible wrapper: (is_emergency, matched_phrases)."""
    d = detect_emergency_detailed(observation_texts)
    return d["is_emergency"], d["matched"]


# ---------------------------------------------------------------------------
# Drug-name normalisation (brand -> generic, combination splitting, classes)
# ---------------------------------------------------------------------------
# Name normalisation only -- it adds NO new clinical interaction content.
BRAND_TO_GENERIC: dict[str, str] = {
    "sinemet": "levodopa", "madopar": "levodopa", "stalevo": "levodopa", "rytary": "levodopa",
    "duopa": "levodopa", "carbidopa-levodopa": "levodopa", "l-dopa": "levodopa",
    "haldol": "haloperidol", "risperdal": "risperidone",
    "depakote": "valproate", "depakene": "valproate", "epilim": "valproate", "divalproex": "valproate",
    "valproic acid": "valproate", "valproate sodium": "valproate", "sodium valproate": "valproate",
    "lamictal": "lamotrigine", "tegretol": "carbamazepine", "carbatrol": "carbamazepine",
    "coumadin": "warfarin", "jantoven": "warfarin", "mestinon": "pyridostigmine",
    "keppra": "levetiracetam", "amoxil": "amoxicillin", "augmentin": "amoxicillin",
    # Common Indian brand names (verify against the strip: brands and combinations change).
    "syndopa": "levodopa", "tidomet": "levodopa", "eptoin": "phenytoin", "valparin": "valproate",
    "encorate": "valproate", "levipil": "levetiracetam", "tegrital": "carbamazepine", "zeptol": "carbamazepine",
    "lamitor": "lamotrigine", "pacitane": "trihexyphenidyl", "frisium": "clobazam", "lonazep": "clonazepam",
    "dolo": "paracetamol", "crocin": "paracetamol", "calpol": "paracetamol", "ecosprin": "aspirin",
    "gabapin": "gabapentin", "oxetol": "oxcarbazepine", "serenace": "haloperidol", "perinorm": "metoclopramide",
    "distinon": "pyridostigmine", "gravitor": "pyridostigmine", "sizodon": "risperidone", "suminat": "sumatriptan",
    "ciplox": "ciprofloxacin", "cifran": "ciprofloxacin",
}
DRUG_CLASS_MEMBERS: dict[str, set[str]] = {
    "aminoglycoside": {"gentamicin", "tobramycin", "amikacin", "streptomycin", "neomycin", "kanamycin", "plazomicin"},
    "penicillin": {"penicillin", "amoxicillin", "ampicillin", "piperacillin", "flucloxacillin", "oxacillin", "nafcillin", "dicloxacillin"},
}
_SALT_OR_FORM = re.compile(
    r"\b(?:hydrochloride|hcl|sodium|potassium|sulfate|sulphate|tartrate|mesylate|maleate|er|xr|cr|sr|la|dr|odt|"
    r"bisulfate|bisulphate|besylate|besilate|oxalate|succinate|fumarate|phosphate|"
    r"chrono|retard|mr|xl|od|tablets?|capsules?|injection|oral|iv|im)\b|\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|units?)\b|\b\d+(?:\.\d+)?\b")
# 2026-12-22: "(" and ")" also split, so "Depakote (valproate)" maps to valproate (it previously matched nothing, and
# its interactions were silently not checked).
_SPLIT_COMBO = re.compile(r"\s*(?:/|\+|,|;|\band\b|&|\(|\)|\[|\])\s*")


def fold_accents(text: str) -> str:
    """Remove Latin diacritics (U+0300-U+036F) so 'L\u00e9vodopa' matches 'levodopa'. Other scripts are left untouched."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text or "") if not 0x300 <= ord(ch) <= 0x36F)


def canonical_drug_names(name: str) -> set[str]:
    """All generic names and drug classes a free-text drug string maps to."""
    base = normalize(fold_accents(name))
    out: set[str] = set()
    if not base:
        return out
    candidates = {base}
    candidates.update(p for p in _SPLIT_COMBO.split(base) if p)
    for cand in list(candidates):
        stripped = _WS.sub(" ", _SALT_OR_FORM.sub(" ", cand)).strip(" -_")
        if stripped:
            candidates.add(stripped)
    extra = supplied_brands(get_settings().medication_names_path)
    for cand in candidates:
        for variant in {cand, cand.replace("_", " "), cand.replace(" ", "-")}:
            gen = BRAND_TO_GENERIC.get(variant, variant)
            out.add(gen)
            out |= extra.get(variant, frozenset())      # a combination brand names every ingredient
    for cls, members in DRUG_CLASS_MEMBERS.items():
        if out & members:
            out.add(cls)
    return {o for o in out if o}


# A small, deliberately conservative, curated interaction/contraindication
# table. This is NOT an exhaustive drug interaction database -- it exists to
# demonstrate the *architecture* of deterministic medication safety checking,
# not to replace a real drug interaction service. See docs/SIMULATED_VS_REAL.md.
KNOWN_INTERACTIONS: list[dict] = [
    {
        "drug_a": "levodopa",
        "drug_b": "haloperidol",
        "severity": "high",
        "description": "Typical antipsychotics (e.g. haloperidol) are dopamine "
                        "antagonists and can worsen parkinsonian symptoms / "
                        "counteract levodopa's effect.",
        "source": "General pharmacology principle - clinician verification required",
    },
    {
        "drug_a": "levodopa",
        "drug_b": "risperidone",
        "severity": "medium",
        "description": "Antipsychotics with dopamine-antagonist activity may "
                        "reduce levodopa efficacy and worsen motor symptoms.",
        "source": "General pharmacology principle - clinician verification required",
    },
    {
        "drug_a": "valproate",
        "drug_b": "lamotrigine",
        "severity": "high",
        "description": "Valproate inhibits lamotrigine metabolism, substantially "
                        "raising lamotrigine levels and rash/toxicity risk; "
                        "requires dose adjustment per guideline.",
        "source": "General pharmacology principle - clinician verification required",
    },
    {
        "drug_a": "carbamazepine",
        "drug_b": "warfarin",
        "severity": "medium",
        "description": "Carbamazepine is a strong hepatic enzyme inducer and can "
                        "reduce warfarin's anticoagulant effect.",
        "source": "General pharmacology principle - clinician verification required",
    },
    {
        "drug_a": "pyridostigmine",
        "drug_b": "aminoglycoside",
        "severity": "high",
        "description": "Aminoglycoside antibiotics can worsen neuromuscular "
                        "transmission and precipitate myasthenic crisis.",
        "source": "General pharmacology principle - clinician verification required",
    },
]


def covered_drug_terms() -> set[str]:
    """Every drug/class term that appears in at least one interaction rule."""
    return {r["drug_a"] for r in KNOWN_INTERACTIONS} | {r["drug_b"] for r in KNOWN_INTERACTIONS}


def check_interactions(active_drug_names: list[str]) -> list[dict]:
    canon: set[str] = set()
    for n in active_drug_names or []:
        canon |= canonical_drug_names(n)
    return [rule for rule in KNOWN_INTERACTIONS if rule["drug_a"] in canon and rule["drug_b"] in canon]


def unassessed_medications(active_drug_names: list[str]) -> list[str]:
    """Medications that match NO term in the curated rule table -- i.e. the
    interaction check cannot say anything about them. Reported so that an
    empty interaction list is never mistaken for 'checked and safe'."""
    covered = covered_drug_terms()
    return [n for n in (active_drug_names or []) if n and not (canonical_drug_names(n) & covered)]


def check_allergy_conflicts(active_drug_names: list[str], allergies: list[str]) -> list[dict]:
    conflicts = []
    allergy_canon: dict[str, set[str]] = {a: canonical_drug_names(a) for a in (allergies or []) if a}
    for drug in active_drug_names or []:
        dcanon = canonical_drug_names(drug)
        # Allergy matching is intentionally looser than interaction matching
        # (a missed allergy is worse than a false alarm): also match on any
        # whole word of the drug string, e.g. "Penicillin V" -> "penicillin".
        for tok in re.findall(r"[a-z][a-z-]{4,}", normalize(drug)):
            dcanon |= canonical_drug_names(tok)
        for allergen, acanon in allergy_canon.items():
            shared = dcanon & acanon
            if shared:
                conflicts.append({
                    "drug": drug,
                    "allergen": allergen,
                    "matched_on": sorted(shared),
                    "severity": "high",
                    "description": f"Patient has a documented allergy to {allergen}; {drug} matches on {sorted(shared)}.",
                })
                break
    return conflicts
