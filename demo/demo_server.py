"""NeuroCare AI demo mode: the real API and agents, with synthetic data held in memory and nothing sent anywhere.

    python demo/demo_server.py            # http://127.0.0.1:8000

What is real: the FastAPI routes, the orchestrator and every agent, the safety rules, the curated interaction table and
knowledge base. What is replaced: the database and sign-in (in memory, demo/fake_supabase.py). What is switched off:
every language-model call, notification and drug-label lookup, so symptoms are read by the built-in phrase reader and
explanations use the fixed templates. It listens on this computer only.
"""
from __future__ import annotations

import ipaddress
import os
import pathlib
import socket
import sys

HERE = pathlib.Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
sys.path[:0] = [str(HERE), str(BACKEND)]
os.chdir(BACKEND)

PORT = int(os.environ.get("DEMO_API_PORT", "8000"))
WEB = os.environ.get("DEMO_WEB_ORIGIN", "http://localhost:3000")

# Set, not defaulted: nothing from a developer's shell or .env may reach a demo.
os.environ.update({
    "ENVIRONMENT": "demo", "SUPABASE_URL": "http://demo.invalid", "SUPABASE_PUBLISHABLE_KEY": "demo",
    "SUPABASE_SECRET_KEY": "demo", "GEMINI_API_KEY": "", "EXTERNAL_PROCESSING_MODE": "disabled",
    "SYMPTOM_READER_FALLBACK": "true", "NOTIFICATION_CHANNEL": "none", "OPENFDA_ENABLED": "false",
    "PERSIST_VIA_RPC": "false", "SYNTHETIC_RESEARCH_ENABLED": "false", "AUTO_CONFIRM_EMAIL": "false",
    "REQUIRE_PATIENT_CONSENT": "false", "PROTOTYPE_FICTIONAL_DATA_ONLY": "true", "AI_PROCESSING_ENABLED": "false", "FRONTEND_URL": WEB,
    "CORS_ORIGINS": f'["{WEB}", "{WEB.replace("localhost", "127.0.0.1")}"]',
})


def _block_outgoing_connections() -> None:
    """Second line of defence behind the settings above: refuse ordinary socket connections to other computers."""
    original = socket.socket.connect

    def connect(sock, address):
        if isinstance(address, tuple):
            host = address[0]
            try:
                local = ipaddress.ip_address(host.split("%")[0]).is_loopback
            except ValueError:
                local = host == "localhost"
            if not local:
                raise OSError(f"demo mode blocks outgoing connections ({host})")
        return original(sock, address)

    socket.socket.connect = connect


from app.core import config  # noqa: E402

config.Settings.model_config["env_file"] = None          # never read the developer's .env
config.get_settings.cache_clear()

from fastapi import HTTPException, Request  # noqa: E402

import fake_supabase  # noqa: E402
import seed  # noqa: E402
from app.core import supabase_client  # noqa: E402

store = fake_supabase.Store(seed.tables())
TOKENS = {f"demo-{a['role']}-token": a for a in seed.ACCOUNTS}


def _sign_in(credentials: dict):
    for token, account in TOKENS.items():
        if credentials.get("email", "").lower() == account["email"] and credentials.get("password") == account["password"]:
            from types import SimpleNamespace
            return SimpleNamespace(session=SimpleNamespace(access_token=token),
                                   user=SimpleNamespace(id=account["user_id"], email=account["email"]))
    raise ValueError("unknown demo account")


class _PublicClient(fake_supabase.Client):
    class auth:
        sign_in_with_password = staticmethod(_sign_in)

        @staticmethod
        def sign_up(_credentials):
            raise ValueError("new accounts are switched off in demo mode")


# Patched BEFORE the app is imported, so every route module picks these up.
supabase_client.get_authed_client = lambda token: fake_supabase.Client(store, TOKENS[token]["user_id"])
supabase_client.get_supabase_admin_client = lambda: fake_supabase.Client(store)
supabase_client.new_public_client = lambda: _PublicClient(store)
if hasattr(supabase_client, "get_supabase_public_client"):
    supabase_client.get_supabase_public_client = lambda: _PublicClient(store)

from app.main import app  # noqa: E402
from app.services.auth import get_current_user  # noqa: E402


def demo_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    account = TOKENS.get(token)
    if not account:
        raise HTTPException(401, "Could not validate credentials", headers={"WWW-Authenticate": "Bearer"})
    return {"sub": account["user_id"], "email": account["email"], "_access_token": token}


app.dependency_overrides[get_current_user] = demo_user


@app.get("/api/v1/system/demo")
def demo_info():
    """Only this demo server has this route; the deployed API answers 404, which the web app reads as "not a demo"."""
    return {"demo": True, "sample_symptoms": seed.SAMPLE_SYMPTOMS,
            "accounts": [{k: a[k] for k in ("label", "role", "email", "password")} for a in seed.ACCOUNTS]}


if __name__ == "__main__":
    import uvicorn

    _block_outgoing_connections()
    print(f"\n  NeuroCare AI DEMO MODE -- synthetic data only, no AI service\n  API on http://127.0.0.1:{PORT}\n")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
