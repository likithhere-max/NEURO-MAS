"""
Medicine data YOU supply: a daily-dose reference and a brand-name list. The project ships neither, because both must
come from a named source. This module only checks their shape, provenance, version and age.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("neuromas.medfiles")
DEFAULT_MAX_AGE_DAYS = 365
_NAME = re.compile(r"[a-z][a-z0-9 \-]{2,60}")


def _read(path: str) -> tuple[dict | None, str | None]:
    try:
        raw = Path(path).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict):
            return None, None
        return data, hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError):
        return None, None


def _text(value) -> str:
    return str(value or "").strip()


def dose_reference_info(path: str, today: date | None = None) -> dict:
    """status: not_configured | invalid | undated | outdated | current. Only 'current' can support 'within_reference'."""
    if not path:
        return {"status": "not_configured"}
    data, digest = _read(path)
    if data is None or not isinstance(data.get("entries"), list):
        return {"status": "invalid"}
    entries = data["entries"]
    usable = [e for e in entries if isinstance(e, dict) and _text(e.get("ingredient")) and _text(e.get("source"))
              and _text(e.get("reviewed_by")) and isinstance(e.get("max_daily_mg"), (int, float))
              and not isinstance(e.get("max_daily_mg"), bool) and 0 < e["max_daily_mg"] < 1e6]
    names = [_text(e["ingredient"]).lower() for e in usable]
    info = {"sha256": digest, "version": _text(data.get("version")) or None, "reviewed_at": data.get("reviewed_at"),
            "entries": len(usable), "rejected_entries": len(entries) - len(usable),
            "duplicated_ingredients": sorted({n for n in names if names.count(n) > 1})}
    if not usable:
        return {**info, "status": "invalid"}
    try:
        reviewed = date.fromisoformat(str(data["reviewed_at"]))
        max_age = float(data.get("max_age_days", DEFAULT_MAX_AGE_DAYS))
    except (KeyError, ValueError, TypeError):
        return {**info, "status": "undated"}
    today = today or date.today()
    if not info["version"] or reviewed > today:
        return {**info, "status": "undated"}
    return {**info, "status": "outdated" if (today - reviewed).days > min(max_age, 730) else "current"}


@lru_cache(maxsize=4)
def _brands(path: str, mtime_ns: int) -> dict[str, frozenset[str]]:
    data, _ = _read(path)
    if not data or not all(_text(data.get(k)) for k in ("version", "source", "reviewed_by")) \
            or not isinstance(data.get("brands"), dict):
        logger.warning("brand_file_ignored: it needs version, source, reviewed_by and a brands object")
        return {}
    out = {}
    for brand, parts in data["brands"].items():
        key = _text(brand).lower()
        parts = [_text(p).lower() for p in parts] if isinstance(parts, list) else []
        if _NAME.fullmatch(key) and parts and all(_NAME.fullmatch(p) for p in parts):
            out[key] = frozenset(parts)
    return out


def supplied_brands(path: str) -> dict[str, frozenset[str]]:
    try:
        return _brands(path, Path(path).stat().st_mtime_ns) if path else {}
    except OSError:
        return {}
