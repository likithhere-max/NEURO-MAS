"""
Optional trained diagnostic model (ml/training/diagnosis.py). Off unless DIAGNOSIS_MODEL_PATH points to a run folder.

It is used only when the file matches the hash in its model card and was trained on data declared real. Its output is
shown next to the knowledge-base retrieval as a research signal; it never feeds the risk or consensus scores.
"""
from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path

from app.ml.safe_load import restricted_joblib_load

logger = logging.getLogger("neuromas.diagnosis_model")


@lru_cache(maxsize=8)
def load(folder: str) -> tuple[dict | None, str | None]:
    """(bundle, None) or (None, reason it cannot be used)."""
    try:
        path = Path(folder) / "model.joblib"
        card = json.loads((Path(folder) / "model_card.json").read_text(encoding="utf-8"))
        if hashlib.sha256(path.read_bytes()).hexdigest() != card.get("model_sha256"):
            return None, "model_file_does_not_match_its_card"
        bundle = restricted_joblib_load(path)
    except Exception as exc:
        logger.warning("diagnosis_model_unusable error=%s", type(exc).__name__)
        return None, "model_unreadable"
    if bundle.get("data_kind") != "real":
        return None, "model_trained_on_synthetic_data_is_never_used_for_patients"
    return bundle, None
