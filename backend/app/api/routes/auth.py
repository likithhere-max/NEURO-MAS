from __future__ import annotations

import hmac
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field

from app.core import gotrue
from app.core.config import get_settings
from app.core.ratelimit import rate_limit_auth
from app.core.supabase_client import get_authed_client, get_supabase_admin_client, new_public_client
from app.schemas.api import Token, UserCreate
from app.services.auth import get_current_user

logger = logging.getLogger("neuromas.auth")
router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


def _check_clinician_signup_allowed(payload: UserCreate) -> None:
    """Audit fix (Critical): anyone on the internet could self-register as `clinician` and then
    approve restricted actions. Clinician signup now needs the configured invite code; with no
    code configured it is allowed only in a development environment."""
    settings = get_settings()
    if settings.clinician_invite_code:
        if not payload.invite_code or not hmac.compare_digest(payload.invite_code, settings.clinician_invite_code):
            raise HTTPException(403, "a valid invite code is required to register as a clinician")
    elif settings.environment.lower() != "development":
        raise HTTPException(403, "clinician self-registration is disabled")


@router.post("/signup", dependencies=[Depends(rate_limit_auth)])
def signup(payload: UserCreate, response: Response):
    """
    Create an account.

    * AUTO_CONFIRM_EMAIL=true (development only; refused at startup elsewhere): the account is created pre-confirmed
      and a session token is returned immediately, as before.
    * Otherwise: the normal Supabase sign-up flow runs, which emails a confirmation link. The profile row is written
      with the service-role client (the unconfirmed user cannot sign in yet) and the response is 202
      `{"status": "confirmation_required"}` -- no token is issued until the address is confirmed.
      If the Supabase PROJECT itself has "Confirm email" switched off, sign-up returns a session; that is a project
      setting the code cannot see, so it is logged loudly and reported as `email_verification: "not_enforced_by_project"`.
    """
    if payload.role not in {"clinician", "patient", "caregiver"}:
        raise HTTPException(400, "role must be one of clinician, patient, caregiver")
    if payload.role == "clinician":
        _check_clinician_signup_allowed(payload)

    settings = get_settings()
    if settings.prototype_fictional_data_only and not payload.fictional_data_confirmed:
        raise HTTPException(422, "this prototype is for invented information only; confirm that before creating an account")
    admin = get_supabase_admin_client()
    public = new_public_client()  # per-request: sign-in state must not be shared across requests

    if settings.auto_confirm_email and settings.environment.lower() == "development":
        return _signup_preconfirmed(payload, admin, public)

    try:
        created = public.auth.sign_up({"email": payload.email, "password": payload.password})
        user_id = created.user.id
    except Exception as exc:
        logger.warning("signup_failed error=%s", type(exc).__name__)
        raise HTTPException(400, "could not create account (the email may already be registered)")

    if (getattr(created, "session", None) is not None and settings.environment.lower() == "production"
            and not settings.allow_unverified_email_signup):
        # The Supabase project is not requiring email confirmation. In production that is a misconfiguration, not something
        # to carry on with: nobody gets an unverified account. The new account is removed and sign-up is refused.
        logger.error("signup_refused_email_confirmation_not_enabled_in_supabase_project")
        try:
            admin.auth.admin.delete_user(user_id)
        except Exception as cleanup_exc:  # pragma: no cover
            logger.error("signup_cleanup_failed user_id=%s error=%s", user_id, type(cleanup_exc).__name__)
        raise HTTPException(503, "Sign-up is temporarily unavailable. Please try again later.")

    try:
        admin.table("profiles").insert({"id": user_id, "full_name": payload.full_name, "role": payload.role}).execute()
    except Exception as exc:
        logger.error("signup_profile_step_failed user_id=%s error=%s", user_id, type(exc).__name__)
        try:
            admin.auth.admin.delete_user(user_id)
        except Exception as cleanup_exc:  # pragma: no cover
            logger.error("signup_cleanup_failed user_id=%s error=%s", user_id, type(cleanup_exc).__name__)
        raise HTTPException(500, "account setup failed; please try again")

    if getattr(created, "session", None) is not None:
        if settings.allow_unverified_email_signup:
            logger.info("signup_without_email_verification_by_owner_setting user_id=%s", user_id)
        else:
            logger.error("signup_email_verification_not_enforced_by_supabase_project user_id=%s", user_id)
        return {"status": "created", "email_verification": "not_enforced_by_project",
                "access_token": created.session.access_token, "token_type": "bearer", "role": payload.role}
    response.status_code = 202
    return {"status": "confirmation_required", "email_verification": "pending",
            "message": "Check your email and confirm your address, then sign in."}


