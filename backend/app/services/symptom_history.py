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
