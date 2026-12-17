"""
The three Supabase Auth calls used for passwords, made over plain HTTPS with the PUBLISHABLE key.

Done directly (not through supabase-py) so no sign-in state is ever held on a shared client, and so the reset e-mail
link returns the recovery token in the page address rather than needing a code verifier stored on this server.
"""
from __future__ import annotations

import httpx

from app.core.config import get_settings


class AuthServiceError(Exception):
    def __init__(self, status: int, code: str = ""):
        super().__init__(f"{status} {code}".strip())
        self.status, self.code = status, code


def _call(method: str, path: str, *, token: str | None = None, json: dict | None = None,
          params: dict | None = None) -> None:
    s = get_settings()
    if not s.supabase_url or not s.supabase_publishable_key:
        raise AuthServiceError(503, "not_configured")
    headers = {"apikey": s.supabase_publishable_key}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = httpx.request(method, f"{s.supabase_url.rstrip('/')}/auth/v1{path}", headers=headers,
                          json=json, params=params, timeout=15)
    except httpx.HTTPError:
        raise AuthServiceError(503, "unreachable")
    if r.status_code >= 300:
        try:
            body = r.json()
            code = str(body.get("error_code") or body.get("code") or "")
        except ValueError:
            code = ""
        raise AuthServiceError(r.status_code, code)


def send_recovery_email(email: str, redirect_to: str) -> None:
    _call("POST", "/recover", json={"email": email}, params={"redirect_to": redirect_to})


def set_password(access_token: str, new_password: str) -> None:
    _call("PUT", "/user", token=access_token, json={"password": new_password})


def sign_out_everywhere(access_token: str) -> None:
    """Revokes every refresh token. Access tokens already issued stay valid until they expire."""
    _call("POST", "/logout", token=access_token, params={"scope": "global"})
