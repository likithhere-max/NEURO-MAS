"""Everyday wording <-> the clinical words used in the knowledge base, for RETRIEVAL ONLY (22 Dec 2026).

Why: the entries list "Ptosis", "Diplopia", "Dysphagia", "Photophobia"; patients write "my eyelids droop", "seeing
double", "hard to swallow". 12 of the 29 misses of the first retrieval holdout happened because the text and the correct
entry shared no word at all, and the support filter then hid the condition from every retriever, embeddings included.

What it is: a glossary of what the words MEAN (ptosis = drooping eyelid). It names no condition and changes no
knowledge-base entry. It says nothing about which symptom belongs to which disease: that comes from the entry alone.
Not reviewed by a clinician; listed in the clinician review package.

Each concept has a pattern for the clinical wording in an entry and patterns for everyday wording. A mention directly
after a denial ("no double vision", "never had fits") does not count. Clauses that are past, hypothetical, denied or
about someone else are removed before the text gets here (clinical_text.current_text)."""
from __future__ import annotations

import re
from functools import lru_cache

_G = r"[^.;!?\n]"          # stays inside one sentence


def _near(a: str, b: str, n: int = 40) -> str:
    return rf"(?:\b(?:{a})\b{_G}{{0,{n}}}\b(?:{b})\b|\b(?:{b})\b{_G}{{0,{n}}}\b(?:{a})\b)"


_CANT = r"can ?no?t|can't|cannot|couldn't|could not|won't|will not|unable to|hard to|difficult to|struggle to|trouble"
_LIMBS = r"arms?|legs?|hands?|feet|foot|limbs?|grip|knees?|ankles?|thighs?|shoulders?"

