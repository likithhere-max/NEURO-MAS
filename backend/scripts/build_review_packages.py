"""
Writes the clinician and pharmacist review packages in docs/review/ from the rules the app actually runs.

    python scripts/build_review_packages.py            # write
    python scripts/build_review_packages.py --check    # exit 1 if the documents no longer match the code

Tables are read from the code. The few thresholds that live inside functions are described here by hand, so each
package records a hash of its source files: any change there makes --check (and the test suite) fail until the
text has been looked at again. An approval applies only to the hashes printed on the signed copy.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services import clinical_rules as cr  # noqa: E402
from app.services import medication_checks as mc  # noqa: E402
from app.services.knowledge_base import get_knowledge_base  # noqa: E402
from app.services.report_intake import BP_METRICS, CATALOG  # noqa: E402

OUT = BACKEND.parent / "docs" / "review"
CLINICIAN_SOURCES = ("app/services/clinical_rules.py", "app/services/report_intake.py", "app/agents/data_intake.py",
                     "app/agents/risk.py", "app/agents/signal_analysis.py", "app/agents/longitudinal.py",
                     "app/agents/diagnostic.py", "app/agents/personalization.py", "app/ml/monitoring.py",
                     "app/core/metric_semantics.py", "data/diseases_curated.json",
                     # added 2026-12-22: these now decide what a clinician is shown
                     "app/rag/knowledge_retriever.py", "app/core/consensus.py", "app/services/output_verification.py",
                     "app/services/gap_recognition.py", "app/services/clinical_text.py", "app/services/lay_terms.py",
                     "app/services/ai_output_verification.py",
                     # the fixed text a patient reads when the AI check did not complete, and the consent wording
                     "app/services/safe_presentation.py", "app/core/consent.py",
                     # the AI help for a search that found nothing, and the checks on the final AI explanation
                     "app/services/ai_recovery.py", "app/services/ai_synthesis.py")
PHARMACY_SOURCES = ("app/services/clinical_rules.py", "app/services/medication_checks.py", "app/services/ddi.py",
                    "app/services/dose_check.py", "app/services/openfda.py", "app/services/medication_files.py",
                    "app/agents/medication.py")


def _hashes(files) -> str:
    def digest(f):
        data = (BACKEND / f).read_bytes().replace(b"\r\n", b"\n")       # same hash on Windows checkouts
        return hashlib.sha256(data).hexdigest()[:16]
    rows = [f"| `{f}` | `{digest(f)}` |" for f in files]
    return "\n".join(["| Source file | SHA-256 (first 16) |", "|---|---|", *rows])


def _cell(v) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ")


def _table(head, rows) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
                      *["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]])


BEHAVIOUR = [
    ("WF-DIAG", "Diagnosis workflow", "Typed symptoms are matched to a short curated condition list. A condition is shown only if it shares a current reported symptom with the entry; its similarity score (closeness of wording, 0 to 1, not a probability) and the shared symptoms are shown. Is this safe wording for a clinician?"),
    ("WF-SYM", "Symptom interpretation", "A language model may turn free text into symptom fields; emergency rules run in code on the text itself. Which symptoms or negations would be read wrongly?"),
    ("WF-ABST", "Uncertainty and abstention", "Missing data, ties, contradictions or no model give 'abstained' or 'unavailable', never 'normal'. Unknown data quality blocks automatic low-risk actions. Is this shown clearly enough?"),
    ("WF-MON", "Monitoring alerts", "Alerts compare a patient with their own earlier readings (thresholds TH-*). Which should alert, and how often is too often?"),
    ("WF-ESC", "Escalation", "An emergency match creates an escalation that does not wait for approval. It is delivered only if a notification channel is configured; otherwise nothing is sent. Medication, diagnosis and invasive actions always need a clinician. Acceptable?"),
    ("WF-WARN", "User-facing warnings", "Screens and reports say the output is not a diagnosis and models are not validated. Are the warnings visible where decisions are made?"),
    ("WF-RISK-EMPTY", "Nothing to judge risk from", "When no rule input and no matching condition exists, screens say 'not enough information' instead of LOW. Is that wording and the advice with it right?"),
    ("WF-URGENT", "Emergency wording without the AI", "Urgent wording is flagged by the rules even when the language model is down or blocked, and a warning shows before the analysis finishes. Is the warning text right for patients?"),
    ("WF-TEMPLATE", "Fixed text when the AI check did not complete", "Without a completed AI check, model-written text is withheld and fixed sentences are shown: the patient's own words, conditions that share words with them, the risk line, what was not understood, and what to do (all sentences: app/services/safe_presentation.py). An emergency message comes first. Is every sentence right and understandable for a patient?"),
    ("WF-CONSENT", "What patients are told about AI", "The consent card lists six uses of patient text by an outside AI service, what masking does not remove, what works less well without consent, and withdrawal (wording: app/core/consent.py). Is it understandable, and is anything missing?"),
    ("WF-PROV", "Data provenance", "Values from reports are saved only after a person ticks them; phone measurements are research values; typed input is unverified. Is the source visible enough?"),
    ("WF-FAIL", "Failure scenarios", "Database down gives an error; language model down falls back to rules and says so; a failed agent is reported as failed and the others continue. Is any fallback unsafe?"),
    ("WF-LIM", "Known limitations", "No patient model, no local validation, narrow condition and rule lists, English-centred text rules. What use must be forbidden until these change?"),
]
PHARMACY_BEHAVIOUR = [
    ("PW-NORM", "Medication normalisation", "Names are lower-cased and mapped through a short brand list; unknown names are reported as not recognised. Which Indian brands or combinations are mapped wrongly?"),
    ("PW-CONTRA", "Contraindications", "Only the listed drug-condition rules are checked (plus openFDA label text if enabled). Which essential ones are missing, with a source?"),
    ("PW-ALLERGY", "Allergies", "A medicine's names and classes are matched against the recorded allergy. Are cross-reactivity cases missing, with a source?"),
    ("PW-MISS", "Missing data", "Unknown drug, unassessed combination or failed lookup is shown as unknown, never as safe. Is the wording clear?"),
    ("PW-ERR", "False positives and negatives", "Short lists miss most real interactions; duplicate-class flags can fire for intended combinations. Which errors are most harmful?"),
    ("PW-ESC", "Clinician escalation", "The app never changes a prescription; medication actions need a clinician. Which findings need urgent contact rather than routine review?"),
]


def _items() -> tuple[list, list]:
    """(clinician rows, pharmacist rows): id, category, rule."""
    clin, pharm = [], []
    for i, (family, pattern) in enumerate(cr.EMERGENCY_PATTERNS, 1):
        clin.append((f"EM-{i:02}", f"emergency pattern ({family})", pattern))
    for i, (family, phrases) in enumerate(cr.EMERGENCY_KEYWORDS.items(), 1):
        clin.append((f"EK-{i:02}", f"emergency phrases ({family})", "; ".join(phrases)))
    clin += [(i, "system behaviour", f"{n}: {q}") for i, n, q in BEHAVIOUR]
    for d in get_knowledge_base().list_all():
        clin.append((d["disease_id"], "disease entry", d["preferred_name"]))
    for i, a in enumerate([*CATALOG, *BP_METRICS.values()], 1):
        clin.append((f"LAB-{i:02}", "report reference range", f"{a.label} ({a.unit})"))
    for rid, text in HEURISTICS:
        clin.append((rid, "threshold", text))
    for i, r in enumerate(cr.KNOWN_INTERACTIONS, 1):
        pharm.append((f"DDI-{i:02}", "interaction", f"{r['drug_a']} + {r['drug_b']} ({r['severity']})"))
    for i, r in enumerate(mc.CONDITION_RULES, 1):
        pharm.append((f"DC-{i:02}", "drug and condition", f"{r['drug']}: {r['says']}"))
    for name, members in sorted(mc.THERAPY_CLASSES.items()):
        pharm.append((f"DUP-{name}", "duplicate therapy class", ", ".join(sorted(members))))
    for name, members in sorted(cr.DRUG_CLASS_MEMBERS.items()):
        pharm.append((f"CLS-{name}", "class membership", ", ".join(sorted(members))))
    for brand, generic in sorted(cr.BRAND_TO_GENERIC.items()):
        pharm.append((f"BR-{brand}", "brand or synonym", f"{brand} -> {generic}"))
    pharm += [(i, "system behaviour", f"{n}: {q}") for i, n, q in PHARMACY_BEHAVIOUR]
    pharm.append(("DOSE-REF", "dose reference", "No reference is shipped. Name the source, edition and reviewer."))
    return clin, pharm


HEURISTICS = [
    ("TH-URG", "Intake urgency: any emergency match = critical; else a symptom marked severe/high = high; else any symptom = medium; else low"),
    ("TH-BUCKET", "Risk score bands: >= 0.75 critical, >= 0.50 high, >= 0.25 medium, else low"),
    ("TH-FALL", "Fall score: gait slowing 0.40 + tremor increase 0.25 + deteriorating trend 0.25 + 3 or more missed check-ins in 7 days 0.10 (max 1)"),
    ("TH-SEIZ", "Seizure score: 30-day adherence below 80% 0.35 + 0.10 per recent seizure (max 0.40) + 0.30 when the emergency rules matched an epilepsy pattern (max 1). Urgency alone no longer adds (changed 2026-12-22)"),
    ("TH-DET", "Deterioration score: deteriorating trend 0.50. A diagnostic match no longer adds (changed 2026-12-22). A patient report of worsening is shown and sent to review, not scored"),
    ("TH-ML", "A trained model may raise low/medium to high (never lower, never critical) only when the lower end of its 5-95% range is at least 0.5"),
    ("TH-TREM", "Tremor increase: amplitude above 1.5 x the patient's baseline"),
    ("TH-GAIT", "Gait slowing: speed below 0.8 x the patient's baseline"),
    ("TH-TREND", "Trend flag: 20% adverse change from baseline"),
    ("TH-ANOM", "Multivariate anomaly: stranger than 98% of the patient's own earlier days"),
    ("TH-CONF", "Diagnosis similarity score: cosine similarity of text embeddings (offline: share of the reported words and symptom concepts found in the entry, rarer ones counting more; changed 2026-12-22), 0 to 1, not a probability. For the autonomy gate only it is scaled by 0.75 and rounded down to 2 decimals; a condition already on record no longer gets +0.15 (changed 2026-12-22)"),
    ("TH-LAY", "Everyday wording read as clinical terms for the condition search (app/services/lay_terms.py, 2026-12-22): e.g. drooping eyelids = ptosis, seeing double = diplopia, zoning out = absence. Is any equivalence wrong or missing? It names no condition"),
    ("TH-EMERG-ADD", "Emergency wordings added 2026-12-22 (they only ADD alerts): spots that do not fade; fever with a rigid neck or a neck that hurts to bend, also in separate sentences; weakness climbing from the legs or reaching arms or hands; a curtain over an eye; wrong words coming out; an arm, leg or hand suddenly useless; half of the view missing. Are these right, and is any too broad?"),
    ("TH-PERS", "Care-plan suggestions for falls or seizures start at a score of 0.50"),
    ("TH-CONS", "Consensus: autonomous low-risk action needs at least two independent evidence sources for the leading hypothesis, disagreement <= 0.4 and data quality >= the minimum (single-source rule added 2026-12-22; the index is rounded down and a group's strongest item keeps its own weight, 2026-12-22)"),
    ("TH-VERIFY", "Output checks, two layers (2026-12-22). Rules (always): a condition not traceable to a shared current symptom, a symptom the patient denied/had in the past/mentioned hypothetically or about someone else shown as current, a quotation not in the patient's words, diagnosis wording, a dose instruction, or text playing down an emergency -> BLOCKED; omitted symptoms or attributes, contradictions, unsupported medication safety claims, false certainty, missing 'not a diagnosis' statement -> warning. AI review (only with the patient's recorded consent, redacted): findings must cite the patient's words, can only add review, never change scores, severity, emergency status or the record; corrections are proposals for a clinician. BLOCKED, or an AI review that was required but did not complete -> every non-emergency action needs human approval. Emergency escalation is built before the AI review and never depends on it"),
]


def clinician_md() -> str:
    clin, _ = _items()
    kb = get_knowledge_base()
    diseases = [(d["disease_id"], d["preferred_name"], "; ".join(d.get("symptoms") or []),
                 "; ".join(d.get("red_flags") or []), " ".join(d.get("source_urls") or []), d.get("last_verified", ""))
                for d in kb.list_all()]
    ranges = [(f"LAB-{i:02}", a.label, a.unit, f"{a.ref[0] if a.ref[0] is not None else ''} to "
               f"{a.ref[1] if a.ref[1] is not None else ''}", f"{a.plausible[0]} to {a.plausible[1]}")
              for i, a in enumerate([*CATALOG, *BP_METRICS.values()], 1)]
    return f"""# Clinician review package: diagnosis, risk and emergency rules

