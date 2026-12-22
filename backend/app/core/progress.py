"""Per-request progress listener. The orchestrator emits; a streaming route listens. Events carry only the step
name, agent name and status -- never patient data."""
from __future__ import annotations

import contextlib
import contextvars
from typing import Callable, Iterator

_listener: contextvars.ContextVar[Callable[[dict], None] | None] = contextvars.ContextVar("neuromas_progress", default=None)


@contextlib.contextmanager
def listen(callback: Callable[[dict], None]) -> Iterator[None]:
    token = _listener.set(callback)
    try:
        yield
    finally:
        _listener.reset(token)


def emit(event: str, detail: dict | None = None) -> None:
    cb = _listener.get()
    if cb is None:
        return
    safe = {k: str(v) for k, v in (detail or {}).items() if k in ("agent", "status", "duration_ms")}
    with contextlib.suppress(Exception):   # progress must never break a workflow
        cb({"event": event, **safe})


def stage(name: str, status: str) -> None:
    """A step of the run that is not an agent (reading, rule checks, AI review, explanation). Same rule: names only."""
    emit("stage", {"agent": name, "status": status})
