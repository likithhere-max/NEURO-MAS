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
    ("breathing", r"\b(?:trouble|difficult(?:y|ies)?|hard|struggling|labou?red)\b[^.;,]{0,10}\bbreath\w*\b"),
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
# 23 Dec 2026: sudden word-finding trouble in any everyday wording ("suddenly I could not find the right words"). Only ADDS alerts.
EMERGENCY_PATTERNS += [
    ("stroke", _SUDDEN + r"[^.;!?]{0,40}\b(?:" + _CANT[3:-1] + r"|trouble|difficulty|struggl\w+|hard)\b[^.;,!?]{0,16}\b(?:find|finding|get|getting|think of|remember)\b"
               r"[^.;,!?]{0,14}\bwords?\b"),
    ("stroke", r"\b(?:" + _CANT[3:-1] + r"|trouble|difficulty|struggl\w+)\b[^.;,!?]{0,16}\b(?:find|finding|get|getting)\b[^.;,!?]{0,14}\bwords?\b"
               r"[^.;!?]{0,40}(?:" + _SUDDEN + r"|\bsince this morning\b|\b(?:minutes?|hours?) ago\b)"),
]
# 23 Dec 2026, from 80 texts written by an author who had not seen the rules: 24 of 40 emergencies were found, most misses sat
# inside a long memory story. Only ADDS alerts. Where the same words are also common in slow illness, they need a time cue.
_NOW = (r"\b(?:sudden\w*|suddn\w*|all of a sudden|out of nowhere|just now|right now|still happening|today|tonight|this (?:morning|afternoon|evening)|yesterday|"
        r"since (?:this |early |last )?(?:morning|night|breakfast|lunch|today|yesterday|\d{1,2}(?::\d\d)?(?: ?(?:o'?clock|am|pm))?|(?:he|she|i) (?:got|woke) up)|"
        r"(?:an?|one|two|three|four|five|six|few|couple of|\d{1,2}) (?:min(?:ute)?s?|hours?|hrs?) (?:ago|back|later)|around \d{1,2} ?(?:am|pm)|within (?:seconds|minutes))\b")
_BOTH_WAYS = lambda a, n=90: [("stroke", _NOW + r"[^.!?]{0,%d}" % n + a), ("stroke", a + r"[^.!?]{0,%d}" % n + _NOW)]
_WORDS_GONE = (r"\b(?:words? (?:just |simply |all |suddenly )?(?:vanish\w*|disappear\w*|left me|went away|(?:would|will|won't|wouldn't)(?: not)? come)|"
               r"(?:lost|lose) (?:all )?(?:my|his|her|their) words)\b")
