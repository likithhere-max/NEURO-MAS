"""
Deterministic extraction of structured values from report text (Data Collection Agent).

No model, no guessing: a value is extracted only when a line names a catalogued test and gives a number. Every value
keeps its source page and line. "match_score" describes how cleanly the line was parsed (name, unit, reference range,
OCR quality). It is NOT a probability that the value is correct -- a person must confirm before anything is saved.

The default reference ranges are generic adult ranges used only when the report prints none; they are labelled as
such. They vary between laboratories and are not clinical advice.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from datetime import date

from app.services.report_text import Page


@dataclass(frozen=True)
class Analyte:
    metric: str                      # stored metric name
    label: str
    aliases: tuple[str, ...]
    unit: str                        # canonical unit
    conversions: dict                # normalised unit -> factor, or (factor, offset): canonical = v * factor + offset
    plausible: tuple[float, float]   # outside this = almost certainly a reading/typing error
    ref: tuple[float | None, float | None] = (None, None)
    integer: bool = False


def _a(metric, label, aliases, unit, conv, plausible, ref=(None, None), integer=False):
    return Analyte(metric, label, tuple(aliases), unit, conv, plausible, ref, integer)


CATALOG: tuple[Analyte, ...] = (
    _a("hemoglobin_g_dl", "Hemoglobin", ["hemoglobin", "haemoglobin", "hb"], "g/dL",
       {"g/dl": 1, "gm/dl": 1, "g/l": 0.1}, (2, 25), (12.0, 17.5)),
    _a("vitamin_b12_pg_ml", "Vitamin B12", ["vitamin b12", "vit b12", "serum b12", "cobalamin", "b12"], "pg/mL",
       {"pg/ml": 1, "ng/l": 1, "pmol/l": 1.355}, (30, 6000), (200, 900)),
    _a("folate_ng_ml", "Folate", ["folic acid", "serum folate", "folate"], "ng/mL",
       {"ng/ml": 1, "nmol/l": 0.4413}, (0.2, 100), (3.0, 20.0)),
    _a("tsh_miu_l", "TSH", ["thyroid stimulating hormone", "tsh"], "mIU/L",
       {"miu/l": 1, "uiu/ml": 1, "mu/l": 1}, (0.001, 200), (0.4, 4.5)),
    _a("fasting_glucose_mg_dl", "Fasting glucose",
       ["fasting blood sugar", "fasting blood glucose", "fasting plasma glucose", "glucose fasting",
        "fasting glucose", "fbs"], "mg/dL", {"mg/dl": 1, "mmol/l": 18.016}, (20, 900), (70, 99)),
    _a("hba1c_percent", "HbA1c", ["glycated hemoglobin", "glycated haemoglobin", "hba1c"], "%",
       {"%": 1, "mmol/mol": (0.09148, 2.152)}, (3, 20), (4.0, 5.6)),
    _a("sodium_mmol_l", "Sodium", ["serum sodium", "sodium"], "mmol/L",
       {"mmol/l": 1, "meq/l": 1}, (90, 200), (135, 145)),
    _a("potassium_mmol_l", "Potassium", ["serum potassium", "potassium"], "mmol/L",
       {"mmol/l": 1, "meq/l": 1}, (1, 12), (3.5, 5.1)),
    _a("calcium_mg_dl", "Calcium", ["serum calcium", "total calcium", "calcium"], "mg/dL",
       {"mg/dl": 1, "mmol/l": 4.008}, (3, 20), (8.6, 10.3)),
    _a("creatinine_mg_dl", "Creatinine", ["serum creatinine", "creatinine"], "mg/dL",
       {"mg/dl": 1, "umol/l": 1 / 88.42}, (0.05, 25), (0.6, 1.3)),
    _a("vitamin_d_ng_ml", "Vitamin D (25-OH)",
       ["25-hydroxy vitamin d", "25-oh vitamin d", "vitamin d3", "vitamin d"], "ng/mL",
       {"ng/ml": 1, "nmol/l": 1 / 2.496}, (1, 250), (30, 100)),
    _a("crp_mg_l", "C-reactive protein", ["c-reactive protein", "c reactive protein", "crp"], "mg/L",
       {"mg/l": 1, "mg/dl": 10}, (0, 600), (None, 5)),
    _a("esr_mm_hr", "ESR", ["erythrocyte sedimentation rate", "esr"], "mm/hr",
       {"mm/hr": 1, "mm/h": 1, "mm/1sthr": 1}, (0, 160), (0, 20)),
    _a("total_cholesterol_mg_dl", "Total cholesterol", ["total cholesterol", "cholesterol total"], "mg/dL",
       {"mg/dl": 1, "mmol/l": 38.67}, (40, 800), (None, 200)),
    _a("ldl_mg_dl", "LDL cholesterol", ["ldl cholesterol", "ldl-c", "ldl"], "mg/dL",
       {"mg/dl": 1, "mmol/l": 38.67}, (5, 600), (None, 100)),
    _a("heart_rate_bpm", "Heart rate", ["heart rate", "pulse rate", "pulse"], "bpm",
       {"bpm": 1, "/min": 1}, (20, 260), (60, 100), True),
    _a("moca_score", "MoCA score", ["montreal cognitive assessment", "moca score", "moca"], "points",
       {"points": 1, "/30": 1}, (0, 30), (26, 30), True),
    _a("mmse_score", "MMSE score", ["mini mental state examination", "mmse score", "mmse"], "points",
       {"points": 1, "/30": 1}, (0, 30), (24, 30), True),
    _a("updrs_total", "UPDRS total", ["updrs total", "total updrs", "mds-updrs total"], "points",
       {"points": 1}, (0, 272), (None, None), True),
    _a("gait_speed_m_s", "Gait speed", ["gait speed", "walking speed"], "m/s",
       {"m/s": 1, "cm/s": 0.01}, (0.05, 3.0), (1.0, None)),
    _a("tremor_amplitude", "Tremor amplitude", ["tremor amplitude"], "units",
       {"units": 1}, (0, 1000), (None, None)),
)

_BY_METRIC = {a.metric: a for a in CATALOG}
BP_METRICS = {
    "bp_systolic_mmhg": _a("bp_systolic_mmhg", "Blood pressure (systolic)", [], "mmHg", {"mmhg": 1}, (50, 300), (90, 120), True),
    "bp_diastolic_mmhg": _a("bp_diastolic_mmhg", "Blood pressure (diastolic)", [], "mmHg", {"mmhg": 1}, (20, 200), (60, 80), True),
}
_BY_METRIC.update(BP_METRICS)

# Longest alias first so "ldl cholesterol" wins over "cholesterol", "glycated hemoglobin" over "hemoglobin".
_ALIASES = sorted(((al, a) for a in CATALOG for al in a.aliases), key=lambda x: -len(x[0]))

_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_RANGE_RE = re.compile(rf"{_NUM}\s*(?:-|–|to)\s*{_NUM}")
_BOUND_RE = re.compile(rf"(?:(<|<=|≤|up to|below)|(>|>=|≥|above))\s*{_NUM}", re.I)
_UNIT_RE = re.compile(r"^\s*(?:[HL*↑↓]\s+)?((?:mm/1st\s?hr|/30|/min|[a-zµμ%][a-z0-9µμ/%]*))", re.I)
_BP_RE = re.compile(r"\b(?:blood pressure|bp)\b\D{0,15}?(\d{2,3})\s*/\s*(\d{2,3})", re.I)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _norm_unit(u: str) -> str:
    u = u.lower().replace(" ", "").replace("µ", "u").replace("μ", "u")
    return _OCR_UNIT_FIXES.get(u, u)


# OCR confuses capital I with lower-case l. Only spellings that are not themselves units are repaired.
_OCR_UNIT_FIXES = {"ulu/ml": "uiu/ml", "mlu/l": "miu/l", "mg%": "mg/dl", "g%": "g/dl", "gm%": "g/dl"}

# A number followed by one of these is a quantity of medicine, not a test result: "Sodium valproate 500 mg",
# "Folic acid 5 mg", "Vitamin D3 60000 IU". No catalogued test is reported in these units on their own.
_DOSE_UNITS = frozenset("mg mcg ug g gm ml iu tab tabs tablet tablets cap caps capsule capsules".split())


def _convert(a: Analyte, value: float, unit: str) -> float:
    f = a.conversions[unit]
    factor, offset = f if isinstance(f, tuple) else (f, 0.0)
    return value * factor + offset


@dataclass
class Extracted:
    metric: str
    label: str
    value: float                        # canonical unit
    unit: str
    raw_value: str
    raw_unit: str | None
    ref_low: float | None
    ref_high: float | None
    ref_source: str                     # "report" | "generic_default" | "none"
    flag: str                           # "low" | "high" | "within" | "no_range"
    page: int
    line: int
    source_text: str
    method: str
    match_score: float
    issues: list[str] = field(default_factory=list)
    saveable: bool = True


def _flag(v: float, lo, hi) -> str:
    if lo is None and hi is None:
        return "no_range"
    if lo is not None and v < lo:
        return "low"
    if hi is not None and v > hi:
        return "high"
    return "within"


def plausibility_issue(metric: str, value: float) -> str | None:
    a = _BY_METRIC.get(metric)
    if a is None:
        return "unknown_metric"
    if not math.isfinite(value) or not (a.plausible[0] <= value <= a.plausible[1]):
        return "implausible_value"
    if a.integer and value != int(value):
        return "expected_whole_number"
    return None


def _make(a: Analyte, raw_value: str, raw_unit: str | None, printed, page: Page, lineno: int, line: str) -> Extracted:
    issues: list[str] = []
    score = 1.0
    unit_key = _norm_unit(raw_unit) if raw_unit else None
    saveable = True

    if unit_key in a.conversions:
        value = _convert(a, _num(raw_value), unit_key)
        lo, hi = (None if x is None else _convert(a, x, unit_key) for x in printed)
    else:
        value, (lo, hi) = _num(raw_value), printed
        if unit_key is None:
            if a.unit not in ("points", "units"):
                issues.append("unit_missing_assumed_canonical")
                score -= 0.25
        else:
            issues.append("unit_not_recognised")
            score -= 0.4
            saveable = False

    value = round(value, 4)
    if lo is not None or hi is not None:
        ref_source = "report"
    else:
        lo, hi = a.ref
        ref_source = "generic_default" if (lo is not None or hi is not None) else "none"
        score -= 0.1

    problem = plausibility_issue(a.metric, value)
    if problem:
        issues.append(problem)
        saveable = False
        score -= 0.4

    if page.method == "ocr":
        conf = page.ocr_confidence or 0.0
        score *= conf
        issues.append("read_by_ocr_please_verify")
        if conf < 0.6:
            issues.append("low_ocr_confidence")

    return Extracted(
        metric=a.metric, label=a.label, value=value, unit=a.unit, raw_value=raw_value, raw_unit=raw_unit,
        ref_low=None if lo is None else round(lo, 4), ref_high=None if hi is None else round(hi, 4),
        ref_source=ref_source, flag=_flag(value, lo, hi) if saveable else "no_range",
        page=page.number, line=lineno, source_text=line.strip()[:200], method=page.method,
        match_score=round(max(0.0, min(score, 1.0)), 2), issues=issues, saveable=saveable,
    )


def _parse_line(line: str, page: Page, lineno: int) -> list[Extracted]:
    bp = _BP_RE.search(line)
    if bp:
        out = [_make(BP_METRICS[m], bp.group(i), "mmHg", (None, None), page, lineno, line)
               for i, m in ((1, "bp_systolic_mmhg"), (2, "bp_diastolic_mmhg"))]
        if _num(bp.group(1)) <= _num(bp.group(2)):
            for e in out:
                e.issues.append("systolic_not_above_diastolic")
                e.saveable = False
        return out

    low = line.lower()
    for alias, a in _ALIASES:
        # The test name must start the line (bullets/numbering allowed), so prose like
        # "patient denies low sodium diet 2 years" is not read as a result.
        m = re.match(rf"^[\s\-•*|]*(?:\d+[.)]\s+)?(?:s\.\s*|serum\s+|plasma\s+)?{re.escape(alias)}(?![a-z0-9])", low)
        if not m:
            continue
        rest = line[m.end():]
        rest = re.sub(r"^\s*\([^)]*\)", "", rest)          # "(25-OH)", "(Hb)"
        num = re.match(rf"^[^\d<>]{{0,25}}?{_NUM}", rest)
        if not num:
            return []
        raw_value = num.group(1)
        tail = rest[num.end():]
        unit_m = _UNIT_RE.match(tail)
        raw_unit = unit_m.group(1) if unit_m else None
        if raw_unit and _norm_unit(raw_unit) in _DOSE_UNITS and _norm_unit(raw_unit) not in a.conversions:
            return []                                       # a medicine or supplement line: kept as text
        if raw_unit and raw_unit.lower() in ("ref", "reference", "normal", "range", "h", "l", "to"):
            raw_unit = None
        after = tail[unit_m.end():] if unit_m and raw_unit else tail
        printed: tuple = (None, None)
        r = _RANGE_RE.search(after)
        if r and _num(r.group(1)) < _num(r.group(2)):
            printed = (_num(r.group(1)), _num(r.group(2)))
        else:
            b = _BOUND_RE.search(after)
            if b:
                printed = (None, _num(b.group(3))) if b.group(1) else (_num(b.group(3)), None)
        return [_make(a, raw_value, raw_unit, printed, page, lineno, line)]
    return []


_SECTIONS = {
    "medications": ("medications", "current medications", "medication list", "drugs"),
    "symptoms": ("symptoms", "presenting complaints", "chief complaint", "chief complaints", "complaints"),
    "history": ("history", "medical history", "past history", "past medical history"),
    "allergies": ("allergies", "drug allergies"),
}
_DATE_LABEL = re.compile(r"(?:report|collection|collected|sample|visit)?\s*date\s*(?:of\s+\w+)?\s*[:\-]\s*(.+)", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def parse_date(s: str) -> str | None:
    """ISO or day-first (Indian/European) dates. Impossible or future dates are rejected."""
    s = s.strip()
    try:
        if m := re.match(r"(\d{4})-(\d{2})-(\d{2})", s):
            d = date(*map(int, m.groups()))
        elif m := re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", s):
            d = date(int(m[3]), int(m[2]), int(m[1]))
        elif m := re.match(r"(\d{1,2})[\s\-]+([A-Za-z]{3})[A-Za-z]*[\s,\-]+(\d{4})", s):
            d = date(int(m[3]), _MONTHS[m[2].lower()], int(m[1]))
        else:
            return None
    except (ValueError, KeyError):
        return None
    return d.isoformat() if date(1900, 1, 1) <= d <= date.today() else None


_NAME_LABEL = re.compile(r"(?:patient(?:'s)?\s*name|name\s+of\s+(?:the\s+)?patient|patient)\s*[:\-]\s*"
                         r"((?:(?:mr|mrs|ms|dr|master|baby)\.?\s+)?[^\W\d_][^\d:,|/(]{1,80}?)(?=\s{2,}|\s+(?:age|sex|gender|id)\b|[,|(/]|$)", re.I)
_TITLES = {"mr", "mrs", "ms", "dr", "master", "baby", "shri", "smt"}


def _name_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{2,}", name.lower()) if w not in _TITLES}


_NOT_A_RESULT = re.compile(r"\b(?:age|sex|gender|date|patient|id|phone|page|synthetic)\b", re.I)


def extract(pages: list[Page]) -> dict:
    values: list[Extracted] = []
    sections: dict[str, list[str]] = {k: [] for k in _SECTIONS}
    demographics: dict = {}
    report_date = None
    current = None
    unread: list[str] = []

    for page in pages:
        for lineno, line in enumerate(page.text.splitlines(), 1):
            stripped = line.strip()
            if not stripped:
                current = None
                continue

            head, sep, after = stripped.partition(":")
            key = next((k for k, names in _SECTIONS.items() if head.strip().lower() in names), None)
            if key and (sep or stripped.lower() in _SECTIONS[key]):
                current = key
                if after.strip():
                    sections[key] += [p.strip() for p in re.split(r"[;,]", after) if p.strip()]
                continue

            found = _parse_line(stripped, page, lineno)
            if found:
                values += found
                current = None
                continue

            if "name" not in demographics and (m := _NAME_LABEL.match(stripped)):
                demographics["name"] = m[1].strip(" .")[:100]
                current = None
            if "age" not in demographics and (m := re.search(r"\bage\b\s*(?:/\s*(?:sex|gender))?\s*[:\-]\s*(\d{1,3})", stripped, re.I)):
                if 0 <= int(m[1]) <= 120:
                    demographics["age"] = int(m[1])
                    current = None
            if "sex" not in demographics and (m := re.search(r"\b(?:sex|gender)\b[^:\-]{0,8}[:\-]\s*(?:\d+\s*(?:y\w*)?\s*/\s*)?(male|female|m|f)\b", stripped, re.I)):
                demographics["sex"] = "female" if m[1].lower().startswith("f") else "male"
                current = None
            if report_date is None and (m := _DATE_LABEL.search(stripped)):
                report_date = parse_date(m[1])
                if report_date:
                    current = None
                    continue
            if current and not re.match(r"^[A-Za-z /]{2,30}:", stripped):
                item = stripped.lstrip("-•* ").strip()
                if item:
                    sections[current].append(item[:200])
            elif current:
                current = None
            elif re.search(r"\d", stripped) and not _NOT_A_RESULT.search(stripped):
                unread.append(f"page {page.number}: {stripped[:200]}")

    # The same test twice with different values: the person must pick, so neither is preselected.
    by_metric: dict[str, list[Extracted]] = {}
    for v in values:
        by_metric.setdefault(v.metric, []).append(v)
    for group in by_metric.values():
        if len({g.value for g in group}) > 1:
            for g in group:
                g.issues.append("contradictory_values_in_report")

    deduped, seen = [], set()
    for v in values:
        if (v.metric, v.value) not in seen:
            seen.add((v.metric, v.value))
            deduped.append(v)

    warnings = []
    if not deduped:
        warnings.append("No catalogued test values were found. Check the report or enter values by hand.")
    if report_date is None:
        warnings.append("No report date was found; choose the date before saving.")

    missing = [label for label, found in (("report date", report_date), ("patient name", demographics.get("name")),
                                          ("age", demographics.get("age")), ("sex", demographics.get("sex"))) if found is None]
    return {
        "missing": missing,
        "values": [asdict(v) for v in deduped],
        "demographics": demographics,
        "report_date": report_date,
        "medications": sections["medications"][:50],
        "symptoms": sections["symptoms"][:50],
        "history": sections["history"][:50],
        "history_matches": match_conditions(sections["history"][:50]),
        "allergies": sections["allergies"][:50],
        "unread_lines": unread[:30],   # lines with numbers that were NOT understood, so nothing is missed silently
        "warnings": warnings,
    }


_NOT_THE_PATIENT = re.compile(r"\b(?:family|mother|father|sister|brother|parent|suspected|possible|query|rule out|r/o)\b|\?")


def match_conditions(history: list[str]) -> list[dict]:
    """History lines that name a knowledge-base condition as the patient's own, confirmed condition."""
    from app.services.clinical_rules import _is_negated, normalize
    from app.services.knowledge_base import get_knowledge_base

    out, seen = [], set()
    for line in history or []:
        text = normalize(line)
        if _NOT_THE_PATIENT.search(text):
            continue
        for d in get_knowledge_base().list_all():
            for name in [d["preferred_name"], *(d.get("synonyms") or [])]:
                bare = re.sub(r"\s*\(.*?\)", "", name).strip()
                if len(bare) <= 3:                                    # abbreviations: exact capitals only
                    found = re.search(rf"\b{re.escape(bare)}\b", line)
                    start = text.find(bare.lower()) if found else -1
                else:
                    found = re.search(rf"\b{re.escape(normalize(bare))}\b", text)
                    start = found.start() if found else -1
                if found and start >= 0 and not _is_negated(text, start) and d["disease_id"] not in seen:
                    seen.add(d["disease_id"])
                    out.append({"text": line, "disease_id": d["disease_id"], "preferred_name": d["preferred_name"]})
                    break
    return out


def mismatch_warnings(demographics: dict, patient: dict) -> list[str]:
    """Guards against uploading another person's report."""
    out = []
    name, p_name = _name_words(demographics.get("name") or ""), _name_words(patient.get("full_name") or "")
    if name and p_name and not name & p_name:
        out.append("The name on the report does not match this patient's name. Check it is the right report.")
    age, p_age = demographics.get("age"), patient.get("age")
    if age is not None and p_age is not None and abs(age - p_age) > 2:
        out.append(f"Age on the report ({age}) differs from this patient's record ({p_age}). Check it is the right report.")
    sex, p_sex = demographics.get("sex"), (patient.get("sex") or "").strip().lower()
    if sex and p_sex in ("male", "female", "m", "f") and sex[0] != p_sex[0]:
        out.append("Sex on the report differs from this patient's record. Check it is the right report.")
    return out
