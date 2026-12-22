"""Runs the RLS authorization matrix (tests/rls_live) and the anonymous-access checks (tests/test_live_database.py) against a DISPOSABLE local stack instead of a Supabase project:
PostgreSQL 16 with every repository migration applied + PostgREST + the local Auth stand-in (tests/local_db/stack.py).

    POSTGREST_BIN=/path/to/postgrest python scripts/run_rls_matrix_local.py

The password is a throw-away value for users that exist only in this temporary database. Nothing outside 127.0.0.1 is
contacted. Limits: the Auth stand-in is not Supabase Auth (GoTrue), and PostgREST's version may differ from Supabase's,
so a PASS shows the repository's SQL policies hold on this stack -- it is not a test of the hosted project."""
import os
import secrets
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from tests.local_db import stack as S  # noqa: E402


def main() -> int:
    missing = S.missing_requirement()
    if missing:
        print(f"BLOCKED: {missing}")
        return 2
    st = S.LocalStack().start()
    try:
        env = {**os.environ, "NEUROMAS_RLS_TEST_URL": st.url, "NEUROMAS_RLS_TEST_PUBLISHABLE_KEY": st.anon_key,
               "NEUROMAS_RLS_TEST_SECRET_KEY": st.secret_key, "NEUROMAS_TEST_PROJECT": "yes",
               "NEUROMAS_TEST_PASSWORD": "local-" + secrets.token_hex(8), "SUPABASE_URL": "",
               "LIVE_SUPABASE_URL": st.url, "LIVE_SUPABASE_ANON_KEY": st.anon_key,
               "HTTP_PROXY": "", "HTTPS_PROXY": "", "http_proxy": "", "https_proxy": "", "NO_PROXY": "127.0.0.1,localhost"}
        args = [sys.executable, "-m", "pytest", "tests/rls_live", "tests/test_live_database.py", "-q", "-p", "no:cacheprovider", "-rs", *sys.argv[1:]]
        return subprocess.run(args, cwd=BACKEND, env=env).returncode
    finally:
        st.stop()


if __name__ == "__main__":
    raise SystemExit(main())