**Status: NOT REVIEWED.** Nothing here has been approved by a clinician or validated on patients.
Generated by `backend/scripts/build_review_packages.py`. Record decisions in `clinician_decisions.csv`.

## Intended use
Research and clinical decision-support prototype. A qualified person makes every clinical decision. It does not
diagnose, triage or prescribe.

## Decisions asked of the reviewer
For each row of the decision sheet: **approve**, **change** (say to what, with a source) or **remove**. Also answer:
1. Is over-triage by the emergency patterns acceptable for the intended users?
2. Which warning signs are missing from the patterns, including phrasing in Indian English and local languages?
3. Should any heuristic score be shown to patients at all?
4. Are one set of adult reference ranges, not split by sex or age, acceptable (for example haemoglobin)?

## Main ways these rules can be wrong
| Area | False positive (alarm when none is needed) | False negative (missed) |
|---|---|---|
| Emergency text rules | Past or family history, reported speech, negation the rule does not recognise | Other wording, other languages, misspellings, a negation wrongly applied |
| Diagnosis retrieval | Common words matching a serious condition | Any condition outside the {len(diseases)} listed; atypical descriptions |
| Risk scores | Old or wrong baseline, noisy phone readings | Missing inputs give a LOW score; weights are not fitted to any data |
| Trend and anomaly flags | Device change, practice effect | Slow drift absorbed into the baseline |
| Report reading | A misread number or unit | A test name the catalogue does not know |

