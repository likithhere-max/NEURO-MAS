"""
Deterministic reading of a patient's own words (2026-12-22 audit, findings F1, F2, F10): which clauses describe a CURRENT
symptom, and which carry laterality, body location, timing or progression.

Nothing here calls a model or the network, so it works for every patient, including those who have not agreed to
external AI processing, and it never delays the emergency rules. It is deliberately conservative: it only says what the
words literally contain. It does not interpret symptoms.

Reused, not re-invented: clause status comes from app.services.symptom_language (the reader evaluated on the sealed
synthetic sets), and the negation cues from app.services.clinical_rules.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services import symptom_language

# Clause boundaries: sentence ends, semicolons and contrast words. Commas are NOT boundaries ("my right hand, mostly at rest").
_CLAUSE = re.compile(r"(?<=[.!?;\n])\s*|\s+(?=(?:but|however|although|though|whereas|except that)\b)", re.IGNORECASE)
_LEADING_DENIAL = re.compile(r"^\s*(?:(?:and|also|but|however|although|though)\s+)?(?:i\s+)?(?:have never|i've never|i’ve never|"
                             r"no(?! (?:strength|feeling|sensation|energy|power|control|movement|balance|appetite|grip|reflex\w*)\b)|"
                             r"not(?! (?:able|sleeping|feeling|seeing|hearing|breathing|walking|moving|myself|well|right|steady|sure)\b)|"
                             r"never(?!\b[^.,;]*\b(?:like this|such|this bad|so bad)\b)|without|"
                             r"none|deny|denies|denied|do not have|don't have|have not had|haven't had|did not have|do not take|don't take|"
                             r"am not taking|i'm not taking|not taking|never take|never taken|"
                             r"didn't have)\b", re.IGNORECASE)

_THIRD_PARTY = re.compile(r"^\s*(?:(?:and|but|also)\s+)?(?:(?:my|his|her|our|their)\s+|(?=(?:mum|mom|dad|mother|father|"
                          r"grand\w+|uncle|aunt\w*|husband|wife)\b))(?:mother|mom|mum|father|dad|sister|"
                          r"brother|son|daughter|wife|husband|partner|aunt|uncle|grandmother|grandfather|grandma|grandpa|"
                          r"cousin|friend|neighbou?r|colleague|child|kid|baby|niece|nephew|parents?)\b(?:(?:'s|’s)\s+(?:\w+\s+){0,2}?(?:face|mouth|smile|"
                          r"speech|arms?|legs?|hands?|feet|foot|eyes?|eyelids?|head|memory|voice|vision|walking)\b|\s+(?!(?:says?|said|noticed|has noticed|have noticed|thinks?|thought|tells?|told|"
                          r"saw|sees|has seen|reckons|commented|pointed)\b)[a-z']+)", re.IGNORECASE)
_NEVER_SINCE = re.compile(r"\b(?:never|none|not|nothing) (?:\w+ )?since\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|me|myself)\b|\bmy (?:own|hand|arm|leg|head|face|eye|foot|feet|neck|back)\b|"
                           r"\bmy\b.+\bmy\b", re.IGNORECASE)      # "my wife can't understand my speech": the second "my" is the patient
# "My face isn't drooping." Only verbs that name a symptom: "my arm isn't moving" and "my eye isn't closing" are complaints.
_NOT_HAPPENING = re.compile(r"^\s*(?:and |but )?(?:my|the)\s+(?:\w+\s+){1,3}(?:isn['\u2019]?t|is not|aren['\u2019]?t|are not|does(?:n['\u2019]?t| not)|do(?:n['\u2019]?t| not))\s+"
                            r"(?:droop|shak|shake|twitch|swell|hurt|ach|ache|burn|tingl|tingle|throb|bleed|jerk|slurr|slur|spin)(?:ing|en)?\b", re.IGNORECASE)
LATERALITY = re.compile(r"\b(?P<both>both (?:sides|hands|arms|legs|feet|eyes)|bilateral(?:ly)?|on both sides)\b|"
                        r"\b(?P<left>left)\b(?!\s+(?:the|a|an|it|on|off|open|out|behind|over|home|work|my (?!(?:hand|arm|leg|foot|eye|side|face)\b)\w+|running|alone|with|untreated)\b)|"
                        # "the right words", "the right way": correct, not a side (seen live on 22 Dec 2026)
                        r"\b(?P<right>right)(?!\s+(?:now|away|after|before|then|words?|way|ways|thing|things|time|times|place|places|answer|answers|"
                        r"name|names|order|direction|order|steps?|one|ones|person|word|decision|medicines?|dose|doctor)\b)\b|"
                        r"\b(?P<one>one side|one-sided|on one side|half of my (?:face|body))\b", re.IGNORECASE)
BODY_PART = re.compile(r"\b(?:face|eye|eyes|eyelid|eyelids|mouth|lip|jaw|cheek|tongue|throat|neck|head|forehead|temple|"
                       r"shoulder|arm|arms|elbow|wrist|hand|hands|finger|fingers|thumb|chest|back|hip|leg|legs|knee|"
                       r"ankle|foot|feet|toe|toes|side|body)\b", re.IGNORECASE)
# 2026-12-22: the gap between the lead word and the unit is limited to number/quantity words, so "about my appointment
# next week" is no longer read as a duration.
_QTY = r"(?:a|an|the|few|couple|of|several|last|past|more|than|almost|nearly|over|\d+|one|two|three|four|five|six|seven|" \
       r"eight|nine|ten|eleven|twelve|half)"
DURATION = re.compile(r"\b(?:for|since|over|past|last|about|around|nearly|almost)\s+(?:" + _QTY + r"\s+){0,4}(?:second|minute|"
                      r"hour|day|week|month|year)s?\b(?: ago)?|\b\d+\s*(?:seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?|"
                      r"months?|years?)\b(?: ago)?|\bsince (?:yesterday|last night|this morning|this afternoon|this evening|today|"
                      r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)
FREQUENCY = re.compile(r"\b(?:every (?:day|night|morning|evening|week|month|few (?:days|hours|minutes))|daily|nightly|weekly|"
                       r"(?:once|twice|\d+|several|many|a few) times? (?:a|an|per|each) (?:day|week|month|hour)|"
                       r"sometimes|often|occasionally|constantly|all the time|on and off|now and then|keeps?|"
                       r"(?:comes|come) and goes?|episodes?|attacks?|bouts?)\b", re.IGNORECASE)
PROGRESSION = re.compile(r"\b(?P<stable>(?:no|not|isn't|is not|aren't|hasn't|has not|haven't|have not|never) (?:(?!sudden)\w+ )?(?:got(?:ten)? |getting |become |becoming |been )?"
                         r"(?:any )?(?:changed|change|changing|worse|worsening|worsened)|stayed the same|staying the same|(?:about|much) the same|unchanged|stable|"
                         r"same as before|similar to (?:before|my earlier|my previous|last time))\b|"
                         r"\b(?P<worse>getting (?:worse|weaker|slower|bigger|harder|more)|worse(?:ning|ned)?|(?:become|became|becoming|got|gotten|grown) (?:\w+ )?(?:weaker|worse|"
                         r"more|slower|harder)|(?:happening|happen|happens|occurring) (?:much |even )?more (?:often|frequently)|more (?:frequent|noticeable)|"
                         r"progressive(?:ly)?|spreading|more and more|increasing(?:ly)?|deteriorat\w*)\b|"
                         r"\b(?P<better>getting better|improv\w*|less (?:often|frequent|severe))\b", re.IGNORECASE)


@dataclass
class Clause:
    text: str               # exactly as written (whitespace trimmed)
    start: int              # offset in the original text
    status: str             # present | denied | past | hypothetical | uncertain | other | unknown
    statuses: dict[str, str] = field(default_factory=dict)   # symptom_language concept -> status within this clause


def clauses(text: str) -> list[Clause]:
    """Split the original text into clauses with offsets, and give each the status of what it describes.
    status "unknown" = no recognised symptom concept and no leading denial: kept as possibly relevant."""
    out: list[Clause] = []
    pos = 0
    for piece in _CLAUSE.split(text or ""):
        if piece is None:
            continue
        idx = (text or "").find(piece, pos)
        if idx < 0:
            idx = pos
        pos = idx + len(piece)
        stripped = piece.strip()
        if not stripped:
            continue
        mentions = symptom_language.analyse(stripped)
        statuses = {m.symptom: m.status for m in mentions}
        if statuses:
            status = "present" if "present" in statuses.values() else sorted(
                statuses.values(), key=lambda s: -symptom_language._PRIORITY.get(s, 0))[0]
        elif _THIRD_PARTY.search(stripped) and not _FIRST_PERSON.search(stripped):
            status = "other"            # 2026-12-22 (holdout VH12): "My sister has jerky movements" is not the patient's
        elif _LEADING_DENIAL.search(stripped) or _NOT_HAPPENING.search(stripped):
            status = "denied"
        elif symptom_language._HYPOTHETICAL.search(symptom_language.normalise(stripped)):
            status = "hypothetical"
        elif symptom_language._PAST.search(symptom_language.normalise(stripped)) and _NEVER_SINCE.search(stripped):
            status = "past"             # "as a child I had fits, never since": "since" here does not mean "still now"
        elif symptom_language._PAST.search(symptom_language.normalise(stripped)) and not \
                symptom_language._STILL_NOW.search(symptom_language.normalise(stripped)) and not \
                symptom_language._COMPARISON.search(symptom_language.normalise(stripped)):      # "the bills I used to do": lost now
            status = "past"
        else:
            status = "unknown"
        out.append(Clause(text=stripped, start=idx + (len(piece) - len(piece.lstrip())), status=status,
                          statuses=statuses))
    return out


# An episode of the last day or so is part of the present complaint even when it has passed: a transient ischaemic attack is
# by definition over when it is described (22 Dec 2026, holdout H049). "last year" and "as a child" stay past.
_JUST_HAPPENED = re.compile(r"\b(?:this (?:morning|afternoon|evening)|earlier today|last night|yesterday|"
                            r"just now|(?:an?|one|two|three|four|five|six|couple of|few|\d{1,2}) (?:min(?:ute)?s?|hours?|hrs?) ago)\b",
                            re.IGNORECASE)


def current_text(text: str) -> str:
    """The patient's words without clauses that deny, place in the past, imagine or attribute to someone else a
    symptom. Used as the retrieval query so "no headache" does not pull headache conditions (F10)."""
    return " ".join(c.text for c in clauses(text) if c.status in ("present", "unknown", "uncertain")
                    or (c.status == "past" and _JUST_HAPPENED.search(c.text)
                        and not re.search(r"\byears? ago\b|\bas a (?:child|kid|teenager)\b", c.text, re.IGNORECASE)))


def laterality(text: str) -> str | None:
    """left | right | bilateral | one_side (side not named) | mixed (both left and right mentioned) | None."""
    found = set()
    for m in LATERALITY.finditer(text or ""):
        found.add(m.lastgroup if m.lastgroup != "one" else "one_side")
    found = {"bilateral" if f == "both" else f for f in found}
    if {"left", "right"} <= found:
        return "mixed"
    for f in ("left", "right", "bilateral", "one_side"):
        if f in found:
            return f
    return None


def progression(text: str) -> str | None:
    """worsening | improving | stable | None, from explicit words only."""
    kinds = {m.lastgroup for m in PROGRESSION.finditer(text or "")}
    if "worse" in kinds:
        return "worsening"
    if "better" in kinds:
        return "improving"
    if "stable" in kinds:
        return "stable"
    return None


def first(pattern: re.Pattern, text: str) -> str | None:
    m = pattern.search(text or "")
    return m.group(0) if m else None


def quote_in_text(quote: str | None, text: str) -> bool:
    """True when `quote` occurs in `text` (case and whitespace insensitive). The test for "grounded in the patient's
    own words" used by both new agents."""
    if not quote or not text:
        return False
    # typographic quotes and dashes: phones write "can’t", extractors return "can't" (22 Dec 2026: a true quote was BLOCKED)
    plain = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
    norm = lambda s: re.sub(r"\s+", " ", s.translate(plain)).strip().casefold().strip(" .,;:!?\"'")
    q = norm(quote)
    return bool(q) and q in norm(text)