_LIMB_FAILS = (r"\b(?:arm|leg|hand|foot)\b[^.;,!?]{0,12}\b(?:not|isn't|won't|doesn't|stopped) (?:lift\w*|mov\w*|work\w*|grip\w*|respond\w*|obey\w*)\b")
_LIMB_FAILS_2 = r"\b(?:not|isn't|" + _CANT[3:-1] + r")\b[^.;,!?]{0,14}\b(?:lift\w*|grip\w*|hold\w*)\b[^.;,!?]{0,14}\b(?:left|right|one)\b[^.;,!?]{0,8}\b(?:arm|leg|hand|foot)\b"
_DRAGS = r"\b(?:drag\w*|trail\w*)\b[^.;,!?]{0,12}\b(?:left|right|one)\b[^.;,!?]{0,6}\b(?:leg|foot|side)\b"
_GAVE_WAY = r"\b(?:arm|leg|hand)\b[^.;,!?]{0,14}\b(?:gave way|gave out|went from under|is hanging|hanging like|hangs)\b"
EMERGENCY_PATTERNS += [
    *_BOTH_WAYS(_WORDS_GONE), *_BOTH_WAYS(_LIMB_FAILS), *_BOTH_WAYS(_LIMB_FAILS_2), *_BOTH_WAYS(_DRAGS), *_BOTH_WAYS(_GAVE_WAY),
    ("stroke", r"\b(?:rubbish|nonsense|gibberish|gobbledygook|garbage|jumble)\b[^.;,!?]{0,15}\b(?:came|comes|coming) out\b"),
    ("stroke", r"\b(?:hasn't|haven't|has not|have not|" + _CANT[3:-1] + r")\b[^.;,!?]{0,14}\b(?:say (?:a|one|any) (?:single )?words?|get (?:any|a|his|her|their) words? out|speak a word)\b"),
    ("stroke", r"\bwrong words? (?:kept|keeps?|were|was) coming\b"),
    ("stroke", r"\b(?:mouth|face|lips?|cheek)\b[^.;,!?]{0,18}\b(?:hang\w*|pulled (?:to|over|down|sideways)|twisted|slipp\w+ down|fall(?:en|ing) (?:down|on one side))\b"),
    ("stroke", r"\b(?:talk\w*|speak\w*|spoke|sound\w*|speech)\b[^.;,!?]{0,14}\blike (?:he|she|i|they)?(?:'s| was| were| am|'m| is)? ?(?:a )?drunk\b"),
    ("stroke", r"\btongue\b[^.;,!?]{0,14}\b(?:not turning|not moving|won't turn|won't move|got twisted)\b|\bwords? (?:are|were|is) coming (?:out )?(?:thick|slurred|wrong)\b"),
    ("stroke", r"\bheadache\b[^.!?]{0,60}\b(?:within (?:seconds|a minute)|(?:in|within) an instant|full force|worst (?:i|she|he|they)(?:'ve| have| has|'s)? ever)\b|\b(?:explosive|exploding) headache\b"),
    ("stroke", r"\bhalf (?:of )?(?:what|everything|the things) i (?:can )?see\b[^.;,!?]{0,14}\b(?:disappear\w*|vanish\w*|went|gone)\b"),
    ("stroke", r"\b(?:sight|vision|eyesight) (?:just |suddenly )?(?:went|gone|vanished|disappeared)\b|\b" + _CANT + r" see (?:anything )?out of (?:it|my|his|her)\b"),
    ("epilepsy", r"\b(?:shaking|jerking|shook|jerked) (?:all over|violently|uncontrollably)\b[^.;!?]{0,30}\b" + _NUM_MIN + r"\s*(?:min|mins|minutes)\b"),
    ("epilepsy", r"\b(?:seizure|convulsion|fit)\b.{0,60}\banother (?:one)?\b[^.!?]{0,40}\b(?:before|without)\b[^.!?]{0,30}\b(?:come round|come to|woken|waking|recover\w*|regain\w*|awake)\b"),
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
                           r"|(?:without (?:any )?|with no |had no |was no )warning\b(?! signs?)|not a joke|no joke|not only)\b")
# "never ... until now", "never ... like this": it is happening for the first time.
_FIRST_TIME = re.compile(r"\b(?:until (?:now|today|this)|before (?:now|today)|like this)\b")


# 23 Dec 2026 (seen live): "There has been no sudden change, loss of consciousness, new weakness or sudden speech difficulty"
# raised an alert for "loss of consciousness", because the "no" was read as ending at the first comma. A denied LIST is now
# read as one denial, only when it is closed by "or"/"nor" and nothing in it starts a new statement.
_SENTENCE_SPLIT = re.compile(r"[.;\n!?]|\bbut\b|\bhowever\b|\balthough\b|\byet\b|\bbecause\b|\bthough\b|\bexcept\b")
_LIST_DENIAL = re.compile(r"\b(?:no|without|denies|denied|deny|never had|not had(?: any)?|haven't had(?: any)?|hasn't had(?: any)?|"
                          r"don't have(?: any)?|doesn't have(?: any)?|didn't have(?: any)?|not have(?: any)?)\b(?!\s*,)")
_NEW_STATEMENT = re.compile(r"\b(?:i|i'm|i've|i'd|my|he|he's|she|she's|they|we|it|it's|his|her|their|is|are|was|were|has|have|had|am|"
                            r"can't|cannot|couldn't|could|started|starts|began|begins|now|then|today|suddenly|woke|came|comes|got|"
                            r"feels?|felt|went|gone|with)\b")