# concept: (clinical wording in an entry, everyday wording)
CONCEPTS: dict[str, tuple[str, str]] = {
    "ptosis": (r"ptosis", _near(r"eye ?lids?|lids?", r"droop\w*|heavy|sag\w*|clos(?:e|es|ing)|falls?|shut\w*", 30) + r"|\bdroopy eyes?\b"),
    "diplopia": (r"diplopia|double vision", r"\b(?:see\w* (?:\w+ )?double|double vision|two of (?:everything|things)|seeing two)\b"),
    "dysphagia": (r"dysphagia", _near(_CANT + r"|difficult\w*|painful|problems?", r"swallow\w*", 25)
                  + r"|\bchok\w* (?:on|when|while)\b|\b(?:food|water|drinks?|tablets?)\b[^.;,]{0,20}\b(?:gets? stuck|wrong way)\b"),
    "dysarthria": (r"dysarthria|slurred speech|speech difficulty", r"\bslur\w*\b|" + _near(
        r"speech|voice|words|talking", r"slur\w*|garbl\w*|unclear|thick|nasal|funny|strange|jumbl\w*|mumbl\w*|gibberish|mushy|drunk", 30)
        + r"|" + _near(r"can ?no?t|can't|cannot|couldn't|could not", r"speak|talk|find (?:my|the|any) words?|get (?:my |the )?words? out", 12)),
    "seizure": (r"seizures?|tonic-clonic", r"\bseizures?\b|\bconvuls\w*\b|\b(?:a|another|the|more|my|having|had|get|getting) (?:\w+ )?fits?\b(?! (?:in|into|of)\b)|"
                r"\bfits (?:that|which|started|keep|come|at|and)\b|" + _near(r"jerk\w*|shak\w*|shook|stiff\w*", r"all over|whole body|on the floor", 25)
                + r"|\b(?:bit|bitten|biting) (?:my )?tongue\b|\btongue\b[^.;,]{0,10}\bbitten\b"),
    "absence": (r"absence seizures|impaired-awareness", r"\b(?:zon\w*|blank\w*|spac\w*) out\b|\bgo(?:es)? blank\b|\bstar(?:e|ing) (?:blankly|into space|spells?|at nothing)\b|"
                r"\bjust staring\b|\b(?:lose|lost|losing|missing) (?:a )?(?:few |couple of )?(?:seconds|minutes|bits? of time|time)\b|\bsmack\w* my lips\b"),
    "aura_sensory": (r"aura \(sensory", r"\brising (?:feeling|sensation)\b|\bd[eé]j[aà] vu\b|" + _near(
        r"smell\w*|taste\w*|hear\w*", r"(?:isn'?t|not|nobody else|wasn'?t) (?:really )?(?:there|smells?|can)", 40)),
    "post_ictal": (r"post-ictal", _near(r"confus\w*|sleepy|groggy|dazed|slept|exhausted", r"after(?:wards?)?", 30)),
    "jerks": (r"myoclonic jerks|continuous or repeated jerking", r"\bjerk(?:s|ing|ed)?\b"),
    "involuntary_movement": (r"chorea|involuntary movements", r"\b(?:fidget\w*|writh\w*|grimac\w*|pull\w* faces)\b|" + _near(
        r"movements?|moving|twitch\w*|jerk\w*", r"uncontroll\w*|can ?no?t (?:stop|control)|can't (?:stop|control)|on (?:their|its) own|without meaning|dance?-?like|dancing|by (?:themselves|itself)|involuntar\w*", 45)
        + r"|\b(?:can't|cannot|cant) (?:keep|sit|stay) still\b"),
    "mood_change": (r"psychiatric symptoms|personality changes", r"\b(?:irritab\w*|short[- ]tempered|bad[- ]tempered|snap\w* at|mood swings|moody|outbursts?|lose my temper)\b|"
                    r"\bmood is all over\b|\bpersonality\b"),
    "cognitive_change": (r"cognitive (?:decline|changes)", _near(_CANT + r"|slow\w*|foggy|hard\w*", r"concentrat\w*|focus\w*|think\w*|plan|organi[sz]e", 25)
                         + r"|\bbrain fog\b|\b(?:mind|thinking) (?:is |has got |gets )?(?:slow\w*|foggy|cloudy)\b"),
    "disorientation": (r"disorientation", r"\b(?:get|got|getting) lost\b|" + _near(r"forget\w*|don't know|not sure|confus\w*|mix\w* up", r"what (?:day|month|year)|where i am|the (?:day|date|month|year)", 25)),
    "complex_tasks": (r"complex tasks|impaired judgment", _near(_CANT + r"|muddl\w*|mistakes?|mess\w* up|confus\w*", r"bills?|recipes?|cooking|money|bank\w*|tv remote|medicines?", 35)),
    "fasciculation": (r"fasciculations?", _near(r"muscles?|calf|calves|tongue|biceps|thighs?|shoulders?|under (?:my|the) skin", r"twitch\w*|flicker\w*|ripp?l\w*|quiver\w*|worms?", 35)),
    "muscle_wasting": (r"muscle atrophy", _near(r"muscles?|hands?|arms?|legs?|calf|thumb", r"wast\w*|thinner|shr[iau]nk\w*|wither\w*|bony|hollow\w*|skinn\w*|smaller", 25)),
    "limb_weakness": (r"limb weakness|arm/leg weakness|symmetric weakness|distal weakness|leg weakness", _near(
        _LIMBS, r"weak\w*|give way|giving way|gave way|buckl\w*|limp|no strength|lost (?:the )?strength|like jelly", 35)
        + r"|\bfoot drop\b|\b(?:drop|dropping) things\b|" + _near(_CANT, r"(?:grip|open jars?|climb (?:the )?stairs|lift my (?:arms?|legs?|foot))", 15)),
    "ascending": (r"ascending", r"\b(?:weak\w*|numb(?:ness|ed|ing)?|tingl\w*|it|heav\w*|pins)\b[^.;]{0,60}\b(?:spread|mov|climb|creep|work|travel)\w*\b[^.;]{0,15}\b(?:up(?!stairs)|upwards?|to my (?:arms?|hands?|knees|thighs?|chest|face))\b|"
                  + _near(r"start\w*|began|first", r"(?:feet|toes|ankles|legs)\b[^.]{0,40}\b(?:now|then)", 25)),
    "breathing": (r"respiratory", r"\b(?:short(?:ness)? of breath|breathless\w*|out of breath)\b|" + _near(_CANT + r"|hard\w*|difficult\w*", r"breath\w*", 20)),
    "fatigable": (r"fatigable|worsens with activity, improves with rest", _near(
        r"droop\w*|weak\w*|tir\w*|worse|double|heavy|chew\w*|voice", r"as the day goes|by (?:the )?(?:evening|night)|end of the day|towards (?:the )?evening|in the evenings?|the (?:more|longer) i", 60)
        + r"|\bbetter (?:after|once|when|if)\b[^.;,]{0,12}\b(?:rest\w*|nap|sleep|slept|lie down)\b|" + _near(r"chew\w*|jaw", r"tir\w*|exhaust\w*|gives? up", 25)),
    "photophobia": (r"photophobia", _near(r"lights?|sunlight|brightness|screens?", r"hurts?|bother\w*|sensitive|can ?no?t stand|can't stand|unbearable|painful|kills?|worse", 25)
                    + r"|\b(?:dark(?:ened)? room|(?:lie|lying|sit|sitting) (?:down )?in the dark)\b"),
    "phonophobia": (r"phonophobia", _near(r"noises?|sounds?|loud\w*", r"hurts?|bother\w*|sensitive|can ?no?t stand|can't stand|unbearable|worse", 25)),
    "nausea": (r"nausea|vomiting", r"\b(?:nause\w*|queasy|vomit\w*|(?:throw|throwing|threw) up|puk\w*|being sick|been sick|feel(?:ing)? sick|sick to my stomach)\b"),
    "visual_aura": (r"visual aura", r"\b(?:zig ?-?zags?|shimmer\w*|flash\w* lights?|blind spots?|sparkl\w*|wavy lines|kaleidoscope)\b"),
    "one_sided_headache": (r"unilateral throbbing", _near(r"head\w*|temple|migraine", r"one side|one[- ]sided|left side|right side|half (?:of )?my head|behind (?:one|my (?:left|right)) eye", 45)
                           + r"|" + _near(r"head\w*|temples?", r"throb\w*|pound\w*|puls\w*", 30)),
    "vision_loss": (r"vision loss", _near(r"lost|loss|lose|losing|went|gone|goes|can ?no?t see|can't see|couldn't see", r"vision|sight|eyesight|eyes?", 35)
                    + r"|" + _near(r"curtain|shutter|shade|black\w*|dark|grey", r"eyes?|vision|sight", 30) + r"|\bblind in\b"),
    "facial_droop": (r"facial (?:droop|weakness)|facial movements", _near(r"face|mouth|smile|cheek|lip", r"droop\w*|dropp\w*|drop|sag\w*|slid\w*|slipp\w*|lopsided|crooked|weak|twisted|pulled|uneven|fallen|frozen|won't move|can't move", 35)),
    "eye_closure": (r"fully close the eye", r"\b(?:can'?t|cannot|won'?t|will not|doesn'?t|not|hard to)\b[^.;,]{0,15}\b(?:close|shut|blink)\b[^.;,]{0,25}\beye|\beye(?:lid)?\b[^.;,]{0,20}\b(?:won'?t|can'?t|doesn'?t|not|cannot|will not)\b[^.;,]{0,10}\b(?:close|shut|blink)"),
    "drooling": (r"drooling", r"\b(?:drool\w*|dribbl\w*)\b|" + _near(r"drinks?|water|tea|coffee|food|saliva|soup", r"(?:leak\w*|runs?|spill\w*|falls?|trickl\w*|dribbl\w*)\b[^.;,]{0,15}\b(?:mouth|lips?|chin|side)", 20)),
    "taste": (r"altered taste", _near(r"tastes?|taste buds?", r"lost|losing|gone|no|can't|cant|cannot|changed|different|odd|funny|strange|metallic|dull", 25)),
    "smell_loss": (r"hyposmia", _near(r"smell\w*", r"can ?no?t|can't|cannot|lost|losing|no sense|gone", 15)),
    "dream_enactment": (r"rem sleep", _near(r"sleep|asleep|dreams?", r"act\w* out|shout\w*|kick\w*|punch\w*|thrash\w*|hit\w*|yell\w*", 30)),
    "bladder": (r"bladder", _near(r"toilet|loo|bathroom|pee|urine|wee|washroom", r"rush\w*|can ?no?t hold|can't hold|urgent\w*|leak\w*|hurry|accidents?|dash\w*", 30) + r"|\bbladder\b"),
    "neck_stiffness": (r"neck stiffness|nuchal", _near(r"neck", r"stiff\w*|rigid|can ?no?t bend|can't bend|hurts?|aches?|sore", 25)),
    "fever": (r"fever", r"\b(?:(?<!hay )fever\w*|high temperature|temperature (?:of |is )?(?:3[89]|4[01]|10[0-4])|burning up|chills)\b"),
    "rash": (r"rash", r"\brash\b|" + _near(r"purple|red|dark", r"spots|blotches|marks", 12)),
    "drowsy_confused": (r"altered mental status", r"\b(?:drows\w*|confus\w*|muddled|not making sense|delirious)\b"),
    "facial_shock_pain": (r"electric shock-like facial pain", _near(
        r"face|cheek|jaw|gums?|teeth|tooth|lips?|nose|chin", r"electric\w*|shocks?|stab\w*|jab\w*|zaps?|lightning|knife|shooting|bolts?", 45)),
    "touch_trigger": (r"triggered by light touch", _near(r"brush\w* (?:my )?teeth|chew\w*|talk\w*|breeze|wind|shav\w*|wash\w* my face|touch\w*|eating",
                                                        r"sets? (?:it |them )?off|trigger\w*|brings? (?:it )?on|pain\w*|shocks?|zaps?|stab\w*|jolts?", 45)),
    "distal_sensory": (r"stocking-glove", _near(r"feet|foot|toes?|soles?|fingertips|fingers", r"numb(?:ness|ed|ing)?|tingl\w*|burn\w*|pins|prick\w*|cotton wool|shocks?|shooting|dead", 40)),
    "neuropathic_pain": (r"burning or shooting pain", _near(r"feet|foot|legs?|toes?|soles?|hands?", r"burn\w*|shooting|electric\w*|on fire|stabb\w*", 35)),
    "sensory": (r"sensory (?:disturbances|loss|symptoms)|numbness", r"\b(?:numb(?:ness|ed|ing)?|tingl\w*|pins and needles|pins (?:&|n) needles)\b"),
    "loss_of_sensation": (r"touch, vibration, proprioception", _near(r"can ?no?t feel|can't feel|cannot feel|don't feel|didn't (?:feel|notice)", r"feet|foot|floor|ground|toes?|hot|cold|cut|shoes?", 30)),
    "transient": (r"transient|fully resolve", _near(r"\d+|few|couple of|half an|ten|fifteen|twenty|five|quarter of an", r"(?:min\w*|hours?|seconds?)\b[^;!?]{0,45}\b(?:gone|went away|go away|goes away|passed|back to normal|came back|cleared|lifted|wore off|fine|disappeared|returned)", 6)),
    "rest_tremor": (r"resting tremor", _near(r"thumb|fingers?|hand", r"(?:roll\w*|rub\w*|shak\w*|trembl\w*)\b[^.;]{0,50}\b(?:rest\w*|lap|doing nothing|relax\w*|still)", 20)),
}
_KB = {k: re.compile(v[0], re.IGNORECASE) for k, v in CONCEPTS.items()}
_LAY = {k: re.compile(v[1], re.IGNORECASE) for k, v in CONCEPTS.items()}
_DENIED = re.compile(r"\b(?:no|not|never|without|nor|deny|denies|don't have|do not have|haven't|have not|didn't have)\b(?:\s+\w+){0,3}\s*$", re.IGNORECASE)
_NO_START = re.compile(r"^(?:no|not|never|without)\b", re.IGNORECASE)


def in_text(text: str) -> set[str]:
    """Concepts the patient's (already current-only) words express. A mention that directly follows a denial is skipped."""
    t = (text or "").replace("’", "'")
    out = set()
    for k, rx in _LAY.items():
        for m in rx.finditer(t):
            before = re.split(r"[.;!?\n,]|\bbut\b", t[:m.start()])[-1]
            if not _DENIED.search(before) and not _NO_START.match(m.group(0)):
                out.add(k)
                break
    return out


@lru_cache(maxsize=None)
def _entry(symptoms: tuple[str, ...]) -> frozenset[str]:
    return frozenset(k for k, rx in _KB.items() if any(rx.search(s) for s in symptoms))


def in_entry(entry: dict) -> frozenset[str]:
    return _entry(tuple(str(s) for s in entry.get("symptoms") or []))
