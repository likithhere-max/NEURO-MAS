"""The part of ONE patient's record that a question in the chat needs (23 Dec 2026).

Reads through the signed-in person's own database client, so row-level security decides what exists; the route has already
checked that this patient may be read. Nothing from another patient can be reached: every query is filtered by this id.

Data minimisation: always a short index of the saved assessments and the core of the newest one; everything else (full
descriptions, agent outputs, medicine records, trends, the AI review ...) only when the question, or the question it follows
up on, is about it. Names and ids are not included. The text still goes through the privacy redaction before it is sent.

Each line says what kind of statement it is, so the assistant can keep a recorded fact apart from an interpretation:
  [patient]  the patient's own words        [record]  stored data          [rules]  computed by fixed rules
  [agent]    another part of this system    [AI review]  a model's opinion about the result, not a fact"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from supabase import Client

from app.core.config import get_settings
from app.services import safe_presentation, symptom_history
from app.services.repository import assessment_history, build_case_context

_TOPICS = {
    "compare": r"\b(?:compar\w*|chang\w*|differen\w*|since|better|worse|worsen\w*|improv\w*|progress\w*|previous|before|earlier|last time|trend\w*|over time|new symptoms?|history|both)\b",
    "risk": r"\b(?:risk\w*|flag\w*|emergenc\w*|urgent\w*|danger\w*|serious\w*|severe|worr\w*|level|why)\b",
    "medicines": r"\b(?:medic\w*|drugs?|tablets?|pills?|dose\w*|allerg\w*|interact\w*|prescri\w*|tak(?:e|ing))\b",
    "review": r"\b(?:review\w*|verif\w*|check\w*|mistakes?|wrong|second ai|trust|reliab\w*|unresolved)\b",
    "missing": r"\b(?:missing|unknown|unclear|not know|incomplete|need to know|what else|more information|gaps?|unresolved|should i (?:tell|add|record))\b",
    "knowledge": r"\b(?:sources?|evidence|knowledge|references?|link|condition\w*|disease\w*|diagnos\w*|possible|candidate\w*|alzheimer\w*|parkinson\w*|dementia|stroke|epilep\w*|migraine\w*)\b",
    "monitoring": r"\b(?:monitor\w*|trend\w*|longitudinal|readings?|measure\w*|observe\w*|sleep|tremor)\b",
    "agents": r"\b(?:agents?|system|find|found|finding\w*|steps?|how did|result\w*|explain|summar\w*|assessment|model\w*|ml)\b",
    "next": r"\b(?:next|do now|should i|what (?:can|do) i|doctor|specialist|appointment|plan|prepare)\b",
    "words": r"\b(?:report\w*|said|say|told|wrote|describ\w*|symptoms?|mention\w*|yesterday|today|week)\b",
}
_TOPICS = {k: re.compile(v, re.I) for k, v in _TOPICS.items()}
_AGENT_WORDS = {
    "data_intake_agent": r"intake", "neuro_diagnostic_agent": r"diagnos\w*|condition", "signal_analysis_agent": r"signal|sensor",
    "longitudinal_agent": r"monitor\w*|longitudinal|trend", "risk_stratification_agent": r"risk", "medication_safety_agent": r"medic\w*|drug",
    "personalization_agent": r"personal\w*|plan", "knowledge_agent": r"knowledge|evidence|source", "emergency_escalation_agent": r"emergenc\w*",
}
_FOLLOW_UP = re.compile(r"\b(?:it|that|this|those|these|them|they|one|ones|same|why|more|again|and what about|what about|how so|go on|explain)\b", re.I)
MAX_ASSESSMENTS = 40


def _zone() -> ZoneInfo | timezone:
    try:
        return ZoneInfo(get_settings().display_timezone)
    except Exception:  # noqa: BLE001 - an unknown name must not stop the chat
        return timezone.utc


def _local(stamp: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(_zone())


def when(stamp: str | None) -> str:
    d = _local(stamp)
    return d.strftime("%d %b %Y, %H:%M") if d else "time not recorded"


def visit_time(a: dict) -> str:
    """The date of the visit; for an entry made on the day itself, the time it was saved."""
    return date.fromisoformat(a["visit_date"]).strftime("%d %b %Y") if a.get("visit_date") else when(a.get("created_at"))


def _visit_day(a: dict) -> date | None:
    if a.get("visit_date"):
        return date.fromisoformat(a["visit_date"])
    d = _local(a.get("created_at"))
    return d.date() if d else None


def _asked_days(q: str, today: date) -> tuple[date, date] | None:
    """Calendar days the question names, in the display time zone."""
    if re.search(r"\byesterday\b", q, re.I):
        return today - timedelta(1), today - timedelta(1)
    if re.search(r"\b(?:today|this morning|this evening|tonight)\b", q, re.I):
        return today, today
    m = re.search(r"\b(?:last|past) (\d{1,2}|two|three|four|five|seven|few)? ?(days?|weeks?|months?)\b", q, re.I)
    if m:
        n = {"two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "few": 3, None: 1, "": 1}.get((m.group(1) or "").lower() or None)
        n = n if n is not None else int(m.group(1))
        return today - timedelta(n * (1 if m.group(2).lower().startswith("day") else 7 if m.group(2).lower().startswith("week") else 31)), today
    return None


def topics_of(question: str, history: list[dict]) -> set[str]:
    found = {k for k, rx in _TOPICS.items() if rx.search(question)}
    if (len(question.split()) <= 8 and _FOLLOW_UP.search(question)) or not found:      # "why?", "and that one?": what it follows up on counts too
        last = next((m.get("content") or "" for m in reversed(history) if m.get("role") == "user"), "")
        found |= {k for k, rx in _TOPICS.items() if rx.search(last)}
    return found or {"agents", "words"}


def _names(a: dict, status: tuple = ("present", "uncertain", None, "")) -> list[str]:
    out = []
    for s in ((a.get("extracted_json") or {}).get("symptoms") or []):
        if s.get("status") in status and s.get("name"):
            extra = ", ".join(str(s[k]) for k in ("laterality", "frequency", "severity", "progression", "onset") if s.get(k))
            out.append(s["name"] + (f" ({extra})" if extra else ""))
    return out


def _index_line(a: dict) -> str:
    risk = (a.get("risk") or {}).get("category") or "not recorded"
    return (f"- Assessment {a['number']} on {visit_time(a)}: risk {risk.replace('UNASSESSABLE', 'not enough information')}; "
            f"symptoms read: {', '.join(n.split(' (')[0] for n in _names(a)[:8]) or 'none'}")


def _full(a: dict) -> list[str]:
    lines = [f"Assessment {a['number']} ({visit_time(a)}):",
             f"  [patient] own words: \"{str(a.get('reported_text') or '')[:1800]}\"",
             f"  [record] symptoms read from it: {'; '.join(_names(a)) or 'none'}"]
    gone = _names(a, ("denied",)), _names(a, ("past",))
    if gone[0]:
        lines.append(f"  [record] the patient said NO to: {'; '.join(gone[0])}")
    if gone[1]:
        lines.append(f"  [record] only in the past: {'; '.join(gone[1])}")
    ex = a.get("extracted_json") or {}
    if ex.get("duration"):
        lines.append(f"  [record] how long: {ex['duration']}")
    return lines


def _risk_lines(a: dict) -> list[str]:
    r = a.get("risk") or {}
    out = [f"[rules] Assessment {a['number']}: risk category {str(r.get('category') or 'not recorded').replace('UNASSESSABLE', 'NOT ENOUGH INFORMATION')}. {r.get('statement') or ''}"]
    out += [f"  [rules] because ({x.get('source')}): {x.get('text')}" for x in (r.get("reasons") or [])[:6]]
    if r.get("missing") and r.get("category") == "UNASSESSABLE":
        out.append("  [rules] to judge it, the rules still need: " + "; ".join(m.get("text", "") for m in r["missing"]))
    out += [f"  [rules] contradiction: {c}" for c in r.get("contradictions") or []]
    return out


def build(client: Client, patient: dict, question: str, history: list[dict]) -> dict:
    """build_case_context (kept for the fixed-text answers) + `sections`: [(title, [lines])] chosen for this question."""
    pid = patient["id"]
    rows = assessment_history(client, pid)
    context = build_case_context(client, pid, patient=patient, workflow_id=rows[0].get("workflow_id") if rows else None)
    context["assessment_count"] = len(rows)
    if not context.get("has_assessment"):
        return context
    q, now = question or "", datetime.now(_zone())
    topics = topics_of(q, history)
    sections: list[tuple[str, list[str]]] = [("TODAY", [f"{now.strftime('%A %d %b %Y, %H:%M')}"])]
    p = context["patient"]
    sections.append(("PATIENT", [f"[record] age {p.get('age') or 'not recorded'}, sex {p.get('sex') or 'not recorded'}, known conditions: "
                                 f"{', '.join(p.get('known_conditions') or []) or 'none recorded'}"]))
    sections.append((f"ALL SAVED ASSESSMENTS ({len(rows)}, newest first)", [_index_line(a) for a in rows[:MAX_ASSESSMENTS]]
                     + ([f"- and {len(rows) - MAX_ASSESSMENTS} older ones, not listed"] if len(rows) > MAX_ASSESSMENTS else [])))

    chosen = rows[:1]
    days = _asked_days(q, now.date())
    if days:
        on_days = [a for a in rows if (d := _visit_day(a)) and days[0] <= d <= days[1]]
        chosen = on_days[:4]
        if not on_days:
            sections.append(("NOTE", [f"No assessment was saved between {days[0]} and {days[1]}. Say so; do not guess."]))
            chosen = rows[:1]
    if m := re.findall(r"\b(?:assessment|report|entry|number|no\.?|#) ?#?(\d{1,3})\b", q, re.I):
        chosen = [a for a in rows if str(a["number"]) in m][:3] or chosen
    if re.search(r"\b(?:first|oldest)\b", q, re.I) and rows:
        chosen = [*chosen, rows[-1]]
    if "compare" in topics and len(rows) > 1:
        k = 3 if re.search(r"\b(?:over time|all|history|trend|last (?:three|3|few))\b", q, re.I) else 2
        chosen = list({a["number"]: a for a in [*chosen, *rows[:k]]}.values())
    elif re.search(r"\b(?:previous|before|last but one|earlier)\b", q, re.I) and len(rows) > 1:
        chosen = [*chosen, rows[1]]
    chosen = sorted({a["number"]: a for a in chosen}.values(), key=lambda a: -a["number"])[:4]
    sections.append(("ASSESSMENTS THIS QUESTION IS ABOUT", [x for a in chosen for x in _full(a)]))
    sections.append(("RISK", [x for a in chosen for x in _risk_lines(a)]))

    if "compare" in topics:
        if len(rows) > 1:
            a, b = chosen[0], next((x for x in rows if x["number"] < chosen[0]["number"]), None)
            if b:
                c = symptom_history.compare(((a.get("extracted_json") or {}).get("symptoms") or []),
                                            [{"assessed_at": b["created_at"], "symptoms": (b.get("extracted_json") or {}).get("symptoms") or []}])
                sections.append(("COMPARISON", [f"[rules] Assessment {a['number']} against assessment {b['number']}: {symptom_history.summary(c)}"]))
        else:
            sections.append(("COMPARISON", ["[record] Only one assessment is saved, so there is nothing to compare it with."]))

    _agent_sections(client, chosen[0], q, topics, context, sections)
    if "medicines" in topics:
        meds = client.table("medications").select("*").eq("patient_id", pid).execute().data or []
        allergies = client.table("allergies").select("*").eq("patient_id", pid).execute().data or []
        sections.append(("MEDICINES ON RECORD", [f"[record] {m['name']} ({m.get('schedule') or 'schedule not recorded'}), {'current' if m.get('active') else 'stopped'}"
                                                 for m in meds] or ["[record] none"]))
        sections.append(("ALLERGIES ON RECORD", [f"[record] {a['substance']}" for a in allergies] or ["[record] none"]))
    context["sections"] = [(t, x) for t, x in sections if x]
    context["topics"] = sorted(topics)
    return context


def _agent_sections(client: Client, a: dict, q: str, topics: set[str], context: dict, sections: list) -> None:
    """Outputs of the parts of the system for one assessment: named agents in full, otherwise what the topic needs."""
    if not a.get("workflow_id"):
        return
    wf = client.table("workflows").select("*").eq("id", a["workflow_id"]).execute().data or []
    if not wf:
        return
    verification = (wf[0].get("result_json") or {}).get("verification") or {}
    events = client.table("agent_event_log").select("*").eq("workflow_id", a["workflow_id"]).execute().data or []
    by = {e["agent_name"]: {**safe_presentation.withhold(e["result_json"], verification), "status": e.get("status")} for e in events}
    named = [n for n, rx in _AGENT_WORDS.items() if re.search(rf"\b(?:{rx})\b", q, re.I)] if re.search(r"\bagents?\b", q, re.I) else []
    wanted = named or [n for n, t in (("neuro_diagnostic_agent", {"knowledge", "agents"}), ("longitudinal_agent", {"monitoring", "compare"}),
                                      ("medication_safety_agent", {"medicines"}), ("emergency_escalation_agent", {"risk"}),
                                      ("personalization_agent", {"next"}), ("signal_analysis_agent", {"monitoring"})) if t & topics]
    if re.search(r"\b(?:all|every|each|nine)\b.{0,12}\bagents?\b|\bagents?\b.{0,20}\b(?:did|do|say|find|found)\b", q, re.I) and not named:
        wanted = list(by)
    title = f"RESULTS OF THE SYSTEM FOR ASSESSMENT {a['number']}"
    lines = []
    for n in dict.fromkeys(wanted):
        r = by.get(n)
        if not r:
            lines.append(f"[agent] {n}: no result stored")
            continue
        lines.append(f"[agent] {n.replace('_', ' ')} ({r.get('status')}): {str(r.get('reasoning_summary') or '')[:700]}")
        lines += [f"    - {str(f.get('label')).replace('_', ' ')}: {str(f.get('detail') or '')[:260]}" for f in (r.get("findings") or [])[:6]]
    removed = {c.get("disease_id") for c in verification.get("removed_candidates") or []}
    diag = (by.get("neuro_diagnostic_agent") or {}).get("raw_payload") or {}
    if topics & {"knowledge", "agents", "next"}:
        for c in [c for c in diag.get("candidate_conditions") or [] if c.get("disease_id") not in removed][:4]:
            lines.append(f"[agent] possible condition, NOT a diagnosis: {c.get('preferred_name')}; shares: "
                         f"{', '.join(str(t).replace('_', ' ') for t in (c.get('matched_concepts') or c.get('matched_terms') or [])[:6]) or 'nothing listed'}")
        for c in (((by.get("knowledge_agent") or {}).get("raw_payload") or {}).get("citations") or [])[:4]:
            lines.append(f"[record] knowledge source for {c.get('disease')}: {c.get('source_url')}")
        trained = diag.get("trained_model")
        lines.append("[agent] trained condition model: " + ("ran (research use, not validated)" if trained else "none is installed, so no machine-learning diagnosis was made"))
    if "monitoring" in topics or "compare" in topics:
        visits = ((by.get("longitudinal_agent") or {}).get("raw_payload") or {}).get("visit_history")
        if visits:
            sections.append(("ALL VISITS OVER TIME (reported, not measured)", [
                f"[rules] {visits['visits']} visits from {visits['from']} to {visits['to']}",
                *[f"[rules] {x['symptom']}: in {x['visits']} visits, first {x['first']}, last {x['last']}" for x in visits["recurring_symptoms"][:8]],
                *[f"[rules] how often, in the patient's words: {' -> '.join(x['words'] + ' (' + x['date'] + ')' for x in visits['frequency'][:12])}"][:len(visits["frequency"])],
                *[f"[rules] family help: {' -> '.join(x['words'] + ' (' + x['date'] + ')' for x in visits['assistance'][:12])}"][:len(visits["assistance"])],
                *[f"[rules] difficulty with {x['activity']}: {x['visits']} visits, first {x['first']}" for x in visits["functional_difficulties"][:8]],
                *[f"[rules] reported as unchanged from {x['from']} to {x['to']}" for x in visits["stable_periods"][:6]]]))
        reports = ((by.get("longitudinal_agent") or {}).get("raw_payload") or {}).get("anomaly_reports") or {}
        lines.append("[agent] measured readings analysed by the statistical model: " + (", ".join(k.replace("_", " ") for k in reports) or "none, so there is no measured trend"))
    if lines:
        sections.append((title, lines))

    if topics & {"missing", "agents", "review"}:
        ex, gap = a.get("extracted_json") or {}, (((by.get("data_intake_agent") or {}).get("raw_payload") or {}).get("narrative_context") or {}).get("gap_recognition") or {}
        miss = [f"[record] not stated: {m}" for m in (ex.get("missing_information") or [])[:6]]
        miss += [f"[rules] still needed: {m.get('text')}" for m in ((a.get("risk") or {}).get("missing") or [])[:6]]
        miss += [f"[rules] not understood by the system: \"{t}\"" for t in (gap.get("unresolved_statements") or [])[:4]]
        miss += [f"[agent] no result from {n.replace('_', ' ')}" for n in (wf[0].get("result_json") or {}).get("failed_agents") or []]
        sections.append(("WHAT IS MISSING OR UNRESOLVED", miss or ["[record] nothing was marked as missing"]))
    ai = verification.get("ai") or {}
    done = ai.get("status") == "completed"
    review = [f"[AI review] status: {'completed, result ' + str(ai.get('layer_outcome')).replace('_', ' ').lower() if done else 'NOT completed (' + safe_presentation.REASONS.get(str(ai.get('status')), 'it did not run') + ')'}"]
    if "review" in topics or "missing" in topics:
        review += [f"[AI review] {str(f.get('category')).replace('_', ' ')} ({f.get('severity')}): {f.get('explanation')}" for f in (ai.get("findings") or [])[:8]]
        review += [f"[rules] check: {c.get('detail')}" for c in (verification.get("checks") or []) if c.get("outcome") != "PASS"][:8]
        if done and not ai.get("findings"):
            review.append("[AI review] it reported no problem. That is not proof that everything is right.")
    sections.append(("INDEPENDENT AI REVIEW", review))


def as_text(context: dict) -> str:
    return "\n\n".join(f"## {t}\n" + "\n".join(lines) for t, lines in context.get("sections") or [])
