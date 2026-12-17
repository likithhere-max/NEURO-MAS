"""
Is the DEPLOYED API the code you meant to deploy?  Read-only, needs no sign-in.

    python scripts/verify_deployment.py https://neuro-mas-api.onrender.com --commit <full git SHA> \
        [--origin https://YOUR-SITE.netlify.app]

Checks /health, /version (the deployed commit), that the live route list equals scripts/expected_routes.json, that
protected routes refuse anonymous callers, and that another website is not allowed by CORS.
A healthy /health alone proves nothing: an old build answers it too.

    python scripts/verify_deployment.py --write-routes      # after adding or removing a route
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUTES = HERE / "expected_routes.json"


def routes_of(openapi: dict) -> list[str]:
    return sorted(f"{method.upper()} {path}" for path, ops in openapi.get("paths", {}).items() for method in ops)


def local_routes() -> list[str]:
    sys.path.insert(0, str(HERE.parent))
    from app.main import app
    return routes_of(app.openapi())


def checks(get, options, *, commit: str, origin: str | None, expected: list[str]) -> list[tuple[str, bool, str]]:
    """`get(path, headers)` and `options(path, headers)` return (status, json-or-None, response headers)."""
    out = []
    status, body, _ = get("/health", {})
    out.append(("health answers", status == 200 and (body or {}).get("status") == "ok", f"status {status}"))
    status, body, _ = get("/version", {})
    live = (body or {}).get("commit", "")
    out.append(("deployed commit matches", status == 200 and len(commit) >= 7 and live.startswith(commit),
                f"live commit: {live or 'no /version route (old build)'}"))
    status, body, _ = get("/openapi.json", {})
    got = routes_of(body or {})
    missing, extra = sorted(set(expected) - set(got)), sorted(set(got) - set(expected))
    out.append(("route list matches", status == 200 and not missing and not extra,
                f"missing {missing[:8]} extra {extra[:8]}"))
    for path in ("/api/v1/patients", "/api/v1/model-health", "/api/v1/caregiver/links"):
        status, _, _ = get(path, {})
        out.append((f"anonymous refused: {path}", status in (401, 403), f"status {status}"))
    probe = {"Access-Control-Request-Method": "GET"}
    _, _, headers = options("/api/v1/patients", {**probe, "Origin": "https://not-ours.example"})
    allowed = headers.get("access-control-allow-origin")
    out.append(("other websites refused by CORS", allowed not in ("*", "https://not-ours.example"), f"allow-origin {allowed}"))
    if origin:
        status, _, headers = options("/api/v1/patients", {**probe, "Origin": origin})
        out.append(("your website allowed by CORS", status == 200 and headers.get("access-control-allow-origin") == origin,
                    f"status {status}"))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", nargs="?")
    ap.add_argument("--commit", default="")
    ap.add_argument("--origin")
    ap.add_argument("--write-routes", action="store_true")
    a = ap.parse_args(argv)
    if a.write_routes:
        ROUTES.write_text(json.dumps(local_routes(), indent=1) + "\n", encoding="utf-8", newline="\n")
        print("wrote", ROUTES)
        return 0
    if not a.base or not a.commit:
        ap.error("give the API address and --commit")
    import httpx

    def call(method):
        def inner(path, headers):
            r = httpx.request(method, a.base.rstrip("/") + path, headers=headers, timeout=90)
            try:
                body = r.json()
            except ValueError:
                body = None
            return r.status_code, body, r.headers
        return inner

    try:
        results = checks(call("GET"), call("OPTIONS"), commit=a.commit, origin=a.origin,
                         expected=json.loads(ROUTES.read_text(encoding="utf-8")))
    except httpx.HTTPError as exc:
        print("FAIL cannot reach the API:", type(exc).__name__)
        return 1
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   [{detail}]"))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
