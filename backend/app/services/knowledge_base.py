"""
Neurological disease knowledge base service.

Loads the curated, source-tagged disease records (backend/data/diseases_curated.json)
and provides simple lexical retrieval over them.

HONESTY NOTE: this is a keyword/overlap scoring "RAG-lite" implementation, not
a vector-embedding semantic search. It is explicitly labeled as a retrieval
PROTOTYPE. Swapping in a real embedding model + pgvector/Qdrant is listed as
a "SHOULD HAVE" in the roadmap (see docs/ROADMAP.md) -- doing so would only
change retrieval quality, not the contract this service exposes.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "diseases_curated.json"

_WORD_RE = re.compile(r"[a-z0-9]+")

# Phase 3 (D06): function words carry no symptom information. Before this filter they were counted in BOTH the overlap
# and the denominator of the lexical score, so "the and of in my a to" matched Alzheimer's, essential tremor and meningitis
# with score 0.857 (->confidence 0.64) and "I have a tremor in my hand" gave epilepsy 0.286 from the words "a" and "in" alone.
# Plain English grammar words only -- no medical content, and negations ("no", "not", "without") are deliberately KEPT.
STOPWORDS = frozenset(
    "a an the and or but if so as of in on at to for from by with about into over under again then than too very can will just "
    "i me my mine we us our you your he him his she her it its they them their this that these those is am are was were be been "
    "being have has had do does did having doing there here when where which who whom what how all any both each few more most "
    "other some such own same also would should could may might shall".split())


# Words that appear in ordinary questions and say nothing about which condition is meant.
_GENERIC = frozenset("s disease disorder syndrome condition symptom symptoms tell explain mean means why next get got "
                     "feel feeling problem problems risk factor factors system consider considered increased my".split())


def _tokenize(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower())) - STOPWORDS


PROPOSALS_PATH = DATA_PATH.parent / "kb_proposals" / "2026-12-22.json"


def apply_proposals(diseases: list[dict[str, Any]], proposals: dict) -> list[dict[str, Any]]:
    """Returns a NEW list: proposed entries appended (marked by their review_status) and amendments' symptoms added.
    The input list is not modified. Unknown ids in amendments are ignored."""
    out = [dict(d) for d in diseases]
    by_id = {d["disease_id"]: d for d in out}
    for e in proposals.get("new_entries", []):
        if e["disease_id"] not in by_id:
            out.append(dict(e))
            by_id[e["disease_id"]] = out[-1]
    for a in proposals.get("amendments", []):
        d = by_id.get(a["disease_id"])
        if d is not None:
            d["symptoms"] = list(d.get("symptoms") or []) + [s for s in a.get("add_symptoms", []) if s not in (d.get("symptoms") or [])]
            d["source_urls"] = list(d.get("source_urls") or []) + [u for u in a.get("source_urls", []) if u not in (d.get("source_urls") or [])]
            d["pending_amendment"] = a.get("review_status", "PENDING_CLINICIAN_REVIEW")
    return out


class KnowledgeBaseService:
    def __init__(self, path: Path = DATA_PATH, proposals_path: Path | None = None):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.meta = raw.get("_meta", {})
        self.diseases: list[dict[str, Any]] = raw.get("diseases", [])
        if proposals_path is not None:        # research only: never on in production (KB_INCLUDE_PROPOSALS defaults false)
            self.diseases = apply_proposals(self.diseases, json.loads(proposals_path.read_text(encoding="utf-8")))
            self.meta = {**self.meta, "includes_unreviewed_proposals": str(proposals_path.name)}
        self._by_id = {d["disease_id"]: d for d in self.diseases}

        # Precompute a bag-of-words index per disease for lexical retrieval.
        self._index: dict[str, set[str]] = {}
        # Symptom vocabulary only (2026-12-22 audit F9): the listed symptoms. The names, the definition and
        # the red-flag checklist used to be indexed too, so words such as "one", "minutes" or "side" were reported as
        # "matched symptoms" although they describe the condition, not a symptom the patient shares with it.
        self._symptom_index: dict[str, set[str]] = {}
        for d in self.diseases:
            blob = " ".join(
                [
                    d.get("preferred_name", ""),
                    " ".join(d.get("synonyms", []) or []),
                    " ".join(d.get("symptoms", []) or []),
                    d.get("definition", ""),
                    " ".join(d.get("red_flags", []) or []),
                ]
            )
            self._index[d["disease_id"]] = _tokenize(blob)      # kept for question retrieval (chat), not symptom matching
            self._symptom_index[d["disease_id"]] = _tokenize(" ".join(d.get("symptoms", []) or []))

    def symptom_terms(self, disease_id: str) -> set[str]:
        """Content words of the condition's listed symptoms (what a shared symptom can be read from)."""
        return set(self._symptom_index.get(disease_id, set()))

    def get(self, disease_id: str) -> dict[str, Any] | None:
        return self._by_id.get(disease_id)

    def list_all(self) -> list[dict[str, Any]]:
        return self.diseases

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for d in self.diseases:
            idx = self._index[d["disease_id"]]
            overlap = q_tokens & idx
            if not overlap:
                continue
            score = len(overlap) / max(len(q_tokens), 1)
            scored.append((score, d))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [d for _, d in scored[:top_k]]

    def retrieve_for_question(self, question: str, top_k: int = 2) -> list[dict[str, Any]]:
        """Entries relevant to a free-text question: a named condition first, otherwise rare shared words.
        Returns nothing when the match is weak, so the chat never cites an unrelated entry."""
        q = _tokenize(question) - _GENERIC
        if not q:
            return []
        scored = []
        for d in self.diseases:
            names = [d.get("preferred_name", ""), *(d.get("synonyms") or [])]
            named = any((t := _tokenize(n) - _GENERIC) and t <= q for n in names)
            weight = sum(1 / sum(w in ix for ix in self._index.values()) for w in q & self._index[d["disease_id"]])
            score = weight + (10 if named else 0)
            if score >= 0.6:
                scored.append((score, d))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [d for _, d in scored[:top_k]]

    def match_symptoms(self, symptom_terms: list[str], top_k: int = 5) -> list[dict[str, Any]]:
        """Return diseases ranked by symptom-term overlap, with the overlap
        score attached as `_match_score` and `_matched_terms` for evidence.

        _match_score = |Q ∩ S_d| / |Q|: the share of the reported content words that occur in condition d's listed
        symptoms (Q = content words of the reported symptoms, S_d = content words of d's symptom list). It answers "how
        much of what was reported does this profile contain", is in [0, 1], and is not a probability. Alternatives
        (Dice, Jaccard) penalise long symptom lists instead; without labelled evidence that either ranks better, the
        existing definition is kept (audit 2026-12-22).
        """
        q_tokens: set[str] = set()
        for term in symptom_terms:
            q_tokens |= _tokenize(term)
        if not q_tokens:
            return []
        results = []
        for d in self.diseases:
            idx = self._symptom_index[d["disease_id"]]
            overlap = q_tokens & idx
            if not overlap:
                continue
            score = len(overlap) / max(len(q_tokens), 1)
            enriched = dict(d)
            enriched["_match_score"] = round(score, 3)
            enriched["_matched_terms"] = sorted(overlap)
            results.append(enriched)
        results.sort(key=lambda d: d["_match_score"], reverse=True)
        return results[:top_k]


@lru_cache
def get_knowledge_base() -> KnowledgeBaseService:
    from app.core.config import get_settings
    include = bool(getattr(get_settings(), "kb_include_proposals", False))
    return KnowledgeBaseService(proposals_path=PROPOSALS_PATH if include else None)