The weights and thresholds below have **no literature source**. They are engineering choices and must be treated as
unsupported until a clinician replaces or accepts them.

## System behaviour to review
{_table(["ID", "Area", "Behaviour and question"], BEHAVIOUR)}

## Thresholds
{_table(["ID", "Rule"], HEURISTICS)}

## Report reference ranges (no source recorded in the code)
{_table(["ID", "Test", "Unit", "Flagged outside", "Rejected as implausible outside"], ranges)}

## Disease entries
Review status in the data file: {kb.meta.get("review_status", "not stated")}
{_table(["ID", "Condition", "Symptoms matched", "Warning signs listed", "Source", "Last checked"], diseases)}

## Emergency rules
The patterns are regular expressions, checked in code (no language model). A match is suppressed only by an explicit
negation earlier in the same clause. A clause ends at punctuation, at "but", "however", "although", "yet" or
"because", and at "and" before "my", "his", "her", "he", "she", "I", "they", "now", "then" or "suddenly". Wording such
as "no idea", "not sure", "no one" or "without warning" is not treated as a denial, and nor is "never" when the same
sentence says "until now" or "like this". Please check these negation rules as well as the patterns.
{_table(["ID", "Type", "Pattern or phrases"], [r for r in clin if r[0].startswith(("EM-", "EK-"))])}

