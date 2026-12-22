"""Compares this report with the patient's earlier ones, from the saved symptom descriptions (23 Dec 2026).

The Monitoring (longitudinal) Agent uses it, so it can say something useful without hand-entered numbers. It compares what was
WRITTEN: "new in this report", "reported again", "in the last report, not mentioned now". Not mentioned is never read as gone,
and nothing here is a measurement, a score or a trend line."""
from __future__ import annotations

import re

from app.services import symptom_language

_SKIP = {"with", "from", "that", "this", "have", "when", "trouble", "difficulty", "problem", "problems", "difficult", "feeling", "loss"}
MAX_PREVIOUS = 5


def keys(name: str) -> set[str]:
    """What makes two symptom names the same thing: the reader's concepts, else the content words (by stem)."""
    concepts = {m.symptom for m in symptom_language.analyse(str(name or ""))}
    if concepts:
        return concepts
    return {w[:5] for w in re.findall(r"[a-z]+", str(name or "").lower()) if len(w) > 3 and w not in _SKIP}


def _current(symptoms: list[dict]) -> list[str]:
    out: list[str] = []
    for s in symptoms or []:
        name = str((s or {}).get("name") or "").strip()
        if name and str(s.get("status") or "present") in ("present", "uncertain") and "(verbatim)" not in name \
                and not name.startswith("patient answers") and name not in out:
            out.append(name)
    return out


def compare(now: list[dict], previous: list[dict]) -> dict | None:
    """`previous`: newest first, [{"assessed_at", "symptoms": [...], "is_emergency", "category"}]. None without a history."""
    if not previous:
        return None
    last = previous[0]
    here, before = _current(now), _current(last.get("symptoms") or [])
    seen_before = set().union(*(keys(n) for p in previous for n in _current(p.get("symptoms") or []))) if previous else set()
    last_keys = set().union(*(keys(n) for n in before)) if before else set()
    now_keys = set().union(*(keys(n) for n in here)) if here else set()
    emergencies = [p.get("assessed_at") for p in previous if p.get("is_emergency")]
    return {
        "compared_with": last.get("assessed_at"),
        "earlier_reports": len(previous),
        "new_in_this_report": [n for n in here if not keys(n) & last_keys],
        "never_reported_before": [n for n in here if not keys(n) & seen_before],
        "reported_again": [n for n in here if keys(n) & last_keys],
        "not_mentioned_now": [n for n in before if not keys(n) & now_keys],
        "earlier_emergency_at": emergencies[0] if emergencies else None,
        "last_category": last.get("category"),
        "comparable": bool(here) and bool(before),
    }


def summary(c: dict) -> str:
    if not c["comparable"]:
        return "There is an earlier report, but one of the two has no symptom that could be read, so they were not compared."
    part = lambda label, xs: f"{label}: {', '.join(xs[:8])}. " if xs else ""
    return ("Compared with the last saved report. " + part("Reported again", c["reported_again"]) + part("New in this report", c["new_in_this_report"])
            + part("In the last report but not mentioned now (this does not mean it is gone)", c["not_mentioned_now"])).strip()


# ---------------------------------------------------------------------------------------------- the whole series of visits
# Words that say how often / how strong / who helps, in order. The order is that of the words themselves; nothing is measured.
_OFTEN = [(1, r"\b(?:once or twice (?:a|this|last|in the) month|rarely|hardly ever|once or twice|now and then|occasional(?:ly)?|from time to time|every now and again)\b"),
          (2, r"\b(?:sometimes|at times|some days|(?:once|twice|a few times|two or three times|three times) (?:a|this|last|in the) week|on (?:two|three) days)\b"),
          (3, r"\b(?:often|frequently|regularly|most weeks|several times (?:a|this|last|in the) week|(?:four|five) times (?:a|this) week|repeatedly|several times)\b"),
          (4, r"\b(?:every day|daily|each day|most days|almost every day|nearly every day)\b"),
          (5, r"\b(?:several times a day|many times a day|all day|constantly|all the time|every few hours|throughout the day)\b")]
_STRONG = [(1, r"\b(?:mild(?:ly)?|slight(?:ly)?|a little|a bit|minor)\b"), (2, r"\b(?:moderate(?:ly)?|noticeabl[ey]|quite|clearly)\b"),
           (3, r"\b(?:severe(?:ly)?|very (?:hard|difficult|bad)|serious(?:ly)?|badly)\b")]
