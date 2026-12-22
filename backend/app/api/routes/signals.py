"""Signal recordings -> measurements. The recording itself is never stored or sent anywhere; only the numbers are
saved (to metric_readings, so Monitoring can follow them) and only when save=true."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.ratelimit import rate_limit_user
from app.core.supabase_client import get_authed_client
from app.ml import signals
from app.services.auth import get_current_user

router = APIRouter(prefix="/patients", tags=["signals"])
_limit = rate_limit_user("signals", "workflow_rate_limit_per_minute")
MAX_WAV = 6 * 1024 * 1024
Num = Annotated[float, Field(allow_inf_nan=False, ge=-1e7, le=1e10)]
Triple = Annotated[list[Num], Field(min_length=3, max_length=3)]


class MotionIn(BaseModel):
    t: list[Num] = Field(min_length=10, max_length=20_000)
    xyz: list[Triple] = Field(min_length=10, max_length=20_000)
    distance_m: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    save: bool = False


class SpiralIn(BaseModel):
    points: list[Triple] = Field(min_length=2, max_length=20_000)
    save: bool = False


def _check_patient(client, patient_id: str) -> None:
    if not client.table("patients").select("id").eq("id", patient_id).execute().data:
        raise HTTPException(404, "patient not found")


def _store(client, patient_id: str, result: dict, save: bool) -> dict:
    result["saved"] = False
    if save and result["status"] == "measured":
        now = datetime.now(timezone.utc).isoformat()
        client.table("metric_readings").insert(
            [{"patient_id": patient_id, "metric": k, "value": v, "recorded_at": now}
             for k, v in result["metrics"].items()]).execute()
        result["saved"] = True
    return result


@router.post("/{patient_id}/signals/{kind}", dependencies=[Depends(_limit)])
def motion(patient_id: str, kind: Literal["tremor", "gait"], payload: MotionIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _check_patient(client, patient_id)
    if len(payload.t) != len(payload.xyz):
        raise HTTPException(422, "t and xyz must be the same length")
    result = (signals.tremor(payload.t, payload.xyz) if kind == "tremor"
              else signals.gait(payload.t, payload.xyz, payload.distance_m))
    return _store(client, patient_id, result, payload.save)


@router.post("/{patient_id}/spiral", dependencies=[Depends(_limit)])
def spiral(patient_id: str, payload: SpiralIn, user: dict = Depends(get_current_user)):
    client = get_authed_client(user["_access_token"])
    _check_patient(client, patient_id)
    return _store(client, patient_id, signals.spiral(payload.points), payload.save)


@router.post("/{patient_id}/voice", dependencies=[Depends(_limit)])
async def voice(patient_id: str, request: Request, save: bool = False, user: dict = Depends(get_current_user)):
    client = await run_in_threadpool(get_authed_client, user["_access_token"])
    await run_in_threadpool(_check_patient, client, patient_id)
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > MAX_WAV:
            raise HTTPException(413, "The recording is larger than 6 MB.")
    try:
        result = await run_in_threadpool(signals.voice, bytes(buf))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return await run_in_threadpool(_store, client, patient_id, result, save)