def _in_denied_list(text: str, start: int, end: int) -> bool:
    """True for an item of "no A, B or C" / "without A, B or C" (commas inside the list, closed by or/nor)."""
    left = max((m.end() for m in _SENTENCE_SPLIT.finditer(text[:start])), default=0)
    right = _SENTENCE_SPLIT.search(text, end)
    before, after = text[left:start], text[end:right.start() if right else len(text)]
    cues = list(_LIST_DENIAL.finditer(_NOT_A_DENIAL.sub(lambda m: "#" * len(m.group(0)), before)))
    if not cues:
        return False
    between = before[cues[-1].end():]
    if "," not in between or _NEW_STATEMENT.search(between):
        return False
    own = re.search(r"\band (?:i|i'm|i've|my|he|she|they|it)\b", after)      # "... or weakness, and I feel tired": a new statement
    after = after[:own.start()] if own else after
    if re.search(r"\b(?:or|nor)\b", between) and not _NEW_STATEMENT.search(after):
        return True
    return bool(re.search(r"\b(?:or|nor)\b", after)) and not _NEW_STATEMENT.search(after)


# 23 Dec 2026 (seen live): slowly progressive memory complaints were shown as a stroke emergency because "trouble finding
# words" is also a stroke phrase. Word-finding trouble ALONE is now kept out of the alert only when the words themselves say
# it is occasional or long-standing and nothing says it came on suddenly or today. Speech loss, slurred speech, weakness,
# breathing, seizures and consciousness are not covered by this exception.
_WORD_FINDING = re.compile(r"\b(?:find(?:ing)?|get(?:ting)?|think(?:ing)? of|remember(?:ing)?|recall(?:ing)?)\b[^.;,!?]{0,14}\bwords?\b"
                           r"|\bword[- ]finding\b|\bwrong words?\b")
_ACUTE = re.compile(r"\b(?:sudden(?:ly)?|abrupt(?:ly)?|all of a sudden|out of nowhere|all at once|overnight|today|tonight|just now|right now|"
                    r"at the moment|this (?:morning|afternoon|evening)|(?:since|from|last) (?:this morning|yesterday|last night|night)|"
                    r"yesterday|woke up|came on|minutes?|hours?|hrs?)\b")
_NOT_ACUTE = re.compile(r"\b(?:not|no|never|rather than|without|nothing|instead of)\b[^.;!?]{0,30}?\b(?:sudden(?:ly)?|abrupt(?:ly)?|"
                        r"overnight)\b|\bcame on (?:very |quite |so |rather )?(?:gradual(?:ly)?|slowly|little by little|bit by bit|over (?:the )?(?:last |past )?(?:\w+ ){0,2}(?:weeks|months|years))\b|\b(?:a )?(?:few|couple of|some|several) hours earlier\b|\bminutes? of\b")
_LONG_STANDING = re.compile(r"\bgradual(?:ly)?\b|\bslowly\b|\b(?:over|for|past|last|during)\b[^.;,!?]{0,28}\b(?:weeks|months?|years?)\b")
_NOW_AND_THEN = re.compile(r"\b(?:sometimes|occasionally|at times|now and then|from time to time|there are (?:times|moments)|often|"
                           r"frequently|more and more|increasingly|during conversations?|in conversations?|when i'm (?:speaking|talking))\b")


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max((m.end() for m in re.finditer(r"[.;\n!?]", text[:start])), default=0)
    right = re.search(r"[.;\n!?]", text[end:])
    return text[left:end + right.start() if right else len(text)]


def _sentence_of(evidence: str, whole: str) -> str:
    """The patient's full sentence that holds the quoted evidence (the quote itself when it cannot be located)."""
    at = whole.find(evidence) if evidence else -1
    return _sentence_around(whole, at, at + len(evidence)) if at >= 0 else evidence


def _sentence_about(label: str, whole: str) -> str:
    """For a label without a quote: the one sentence that uses all its words ("leg weakness": "... leg ... weaker")."""
    stems = {w[:4] for w in re.findall(r"[a-z]+", label) if len(w) > 2}
    hits = [x for x in re.split(r"[.;\n!?]", whole) if stems and stems <= {w[:4] for w in re.findall(r"[a-z]+", x)}]
    return " ".join(hits)


