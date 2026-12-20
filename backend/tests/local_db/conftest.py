"""Fixtures: one local database stack and one real API server (uvicorn) per test module."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import time

import httpx
import pytest

from tests.local_db import stack as S

BACKEND = pathlib.Path(__file__).resolve().parents[2]
_missing = S.missing_requirement()
collect_ignore_glob: list[str] = []


def start_api(stack: S.LocalStack, **extra: str):
    port = S.free_port()
    env = {**os.environ, **S.app_environment(stack), "ENVIRONMENT": "development", "GEMINI_API_KEY": "",
           "NOTIFICATION_CHANNEL": "none", "SERVER_CONTROLLED_RESULTS": "true", "RATE_LIMIT_REDIS_URL": "", "AUTH_RATE_LIMIT_PER_MINUTE": "10000",
           "WORKFLOW_RATE_LIMIT_PER_MINUTE": "10000", "CHAT_RATE_LIMIT_PER_MINUTE": "10000",
           "HTTP_PROXY": "", "HTTPS_PROXY": "", "ALL_PROXY": "", "NO_PROXY": "127.0.0.1,localhost",
           "http_proxy": "", "https_proxy": "", "all_proxy": "", "no_proxy": "127.0.0.1,localhost", **extra}
    log = open(os.path.join(stack.work, f"api-{port}.log"), "w+")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(300):
        if proc.poll() is not None:
            break
        try:
            if httpx.get(f"{url}/health", timeout=1, trust_env=False).status_code == 200:
                return proc, url, log
        except httpx.HTTPError:
            time.sleep(0.2)
    log.seek(0)
    proc.kill()
    raise RuntimeError("API did not start: " + log.read()[-3000:])


@pytest.fixture(scope="module")
def local_stack():
    if _missing:
        pytest.skip(f"local database tests need: {_missing}")
    stack = S.LocalStack().start()
    yield stack
    stack.stop()


@pytest.fixture(scope="module")
def api(local_stack):
    proc, url, log = start_api(local_stack)
    client = httpx.Client(base_url=url, timeout=60, trust_env=False)
    client.log_file = log
    yield client
    client.close()
    proc.terminate()
    proc.wait(timeout=10)