_WHO = r"(?:my |our |the )?(?:family|daughter|son|wife|husband|granddaughter|grandson|sister|brother|neighbou?r|children|relatives?)"
_HELP = [(1, r"\b(?:on my own|by myself|without (?:any )?help|independent(?:ly)?|did not need (?:any )?help|no help)\b"),
         (2, r"\b" + _WHO + r"\b[^.;!?]{0,40}\bremind\w*\b|\breminders?\b|\bremind\w* me\b"),
         (3, r"\b" + _WHO + r"\b[^.;!?]{0,50}\b(?:help\w*|assist\w*|s[ai]ts? with me|stands? (?:beside|next to) me|checks?|goes with me|went with me|together with me)\b|\bwith (?:the )?help (?:of|from) " + _WHO + r"\b"),
         (4, r"\b" + _WHO + r" (?:cooks|pays|shops|manages|handles|does)\b[^.;!?]{0,25}\bnow\b|\b" + _WHO + r"\b[^.;!?]{0,50}\b(?:now (?:does|do|pays|pay|manages?|handles?|cooks?|keeps?|gives?|prepares?|arranges?)|took over|has taken over|takes care of|(?:does|do) (?:it|this|most|all) (?:for me|of))\b|"
             r"\b(?:rely|relying|depend\w*) (?:more |mostly |a lot |heavily |completely |entirely )?on\b")]
HELP_LABEL = {1: "managed alone", 2: "reminders", 3: "help with a task", 4: "family does it or is relied on"}
_FUNCTION = {
    "cooking or familiar tasks": r"\b(?:recipe\w*|cook\w*|meals?|dish(?:es)?|stove|gas)\b", "money and bills": r"\b(?:bills?|money|bank\w*|payment\w*|cash|change at the shop|account)\b",
    "appointments": r"\bappointments?\b", "shopping": r"\b(?:shop\w*|grocer\w*)\b", "medicine routine": r"\b(?:tablets?|pill box|medicines?)\b",
    "phone or appliances": r"\b(?:phone|remote|washing machine|appliance\w*)\b", "finding the way": r"\b(?:lost my way|found my way|way home|got lost|wrong (?:street|turn|bus))\b"}
_TROUBLE = re.compile(r"\b(?:forg[eo]t\w*|miss(?:ed|ing)?|mix\w* up|confus\w*|trouble|difficult\w*|hard|struggl\w*|could not|couldn't|cannot|can't|wrong|twice|left out|skipped|"
                      r"lost|unsure|need\w* (?:help|reminders?)|remind\w*|help\w*|mistake\w*|slow\w*)\b", re.I)


def _level(rules: list[tuple[int, str]], text: str) -> tuple[int, str] | None:
    """The highest level the words state, with the words."""
    for level, rx in sorted(rules, reverse=True):
        if m := re.search(rx, text or "", re.I):
            return level, m.group(0)
    return None


def said(text: str, quick_check: dict | None = None) -> dict:
    """What fixed rules read in one description: course, how often, how strong, who helped, which activities had trouble."""
    from app.services import clinical_text
    current = " ".join(c.text for c in clinical_text.clauses(text or "") if c.status not in ("past", "hypothetical", "other"))
    sentences = re.split(r"(?<=[.!?])\s+", text or "")
    out = {"course": clinical_text.progression(current)}
    if (quick_check or {}).get("worse") == "yes":               # asked and answered; the risk rules count it the same way
        out["course"] = "worsening"
    # "I still eat, bathe and dress on my own" says nothing about reminders, bills or appointments
    helped = " ".join(x for x in sentences if not re.search(r"\b(?:eat|bathe|wash|dress)\w*\b", x, re.I))
    for key, rules in (("often", _OFTEN), ("strong", _STRONG), ("help", _HELP)):
        found = _level(rules, current if key != "help" else helped)
        out[key] = {"level": found[0], "words": found[1]} if found else None
    out["activities"] = [k for k, rx in _FUNCTION.items() if any(re.search(rx, x, re.I) and _TROUBLE.search(x) for x in sentences)]
    return out