## Versions this package describes
{_hashes(CLINICIAN_SOURCES)}

## Sign-off (to be completed by the reviewer, not by software)
Name: ______  Registration no.: ______  Speciality: ______  Date: ______  Signature: ______
"""


def pharmacist_md() -> str:
    _, pharm = _items()
    interactions = [(f"DDI-{i:02}", r["drug_a"], r["drug_b"], r["severity"], r["description"], r.get("source", ""))
                    for i, r in enumerate(cr.KNOWN_INTERACTIONS, 1)]
    conditions = [(f"DC-{i:02}", r["drug"], r["condition"], r["level"], r["says"], r["label_set_id"])
                  for i, r in enumerate(mc.CONDITION_RULES, 1)]
    rest = [r for r in pharm if r[0].startswith(("DUP-", "CLS-", "BR-"))]
    return f"""# Pharmacist review package: medication rules

**Status: NOT REVIEWED.** Generated by `backend/scripts/build_review_packages.py`. Record decisions in
`pharmacist_decisions.csv`. These lists are short on purpose and are not an interaction database.

## What an answer means
| Shown as | Meaning | Not a meaning |
|---|---|---|
| `known_interaction` | A checked source lists one: **confirmed in that source**; a person judges it for this patient | That harm will occur |
| Duplicate class, condition label level `caution`/`warning` | **Potential** problem to review | That the combination is wrong |
| `no_interaction_found_in_source` | An exhaustive source knows both drugs and lists nothing | **Never proof of safety** |
| `combination_not_assessed`, `drug_not_recognized`, `source_unavailable`, `source_outdated`, `lookup_failed` | **Unknown** / insufficient evidence | No interaction |

