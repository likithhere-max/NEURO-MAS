"""
Medical report upload: extract (nothing is stored) -> person reviews -> save.

The file is the raw request body. Values are saved to `metric_readings`, so the Longitudinal agent monitors them,
and the provenance (file hash, page, line, original text) is saved to `observations`. No schema change is needed.
"""
from __future__ import annotations

import hashlib
import logging

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.ratelimit import rate_limit_user
from app.core.supabase_client import get_authed_client
from app.services import report_intake, report_text
from app.services.auth import get_current_user

logger = logging.getLogger("neuromas.reports")
router = APIRouter(prefix="/patients", tags=["reports"])
_limit = rate_limit_user("reports", "workflow_rate_limit_per_minute")


def _patient_or_404(client, patient_id: str) -> dict:
    res = client.table("patients").select("*").eq("id", patient_id).execute()
    if not res.data:
        raise HTTPException(404, "patient not found")
    return res.data[0]


def _saved_reports(client, patient_id: str) -> list[dict]:
    rows = (client.table("observations").select("*").eq("patient_id", patient_id)
            .eq("modality", "vital").execute().data)
    return [r["payload"] for r in rows if (r.get("payload") or {}).get("kind") == "lab_report"]


async def _read_body(request: Request) -> bytes:
    """Stop reading as soon as the limit is passed, whatever Content-Length claims."""
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > report_text.MAX_BYTES:
            raise HTTPException(413, "The file is larger than 8 MB.")
    return bytes(buf)


@router.post("/{patient_id}/reports/extract", dependencies=[Depends(_limit)])
async def extract_report(patient_id: str, request: Request, user: dict = Depends(get_current_user)):
    client = await run_in_threadpool(get_authed_client, user["_access_token"])
    patient = await run_in_threadpool(_patient_or_404, client, patient_id)   # authorise BEFORE reading or parsing the upload
    data = await _read_body(request)
    try:
        pages = await run_in_threadpool(report_text.read_report, data)
    except report_text.OCRUnavailableError as exc:
        raise HTTPException(503, str(exc))
    except report_text.ReportReadError as exc:
        raise HTTPException(422, str(exc))

    result = await run_in_threadpool(report_intake.extract, pages)
    sha = hashlib.sha256(data).hexdigest()
    result["sha256"] = sha
    result["pages"] = [{"page": p.number, "method": p.method, "ocr_confidence": p.ocr_confidence} for p in pages]
    result["already_saved"] = any(r.get("sha256") == sha for r in await run_in_threadpool(_saved_reports, client, patient_id))
    await run_in_threadpool(_mark_recorded, client, patient_id, result)
    result["warnings"] = report_intake.mismatch_warnings(result["demographics"], patient) + result["warnings"]
    return result


def _mark_recorded(client, patient_id: str, result: dict) -> None:
    """Flag a value already on file for the report's date (same test from another file, or typed in by hand)."""
    day = result.get("report_date")
    if not day or not result["values"]:
        return
    rows = client.table("metric_readings").select("*").eq("patient_id", patient_id).execute().data
    have = {(r["metric"], round(float(r["value"]), 4)) for r in rows if str(r.get("recorded_at", "")).startswith(day)}
    for v in result["values"]:
        if (v["metric"], round(float(v["value"]), 4)) in have:
            v["issues"].append("already_recorded_for_this_date")


class ReportValueIn(BaseModel):
    metric: str = Field(min_length=1, max_length=100)
    value: float = Field(allow_inf_nan=False)
    page: int = Field(ge=1, le=100)
    line: int = Field(ge=1, le=10_000)
    source_text: str = Field(max_length=200)
    edited: bool = False
    match_score: float | None = Field(default=None, ge=0, le=1)     # how cleanly the line was read
    method: str | None = Field(default=None, max_length=20)         # "pdf_text" or "ocr"


class ReportIdentityIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    age: int | None = Field(default=None, ge=0, le=120)
    sex: str | None = Field(default=None, max_length=10)


class ReportSaveIn(BaseModel):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str = Field(min_length=1, max_length=200)
    report_date: str = Field(min_length=8, max_length=10)
    values: list[ReportValueIn] = Field(default_factory=list, max_length=100)
    medications: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=50)
    symptoms: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=50)
    allergies: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=50)
    history: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=50)
    identity: ReportIdentityIn = Field(default_factory=ReportIdentityIn)
    confirm_identity: bool = False      # "yes, this report is about this patient"
    confirm_duplicate: bool = False     # "yes, save it although the same results are already saved"