def series(now: dict, previous: list[dict]) -> dict | None:
    """The whole history in order of the visits. `now` and each of `previous` (newest first): {"assessed_at", "symptoms", "said"}.
    Patient-reported only: words are compared with words."""
    visits = [*reversed(previous), now]
    if len(visits) < 3:
        return None
    day = lambda v: str(v.get("assessed_at") or "")[:10]
    names: dict[str, str] = {}
    seen: dict[str, list[str]] = {}
    known: set[str] = set()                    # symptoms the fixed rules know; the rest are the reader's own phrases
    for v in visits:
        for n in _current(v.get("symptoms") or []):
            concepts = {m.symptom for m in symptom_language.analyse(n)}
            known |= concepts
            for k in concepts or {n.lower()}:
                names.setdefault(k, n)
                if day(v) not in seen.setdefault(k, []):
                    seen[k].append(day(v))
    label = lambda k: _LABELS.get(k, names[k])
    recurring = sorted(({"symptom": label(k), "visits": len(d), "first": d[0], "last": d[-1]} for k, d in seen.items() if len(d) > 1),
                       key=lambda x: -x["visits"])

    def steps(key: str, text) -> list[dict]:
        out: list[dict] = []
        for v in visits:
            s = (v.get("said") or {}).get(key)
            if s and (not out or out[-1]["level"] != s["level"]):
                out.append({"date": day(v), "level": s["level"], "words": text(s)})
        return out
    stable, run = [], []
    for v in [*visits, None]:
        if v and (v.get("said") or {}).get("course") == "stable":
            run.append(day(v))
        elif run:
            stable.append({"from": run[0], "to": run[-1], "visits": len(run)})
            run = []
    activities: dict[str, dict] = {}
    for v in visits:
        for a in (v.get("said") or {}).get("activities") or []:
            activities.setdefault(a, {"activity": a, "first": day(v), "visits": 0})
            activities[a].update(visits=activities[a]["visits"] + 1, last=day(v))
    worse = [day(v) for v in visits if (v.get("said") or {}).get("course") == "worsening"]
    return {
        "visits": len(visits), "from": day(visits[0]), "to": day(visits[-1]),
        "recurring_symptoms": recurring[:12],
        "first_reported": sorted(({"symptom": label(k), "date": d[0]} for k, d in seen.items() if d[0] != day(visits[0]) and k in known), key=lambda x: x["date"])[:12],
        # phrases that are not a symptom the rules know ("sleep well", "daughter reminds"): kept, but not called new symptoms
        "other_phrases": sorted(({"phrase": names[k], "date": d[0]} for k, d in seen.items() if k not in known), key=lambda x: x["date"])[:20],
        "frequency": steps("often", lambda s: s["words"]), "severity": steps("strong", lambda s: s["words"]),
        "assistance": steps("help", lambda s: HELP_LABEL[s["level"]]),
        "functional_difficulties": sorted(activities.values(), key=lambda x: x["first"]),
        "stable_periods": stable, "worsening_reported_on": worse,
        "basis": "patient-reported words only; no measurement", "measured_trend": False,
    }


_LABELS = {"memory_complaint": "memory problems", "word_finding": "word-finding difficulty", "daily_task_difficulty": "difficulty with familiar tasks",
           "getting_lost": "getting lost"}


def _ends(steps: list[dict]) -> str:
    return f"{steps[0]['words'].lower()} ({steps[0]['date']}) to {steps[-1]['words'].lower()} ({steps[-1]['date']})"


def series_summary(s: dict) -> str:
    out = [f"{s['visits']} visits from {s['from']} to {s['to']}, compared by what was reported."]
    if s["recurring_symptoms"]:
        out.append("Recurring: " + ", ".join(f"{x['symptom']} ({x['visits']} visits)" for x in s["recurring_symptoms"][:4]) + ".")
    if s["first_reported"]:
        out.append("First reported later: " + ", ".join(f"{x['symptom']} ({x['date']})" for x in s["first_reported"][:4]) + ".")
    for key, name in (("frequency", "How often, in the patient's words"), ("severity", "How strong, in the patient's words"), ("assistance", "Family help")):
        if len(s[key]) > 1:
            out.append(f"{name}: from {_ends(s[key])}.")
    if s["functional_difficulties"]:
        out.append("Daily activities with difficulty: " + ", ".join(x["activity"] for x in s["functional_difficulties"][:6]) + ".")
    if s["stable_periods"]:
        out.append("Reported as unchanged: " + ", ".join(x["from"] if x["visits"] == 1 else f"{x['from']} to {x['to']}" for x in s["stable_periods"][:5]) + ".")
    if s["worsening_reported_on"]:
        out.append(f"The patient reported worsening on {len(s['worsening_reported_on'])} visits.")
    return " ".join(out) + " This is what was reported, not a measured deterioration."
