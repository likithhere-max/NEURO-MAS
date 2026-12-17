"""
Daily-dose check against a reference YOU supply (DOSE_REFERENCE_PATH). The project ships none: a dose limit must
come from a named source and be reviewed by a qualified person.

{"entries": [{"ingredient": "...", "max_daily_mg": 0, "source": "...", "reviewed_by": "..."}]}

Adults only. The answer is 'above_reference', 'within_reference' or 'unknown' -- never 'safe'.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from app.services.medication_checks import ingredients

logger = logging.getLogger("neuromas.dose")
_STRENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|mcg|g)\b", re.I)
_WORDS = {"once": 1, "od": 1, "daily": 1, "twice": 2, "bd": 2, "bid": 2, "thrice": 3, "tds": 3, "tid": 3,
          "three times": 3, "qid": 4, "four times": 4}
_TO_MG = {"mg": 1.0, "g": 1000.0, "mcg": 0.001}


def times_per_day(schedule: str | None) -> float | None:
    s = (schedule or "").strip().lower()
    if not s:
        return None
    if "as needed" in s or re.search(r"\b(?:sos|prn|week\w*|alternate|month\w*)\b", s):
        return None
    if m := re.fullmatch(r"(\d(?:\.5)?)\s*-\s*(\d(?:\.5)?)\s*-\s*(\d(?:\.5)?)", s):      # 1-0-1
        return sum(float(x) for x in m.groups())
    if m := re.search(r"every\s+(\d{1,2})\s*(?:h|hours?|hrs?)\b", s):
        return 24 / int(m[1]) if 1 <= int(m[1]) <= 24 else None
    for word, n in sorted(_WORDS.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{word}\b", s):
            return float(n)
    return None


def load_reference(path: str) -> dict[str, dict]:
    if not path:
        return {}
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))["entries"]
        return {e["ingredient"].strip().lower(): e for e in entries
                if float(e["max_daily_mg"]) > 0 and str(e.get("source") or "").strip()
                and str(e.get("reviewed_by") or "").strip()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("dose_reference_unusable error=%s", type(exc).__name__)
        return {}


def check_doses(medications: list[dict], reference: dict[str, dict], age: int | None,
                reference_status: str = "current") -> list[dict]:
    out = []
    for med in medications:
        name = med.get("name") or ""
        result = {"drug": name, "status": "unknown"}
        entry = next((reference[i] for i in sorted(ingredients(name)) if i in reference), None)
        strengths = _STRENGTH.findall(name)
        per_day = times_per_day(med.get("schedule"))
        if not reference:
            result["reason"] = "no dose reference configured"
        elif age is None or age < 18:
            result["reason"] = "adult reference only, and the patient is not known to be an adult"
        elif entry is None:
            result["reason"] = "medicine not in the dose reference"
        elif len(strengths) != 1 or "/" in name:
            result["reason"] = "strength unclear (none, several, or a combination)"
        elif per_day is None:
            result["reason"] = "frequency unclear"
        else:
            daily = float(strengths[0][0]) * _TO_MG[strengths[0][1].lower()] * per_day
            result.update(status="above_reference" if daily > float(entry["max_daily_mg"]) else "within_reference",
                          daily_mg=round(daily, 3), max_daily_mg=entry["max_daily_mg"], source=entry["source"],
                          reviewed_by=entry["reviewed_by"])
        out.append(result)

    # The same ingredient entered twice (e.g. under two brands) is one daily total.
    totals: dict[str, list[dict]] = {}
    for result in out:
        if "daily_mg" in result:
            key = next(i for i in sorted(ingredients(result["drug"])) if i in reference)
            totals.setdefault(key, []).append(result)
    for key, group in totals.items():
        total = sum(r["daily_mg"] for r in group)
        if len(group) > 1 and total > float(reference[key]["max_daily_mg"]):
            for r in group:
                r.update(status="above_reference", total_daily_mg=round(total, 3),
                         reason=f"{len(group)} entries of {key} add up to more than the limit")

    # An old or unlabelled reference can still raise a concern, but it cannot clear one.
    if reference_status != "current":
        for result in out:
            if result["status"] == "within_reference":
                result.update(status="unknown", reason=f"the dose reference is {reference_status}")
            elif result["status"] == "above_reference":
                result["reference_status"] = reference_status
    return out