## Decisions asked of the reviewer
Approve, change (with source and date) or remove each row. Also:
1. The interaction table cites "general pharmacology principle" and no document or date. Supply a source or remove.
2. Several brands contain more than one ingredient but map to one (for example `stalevo` also has carbidopa and
   entacapone; `augmentin` also has clavulanic acid). Confirm every brand mapping against a current Indian source.
3. Name an approved interaction database and a dose reference (source, edition, licence).
4. Which duplicate classes are wrong or missing?

## System behaviour to review
{_table(["ID", "Area", "Behaviour and question"], PHARMACY_BEHAVIOUR)}

## Interaction rules (evidence: none cited; no evidence date)
{_table(["ID", "Drug A", "Drug B", "Severity", "Description", "Source in code"], interactions)}

## Drug and condition rules (evidence: openFDA label text read 2026-12-12; US labels)
{_table(["ID", "Drug", "Condition pattern", "Level", "Label says", "openFDA set_id"], conditions)}

## Duplicate classes, class membership and brand names
Allergy checks match the medicine's names and classes against the recorded allergy; a whole class written as the
allergy (for example "NSAIDs") also matches.
{_table(["ID", "Type", "Content"], rest)}

## Dose reference
None is shipped. `DOSE_REFERENCE_PATH` accepts entries that name an ingredient, a daily maximum, a source and a
reviewer. Adults only; the answer is above / within / unknown, never "safe".

## Coverage limits
{len(cr.KNOWN_INTERACTIONS)} interaction pairs, {len(mc.CONDITION_RULES)} drug-condition rules,
{len(cr.BRAND_TO_GENERIC)} brand or synonym names. openFDA label lookup is off unless `OPENFDA_ENABLED` is set, and
names only some classes.

## Versions this package describes
{_hashes(PHARMACY_SOURCES)}

## Sign-off (to be completed by the pharmacist, not by software)
Name: ______  Registration no.: ______  Date: ______  Signature: ______
"""


def decisions_csv(rows) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["id", "category", "rule", "decision (approve/change/remove)", "change and source", "reviewer", "date"])
    for r in rows:
        w.writerow([*r, "", "", "", ""])
    return out.getvalue()


def build() -> dict[str, str]:
    clin, pharm = _items()
    return {"CLINICIAN_REVIEW.md": clinician_md(), "PHARMACIST_REVIEW.md": pharmacist_md(),
            "clinician_decisions.csv": decisions_csv(clin), "pharmacist_decisions.csv": decisions_csv(pharm)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    stale = []
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in build().items():
        path = OUT / name
        if a.check:
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            # filled-in decision sheets are expected to differ: only their rule columns are compared
            if name.endswith(".csv"):
                same = [r[:3] for r in csv.reader(io.StringIO(current))] == [r[:3] for r in csv.reader(io.StringIO(text))]
            else:
                same = current.replace("\r\n", "\n") == text
            if not same:
                stale.append(name)
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    if stale:
        print("out of date:", ", ".join(stale), "- run scripts/build_review_packages.py and get them reviewed again")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
