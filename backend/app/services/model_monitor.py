"""
Aggregate counts of what the research models did, to notice when they stop behaving as they did at release.

Only the model name, its version, the outcome and a reason code are counted: never an input value, a patient, a user
or any text a person wrote. Counts live in this process and start again with it, so with several workers each one
reports its own. A high share of inputs unlike the training data is the drift signal; no patient data is kept to
compute it.
"""
from __future__ import annotations

import threading
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

DRIFT_MIN_CALLS = 30       # fewer than this says nothing about a rate
DRIFT_SHARE = 0.10         # share of requests whose inputs were unlike anything in training
REASON_CODES = (           # (how the reason starts or what it contains, code)
    ("inputs unlike", "unfamiliar_inputs"), ("urgent warning signs", "urgent_warning_signs"),
    ("cannot tell what applies now", "unclear_context"), ("recognised symptoms", "too_little_information"),
    ("ambiguous", "ambiguous"),
    ("nothing specific stands out", "nothing_specific"), ("do not fit any one", "mixed_picture"), ("not confident", "not_confident"), ("needs ", "not_enough_data"),
    ("could not be measured", "poor_recording"),
)

_lock = threading.Lock()
_counts: dict[str, Counter] = {}
_versions: dict[str, str] = {}
_started = datetime.now(timezone.utc)
_muted: ContextVar[bool] = ContextVar("model_monitor_muted", default=False)


def reason_code(reason: str | None) -> str | None:
    if not reason:
        return None
    if " " not in reason:                  # already a code, such as model_unreadable
        return reason
    return next((code for part, code in REASON_CODES if part in reason), "other")


@contextmanager
def muted():
    """For the model page's sandbox: its made-up inputs would hide what real use looks like."""
    token = _muted.set(True)
    try:
        yield
    finally:
        _muted.reset(token)


def record(task: str, version: str | None, status: str | None, reason: str | None = None) -> None:
    if _muted.get() or status is None:
        return
    code = reason_code(reason)
    with _lock:
        counts = _counts.setdefault(task, Counter())
        counts["requests"] += 1
        counts[f"status:{status}"] += 1
        if code:
            counts[f"reason:{code}"] += 1
        if version:
            _versions[task] = version


def snapshot() -> dict:
    with _lock:
        models = []
        for task, counts in sorted(_counts.items()):
            total = counts["requests"]
            share = counts["reason:unfamiliar_inputs"] / total
            models.append({
                "model": task, "version": _versions.get(task), "requests": total,
                "outcomes": {k[7:]: n for k, n in counts.items() if k.startswith("status:")},
                "reasons": {k[7:]: n for k, n in counts.items() if k.startswith("reason:")},
                "unfamiliar_share": round(share, 3),
                "drift_warning": total >= DRIFT_MIN_CALLS and share > DRIFT_SHARE})
    return {"since": _started.isoformat(timespec="seconds"), "scope": "this server process", "models": models}


def reset() -> None:
    with _lock:
        _counts.clear()
        _versions.clear()