def _add_report_lists(client, patient_id: str, payload: ReportSaveIn, day: str, undo: list) -> dict:
    """Medicines, allergies and recognised conditions not already on file, and symptoms as observations."""
    def insert(table: str, rows: list[dict]) -> None:
        undo.extend((table, r["id"]) for r in client.table(table).insert(rows).execute().data or [])

    known = {a["substance"].strip().lower()
             for a in client.table("allergies").select("*").eq("patient_id", patient_id).execute().data}
    allergies = []
    for substance in payload.allergies:
        if substance.strip().lower() not in known:
            known.add(substance.strip().lower())
            allergies.append({"patient_id": patient_id, "substance": substance.strip()})
    have = {m["name"].strip().lower() for m in client.table("medications").select("*").eq("patient_id", patient_id).execute().data}
    new = []
    for name in payload.medications:
        if name.strip().lower() not in have:
            have.add(name.strip().lower())
            new.append({"patient_id": patient_id, "name": name.strip(), "active": True})
    on_file = {c["disease_id"] for c in client.table("conditions").select("*").eq("patient_id", patient_id).execute().data}
    conditions = [{"patient_id": patient_id, "disease_id": m["disease_id"], "preferred_name": m["preferred_name"]}
                  for m in report_intake.match_conditions(payload.history) if m["disease_id"] not in on_file]
    if new:
        insert("medications", new)
    if conditions:
        insert("conditions", conditions)
    if allergies:
        insert("allergies", allergies)
    if payload.symptoms:
        insert("observations",
               [{"patient_id": patient_id, "modality": "symptom",
                 "payload": {"name": s, "free_text": s, "source": "report", "report_date": day}}
                for s in payload.symptoms])
    return {"medications_added": len(new), "symptoms_added": len(payload.symptoms), "allergies_added": len(allergies),
            "conditions_added": len(conditions)}


@router.post("/{patient_id}/reports", dependencies=[Depends(_limit)])
def save_report(patient_id: str, payload: ReportSaveIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    patient = _patient_or_404(client, patient_id)

    if not (payload.values or payload.medications or payload.symptoms or payload.allergies or payload.history):
        raise HTTPException(422, "Nothing was selected to save.")
    day = report_intake.parse_date(payload.report_date)
    if day is None:
        raise HTTPException(422, "report_date must be a real date, not in the future (YYYY-MM-DD)")
    # Never trust the browser: re-check every value on the server.
    bad = [{"metric": v.metric, "problem": p} for v in payload.values
           if (p := report_intake.plausibility_issue(v.metric, v.value))]
    if len({v.metric for v in payload.values}) != len(payload.values):
        bad.append({"metric": "*", "problem": "same_test_selected_twice"})
    if bad:
        raise HTTPException(422, {"rejected": bad})
    saved = _saved_reports(client, patient_id)
    if any(r.get("sha256") == payload.sha256 for r in saved):
        raise HTTPException(409, "This report has already been saved for this patient.")
    mismatches = report_intake.mismatch_warnings(payload.identity.model_dump(exclude_none=True), patient)
    if mismatches and not payload.confirm_identity:
        raise HTTPException(409, "Confirm this report belongs to this patient. " + " ".join(mismatches))
    results = {(v.metric, round(v.value, 4)) for v in payload.values}
    if results and not payload.confirm_duplicate and any(
            r.get("report_date") == day and results == {(v["metric"], round(v["value"], 4)) for v in r.get("values", [])}
            for r in saved):
        raise HTTPException(409, "The same results for this date are already saved (from another file). "
                                 "Confirm if you want to keep this copy too.")

    recorded_at = f"{day}T00:00:00+00:00"
    # Provenance first: if the readings then fail it is removed again, so a retry cannot duplicate readings.
    record = client.table("observations").insert([{
        "patient_id": patient_id, "modality": "vital",
        "payload": {"kind": "lab_report", "sha256": payload.sha256, "filename": payload.filename,
                    "report_date": day, "confirmed_by": user["sub"],
                    "values": [v.model_dump() for v in payload.values],
                    "medications": payload.medications, "symptoms": payload.symptoms,
                    "allergies": payload.allergies, "history": payload.history,
                    "identity_on_report": payload.identity.model_dump(exclude_none=True),
                    "identity_confirmed_despite_mismatch": bool(mismatches)},
    }]).execute()
    undo = [("observations", row["id"]) for row in record.data or []]
    try:
        on_file = {(r["metric"], round(float(r["value"]), 4))
                   for r in client.table("metric_readings").select("*").eq("patient_id", patient_id).execute().data
                   if str(r.get("recorded_at", "")).startswith(day)}
        fresh = [v for v in payload.values if (v.metric, round(v.value, 4)) not in on_file]
        if fresh:          # a value already on file for that date is not counted twice in the trends
            readings = client.table("metric_readings").insert(
                [{"patient_id": patient_id, "metric": v.metric, "value": v.value, "recorded_at": recorded_at}
                 for v in fresh]).execute()
            undo.extend(("metric_readings", r["id"]) for r in readings.data or [] if "id" in r)
        added = _add_report_lists(client, patient_id, payload, day, undo)
    except Exception:
        logger.error("report_save_failed values=%d", len(payload.values))
        for table, row_id in reversed(undo):
            client.table(table).delete().eq("id", row_id).execute()
        raise HTTPException(500, "The report could not be saved. Nothing was kept; please try again.")
    return {"saved": len(fresh), "already_on_file": len(payload.values) - len(fresh), "report_date": day, **added}


@router.get("/{patient_id}/reports")
def list_reports(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _patient_or_404(client, patient_id)
    return [{"filename": r.get("filename"), "report_date": r.get("report_date"),
             **{k: r.get(k, []) for k in ("values", "medications", "symptoms", "allergies", "history")}}
            for r in _saved_reports(client, patient_id)]
