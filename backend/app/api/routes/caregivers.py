"""
Caregivers. The patient invites (and so consents), the caregiver accepts with the one-time code from a signed-in
account that has the invited email, and the patient can change the permission or revoke at any time. Every rule is
also enforced in the database (scripts/migration_phase8_caregivers.sql); a caregiver has no direct table access.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.core.supabase_client import get_authed_client
from app.services.auth import get_current_user

router = APIRouter(tags=["caregivers"])
Permission = Literal["alerts", "monitoring", "records"]
AlertDetail = Literal["minimal", "summary", "full"]
PUBLIC = ("id", "patient_id", "invite_email", "relationship", "permission", "alert_detail", "status", "expires_at", "caregiver_name",
          "notify", "is_emergency_contact", "consented_at", "accepted_at", "revoked_at")


class InviteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    relationship: str = Field(default="", max_length=60)
    permission: Permission = "alerts"
    consent: bool


class LinkPatch(BaseModel):
    permission: Permission | None = None
    alert_detail: AlertDetail | None = None
    is_emergency_contact: bool | None = None


class AcceptIn(BaseModel):
    code: str = Field(min_length=20, max_length=100)


class NotifyIn(BaseModel):
    notify: Literal["off", "emergency_only", "all"]


class ContactIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    phone: str = Field(pattern=r"^\+?[0-9][0-9 \-]{5,19}$")
    relationship: str = Field(default="", max_length=60)
    priority: int = Field(default=1, ge=1, le=9)


def _public(row: dict) -> dict:
    return {k: row.get(k) for k in PUBLIC}


def _minimum_necessary(data: dict) -> dict:
    """Second check on what the database returned, so an outdated database function cannot leak alert text.
    A missing or unknown detail level is treated as 'minimal'."""
    detail = data.get("alert_detail")
    if detail not in ("summary", "full") or (detail == "full" and data.get("permission") != "records"):
        detail = "minimal" if detail != "full" else "summary"
    keep = {"minimal": ("status", "created_at"), "summary": ("status", "created_at", "severity"),
            "full": ("status", "created_at", "severity", "reason")}[detail]
    return {**data, "alert_detail": detail,
            "alerts": [{k: a[k] for k in keep if k in a} for a in data.get("alerts") or []]}


def _patient(client, patient_id: str) -> dict:
    rows = client.table("patients").select("id,user_id").eq("id", patient_id).execute().data
    if not rows:
        raise HTTPException(404, "patient not found")
    return rows[0]


def _own(client, patient_id: str, user: dict) -> None:
    if _patient(client, patient_id).get("user_id") != user["sub"]:
        raise HTTPException(403, "only the patient can manage who is a caregiver")


@router.post("/patients/{patient_id}/caregivers", status_code=201)
def invite(patient_id: str, payload: InviteIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _own(client, patient_id, user)
    if not payload.consent:
        raise HTTPException(422, "consent is required to share your information with a caregiver")
    live = client.table("caregiver_links").select("*").eq("patient_id", patient_id).execute().data
    if any(r["status"] != "revoked" and r["invite_email"].lower() == payload.email.lower() for r in live):
        raise HTTPException(409, "this person is already invited; revoke that entry first")
    code = secrets.token_urlsafe(24)
    row = client.table("caregiver_links").insert({
        "patient_id": patient_id, "invite_email": payload.email, "relationship": payload.relationship,
        "permission": payload.permission, "status": "invited",
        "token_hash": hashlib.sha256(code.encode()).hexdigest()}).execute().data[0]
    return {**_public(row), "code": code,
            "next_step": "Give this code to your caregiver yourself. It works once, only for that email, for 7 days."}


@router.get("/patients/{patient_id}/caregivers")
def list_links(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _patient(client, patient_id)
    rows = client.table("caregiver_links").select("*").eq("patient_id", patient_id).execute().data
    return [_public(r) for r in rows]


def _change(client, patient_id: str, link_id: str, values: dict) -> dict:
    rows = (client.table("caregiver_links").update(values).eq("id", link_id).eq("patient_id", patient_id)
            .neq("status", "revoked").execute().data)
    if not rows:
        raise HTTPException(404, "no live caregiver entry with that id")
    return _public(rows[0])


@router.patch("/patients/{patient_id}/caregivers/{link_id}")
def update_link(patient_id: str, link_id: str, payload: LinkPatch, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _own(client, patient_id, user)
    values = payload.model_dump(exclude_none=True)
    if not values:
        raise HTTPException(422, "nothing to change")
    if values.get("alert_detail") == "full":
        rows = client.table("caregiver_links").select("*").eq("id", link_id).eq("patient_id", patient_id).execute().data
        level = values.get("permission") or (rows[0].get("permission") if rows else None)
        if level != "records":
            raise HTTPException(422, "full alert detail needs the 'records' access level")
    return _change(client, patient_id, link_id, values)


@router.delete("/patients/{patient_id}/caregivers/{link_id}")
def revoke(patient_id: str, link_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _own(client, patient_id, user)
    return _change(client, patient_id, link_id,
                   {"status": "revoked", "revoked_at": datetime.now(timezone.utc).isoformat()})


@router.post("/caregiver/accept")
def accept(payload: AcceptIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    link = client.rpc("caregiver_accept", {"code": payload.code}).execute().data
    if not link:
        raise HTTPException(404, "that code is wrong, used, expired, or meant for a different email address")
    return {"link_id": link, "status": "active"}


@router.get("/caregiver/links")
def my_links(user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    rows = client.table("caregiver_links").select("*").eq("caregiver_user_id", user["sub"]).execute().data
    return [{k: r.get(k) for k in ("id", "patient_id", "permission", "status", "notify", "relationship")}
            for r in rows if r["status"] == "active"]


@router.patch("/caregiver/links/{link_id}")
def set_notify(link_id: str, payload: NotifyIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    if not client.rpc("caregiver_set_notify", {"link": link_id, "choice": payload.notify}).execute().data:
        raise HTTPException(404, "no active caregiver link with that id")
    return {"notify": payload.notify}


@router.delete("/caregiver/links/{link_id}")
def leave(link_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    if not client.rpc("caregiver_leave", {"link": link_id}).execute().data:
        raise HTTPException(404, "no active caregiver link with that id")
    return {"status": "revoked"}


@router.get("/caregiver/patients/{patient_id}")
def shared_data(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    data = client.rpc("caregiver_shared_data", {"pid": patient_id}).execute().data
    if not data:
        raise HTTPException(404, "you do not have access to this patient")
    return _minimum_necessary(data)


@router.get("/patients/{patient_id}/emergency-contacts")
def list_contacts(patient_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _patient(client, patient_id)
    rows = client.table("emergency_contacts").select("*").eq("patient_id", patient_id).execute().data
    return sorted(rows, key=lambda r: r.get("priority", 1))


@router.post("/patients/{patient_id}/emergency-contacts", status_code=201)
def add_contact(patient_id: str, payload: ContactIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _patient(client, patient_id)
    return client.table("emergency_contacts").insert(
        {"patient_id": patient_id, **payload.model_dump()}).execute().data[0]


@router.delete("/patients/{patient_id}/emergency-contacts/{contact_id}")
def delete_contact(patient_id: str, contact_id: str, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _patient(client, patient_id)
    rows = (client.table("emergency_contacts").delete().eq("id", contact_id).eq("patient_id", patient_id)
            .execute().data)
    if not rows:
        raise HTTPException(404, "contact not found")
    return {"deleted": contact_id}