def _signup_preconfirmed(payload: UserCreate, admin, public):
    try:
        created = admin.auth.admin.create_user({
            "email": payload.email,
            "password": payload.password,
            "email_confirm": True,  # development only (AUTO_CONFIRM_EMAIL); impossible to enable elsewhere
        })
    except Exception as exc:
        logger.warning("signup_create_user_failed error=%s", type(exc).__name__)
        raise HTTPException(400, "could not create account (the email may already be registered)")

    user_id = created.user.id

    # Sign in as the brand-new user so the profile insert runs AS THEM (RLS-respecting).
    try:
        session = public.auth.sign_in_with_password({"email": payload.email, "password": payload.password})
        get_authed_client(session.session.access_token).table("profiles").insert({
            "id": user_id, "full_name": payload.full_name, "role": payload.role,
        }).execute()
    except Exception as exc:
        # Do not leave an orphan auth user without a profile (login would break for it).
        logger.error("signup_profile_step_failed user_id=%s error=%s", user_id, type(exc).__name__)
        try:
            admin.auth.admin.delete_user(user_id)
        except Exception as cleanup_exc:  # pragma: no cover
            logger.error("signup_cleanup_failed user_id=%s error=%s", user_id, type(cleanup_exc).__name__)
        raise HTTPException(500, "account setup failed; please try again")

    return Token(access_token=session.session.access_token, role=payload.role)


@router.post("/login", response_model=Token, dependencies=[Depends(rate_limit_auth)])
def login(payload: LoginRequest):
    public = new_public_client()

    try:
        session = public.auth.sign_in_with_password({"email": payload.email, "password": payload.password})
    except Exception:
        raise HTTPException(401, "invalid credentials")

    profile = get_authed_client(session.session.access_token).table("profiles").select("role").eq("id", session.user.id).execute()
    if not profile.data:
        raise HTTPException(403, "account has no profile; contact an administrator")
    return Token(access_token=session.session.access_token, role=profile.data[0]["role"])


# ---------------- passwords ----------------

RECOVERY_METHODS = {"recovery", "otp", "magiclink"}     # sign-ins that prove control of the e-mail address
RECOVERY_WINDOW_SECONDS = 900


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class NewPasswordIn(BaseModel):
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordIn(NewPasswordIn):
    current_password: str = Field(min_length=1, max_length=128)


def _set_password_and_end_sessions(token: str, new_password: str) -> dict:
    try:
        gotrue.set_password(token, new_password)
    except gotrue.AuthServiceError as exc:
        if exc.code in ("weak_password", "same_password"):
            raise HTTPException(422, "choose a stronger password that you have not used here before")
        logger.error("password_update_failed status=%s code=%s", exc.status, exc.code)
        raise HTTPException(503 if exc.status >= 500 else 400, "the password could not be changed; please try again")
    try:
        gotrue.sign_out_everywhere(token)
        ended = True
    except gotrue.AuthServiceError as exc:
        logger.error("password_changed_but_signout_failed status=%s code=%s", exc.status, exc.code)
        ended = False
    return {"status": "password_changed", "other_sessions_ended": ended}


@router.post("/logout")
def logout(user: dict = Depends(get_current_user)):
    """End this sign-in on the server (post-launch hardening 2026-12-22). The browser also forgets its token. With
    VERIFY_SESSION_WITH_AUTH_SERVER=true the old token is refused by this API at once; otherwise it stays usable until
    it expires, and the answer says so."""
    from app.services.auth import forget_session
    token = user["_access_token"]
    try:
        gotrue.sign_out_session(token)
        ended = True
    except gotrue.AuthServiceError as exc:
        logger.error("logout_server_session_not_ended status=%s code=%s", exc.status, exc.code)
        ended = False
    forget_session(token)
    return {"status": "signed_out", "server_session_ended": ended,
            "token_refused_immediately": ended and get_settings().verify_session_with_auth_server}


@router.post("/forgot-password", status_code=202, dependencies=[Depends(rate_limit_auth)])
def forgot_password(payload: ForgotPasswordIn):
    """Same answer whether or not the address has an account, so it cannot be used to find accounts."""
    link = get_settings().frontend_url.rstrip("/") + "/reset-password"
    try:
        gotrue.send_recovery_email(payload.email, link)
    except gotrue.AuthServiceError as exc:
        logger.error("password_recovery_email_failed status=%s code=%s", exc.status, exc.code)
    return {"message": "If that address has an account, a reset link has been sent to it."}


@router.post("/reset-password", dependencies=[Depends(rate_limit_auth)])
def reset_password(payload: NewPasswordIn, user: dict = Depends(get_current_user)):
    """
    Set a new password from the e-mailed link. Only a session that was just opened through an e-mail link is
    accepted: an ordinary (or stolen) signed-in token cannot change the password without the current one.
    """
    now = time.time()
    fresh = any(isinstance(m, dict) and m.get("method") in RECOVERY_METHODS
                and now - float(m.get("timestamp") or 0) <= RECOVERY_WINDOW_SECONDS
                for m in user.get("amr") or [])
    if not fresh:
        raise HTTPException(403, "this reset link is no longer valid; request a new one")
    return _set_password_and_end_sessions(user["_access_token"], payload.new_password)


@router.post("/change-password", dependencies=[Depends(rate_limit_auth)])
def change_password(payload: ChangePasswordIn, user: dict = Depends(get_current_user)):
    email = user.get("email")
    if not email:
        raise HTTPException(400, "this account has no e-mail sign-in")
    if payload.new_password == payload.current_password:
        raise HTTPException(422, "the new password must be different")
    try:
        session = new_public_client().auth.sign_in_with_password({"email": email, "password": payload.current_password})
    except Exception:
        raise HTTPException(400, "the current password is not correct")
    if session.user.id != user["sub"]:
        raise HTTPException(403, "that password belongs to another account")
    return _set_password_and_end_sessions(session.session.access_token, payload.new_password)