_STEM = lambda s: [w[:5] for w in re.findall(r"[a-z']+", (s or "").lower()) if len(w) > 2]


def locate_quote(quote: str, clause_list: list[Clause]) -> str | None:
    """The patient's own clause that a non-verbatim quote was taken from, or None. Every content word of the quote (by stem)
    must be in that clause: a quote with a word the patient did not write is not repaired."""
    want = set(_STEM(quote))
    if len(want) < 2:
        return None
    for c in clause_list:
        if want <= set(_STEM(c.text)):
            return c.text
    return None


def stated_frequency(quote: str, clause_list: list[Clause]) -> str | None:
    """How often, from the quote or from the same part of its sentence ("I SOMETIMES struggle to follow familiar recipes and
    find it difficult ...": the word belongs to the first half only)."""
    rate = lambda t: next((m.group(0) for m in FREQUENCY.finditer(t or "") if not m.group(0).lower().startswith("keep")), None)
    found = rate(quote)
    if found:
        return found
    for c in clause_list:
        if quote_in_text(quote, c.text):
            for part in re.split(r"\s*(?:,|\band\b)\s*", c.text):
                if quote_in_text(quote, part) or quote_in_text(part, quote):
                    return rate(part)
    return None


_SEVERITY_WORDS = {
    "severe": r"severe\w*|terribl\w*|unbearabl\w*|excruciating\w*|worst|awful\w*|agoni\w*|intense\w*|extreme\w*|very (?:bad|strong|painful)|"
              r"really bad|(?:[89]|10)\s*(?:/|out of)\s*10",
    "moderate": r"moderate\w*|medium|quite|fairly|[4-7]\s*(?:/|out of)\s*10",
    "mild": r"mild\w*|slight\w*|a little|a bit|minor|light|[1-3]\s*(?:/|out of)\s*10",
}


def severity_stated(severity: str, text: str) -> bool:
    """A level (mild/moderate/severe/high) needs words that say so; any other text must itself be the patient's words."""
    level = {"high": "severe", "low": "mild", "medium": "moderate"}.get(severity.strip().lower(), severity.strip().lower())
    rx = _SEVERITY_WORDS.get(level)
    return bool(re.search(r"\b(?:" + rx + r")", text or "", re.IGNORECASE)) if rx else quote_in_text(severity, text)