def came_on_acutely(text: str) -> bool:
    return bool(_ACUTE.search(_NOT_ACUTE.sub(" ", text)))


def _long_standing_word_finding(surface: str, sentence: str, whole: str) -> bool:
    """The match is word-finding trouble that the person's own words place over time, with no acute wording."""
    if not _WORD_FINDING.search(surface) or came_on_acutely(sentence):
        return False
    if _NOW_AND_THEN.search(sentence) or _LONG_STANDING.search(sentence):
        return True
    return bool(_LONG_STANDING.search(whole)) and not came_on_acutely(whole)


def _is_negated(text: str, start: int) -> bool:
    clause_start = max((m.end() for m in _CLAUSE_SPLIT.finditer(text[:start])), default=0)
    prefix = _NOT_A_DENIAL.sub(" ", text[clause_start:start])
    if _FIRST_TIME.search(_CLAUSE_SPLIT.split(text[start:])[0]):
        prefix = prefix.replace("never", " ")
    return bool(_NEGATION_CUE.search(prefix))


def detect_emergency_detailed(observation_texts: list[str], derived: list[dict] | None = None) -> dict:
    """Deterministic emergency scan with auditable output.

    `observation_texts` are words people typed. `derived` are symptom labels written by the reader (Gemini or built in):
    [{"text": label, "evidence": the patient's words it came from}]. A label can add an alert (it may recognise an odd
    phrasing), except where the patient's own words show occasional or long-standing word-finding trouble or a gradual change,
    with nothing sudden: then the label alone does not turn it into a stroke alert.
    "contextual" lists the matches left out for that reason (reported, never silently dropped).

    Returns {"is_emergency", "matched" (list of matched surface strings),
    "families" (sorted unique), "negated" (matches suppressed by an explicit
    negation cue -- reported, never silently dropped)}.
    """
    matched: list[str] = []
    families: set[str] = set()
    negated: list[str] = []
    contextual: list[str] = []
    whole = normalize(" . ".join(str(t) for t in observation_texts or [] if t))

    def take(fam: str, surface: str, text: str, start: int, end: int) -> None:
        if _is_negated(text, start) or _in_denied_list(text, start, end):
            negated.append(surface)
        elif _long_standing_word_finding(surface, _sentence_around(text, start, end), whole):
            contextual.append(surface)
        else:
            matched.append(surface)
            families.add(fam)

    for raw in observation_texts or []:
        text = normalize(raw if isinstance(raw, str) else str(raw))
        if not text:
            continue
        for fam, rx in _COMPILED_PATTERNS:
            for m in rx.finditer(text):
                take(fam, m.group(0).strip(), text, m.start(), m.end())
        # Legacy literal phrases (kept so no previously-detected phrase regresses).
        for fam, phrases in EMERGENCY_KEYWORDS.items():
            for phrase in phrases:
                idx = text.find(phrase)
                while idx != -1:
                    take(fam, phrase, text, idx, idx + len(phrase))
                    idx = text.find(phrase, idx + 1)
    for item in derived or []:
        label, evidence = normalize(str(item.get("text") or "")), normalize(str(item.get("evidence") or ""))
        if not label:
            continue
        found = detect_emergency_detailed([label])
        sentence = _sentence_of(evidence, whole) or _sentence_about(label, whole)
        for surface in found["matched"]:
            if found["families"] == ["stroke"] and not came_on_acutely(sentence) and (
                    _WORD_FINDING.search(surface) or re.search(r"\bgradual(?:ly)?\b|\bslowly\b", sentence)):
                contextual.append(surface)
            else:
                matched.append(surface)
                families.update(found["families"])
    seen: set[str] = set()
    uniq = [m for m in matched if not (m in seen or seen.add(m))]
    return {"is_emergency": bool(uniq), "matched": uniq, "families": sorted(families), "negated": negated,
            "contextual": list(dict.fromkeys(contextual))}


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
