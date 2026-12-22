"""What the AI layer of this server is set to. Public (the notice is shown before anyone signs in): settings only, no data."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(prefix="/system", tags=["system"])

SERVICE = "Google Gemini"
FICTIONAL_NOTICE = ("College prototype for invented patients only. Do not enter real names or real health information about "
                    "yourself or anyone else.")


@router.get("/ai")
def ai_settings():
    s = get_settings()
    mode = str(s.external_processing_mode).lower()
    on = bool(s.ai_processing_enabled) and mode != "disabled"
    ready = on and bool(s.gemini_api_key)
    return {"ai_processing_enabled": on, "configured": bool(s.gemini_api_key), "service": SERVICE,
            "consent_required": bool(s.require_patient_consent), "fictional_data_only": bool(s.prototype_fictional_data_only),
            "notice": FICTIONAL_NOTICE if s.prototype_fictional_data_only else None,
            "verification": ready and bool(s.ai_output_verification_enabled), "explanation": ready and bool(s.ai_synthesis_enabled),
            "recovery": ready and bool(s.ai_recovery_enabled)}
