"""
Retrieval of candidate conditions from the curated neurological knowledge base.

Normal path: Gemini embeddings + Supabase pgvector (`match_knowledge_chunks`, cosine distance). Fallback: the lexical
matcher in app/services/knowledge_base.py, used automatically when the embedding API or the database is unreachable or
external processing is not permitted for this patient.

What the numbers mean (2026-12-22 audit, F6-F9; see docs/MATH_AUDIT.md):
  similarity      semantic path: cosine similarity s = 1 - cosine_distance(query, entry) between the embedding of the
                  reported symptoms and the embedding of the entry. Range [-1, 1], in practice [0.6, 0.8] for any
                  neurological text with this model, so differences of a few hundredths are not meaningful.
                  lexical path: weighted share of the reported words and symptom concepts found in the entry's symptom
                  list (lexical_scores; 22 Dec 2026, previously the unweighted share of words).
                  It is a closeness-of-wording score. It is NOT a probability, a likelihood or a diagnostic confidence.
  confidence      LEGACY field kept for API compatibility and for the unchanged safety gate: 0.75 * clip(similarity,0,1).
                  The 0.75 is an unvalidated constant whose only effect is to keep autonomous-action gates conservative;
                  it is never shown as a measure of anything.

Changes from the previous version (each a defect found in the audit):
  * Support requirement (F7): a candidate is listed only if at least one CURRENT reported symptom is shared with its
    listed symptoms, either as a content word or as the same symptom concept (symptom_language). Candidates that are
    merely similar in wording are returned separately as `unsupported_candidates` and never reach the consensus, the
    risk agent or the patient. When none is supported the result is an explicit no-match, not five weak guesses.
  * The +0.15 "already in the record" prior is removed from the score (F6): a recorded diagnosis is not evidence from
    today's symptoms and must not reorder candidates. It is reported as `in_patient_record`.
  * matched_terms are computed against the entry's SYMPTOM list only (F9), never its definition or red flags.
  * More entries are retrieved (MATCH_COUNT) before filtering so that the support requirement does not silently drop a
    supported condition that happened to rank sixth.
"""
from __future__ import annotations

import asyncio
import math
import logging
import re
from functools import lru_cache

from app.ai.gemini_service import embed_text
from app.core.supabase_client import get_supabase_admin_client
from app.services import lay_terms, symptom_language
from app.services.knowledge_base import STOPWORDS, get_knowledge_base

logger = logging.getLogger("neuromas.rag")

# Unvalidated scaling kept ONLY for the legacy `confidence` field consumed by the safety gate (see module docstring).
LEGACY_CONFIDENCE_SCALE = 0.75
MAX_HEURISTIC_CONFIDENCE = LEGACY_CONFIDENCE_SCALE      # old name, still imported elsewhere
MATCH_COUNT = 10            # entries fetched before the support filter (the knowledge base holds 16-17)
SCORE_KIND_SEMANTIC = "cosine_similarity_of_embeddings"
SCORE_KIND_LEXICAL = "share_of_reported_words_in_symptom_list"
SCORE_LABEL = "similarity score (closeness of wording, 0-1; not a probability)"

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set[str]:
    return set(_WORD_RE.findall(re.sub(r"\bhay[ -]fever\b", "hayfever", text.lower()))) - STOPWORDS


def _concepts(text: str, present_only: bool = True) -> set[str]:
    return {m.symptom for m in symptom_language.analyse(text) if not present_only or m.status == "present"}


@lru_cache(maxsize=None)
def _entry_concepts(disease_id: str) -> frozenset[str]:
    d = get_knowledge_base().get(disease_id) or {}
    # each listed symptom on its own, so one entry's wording cannot negate the next
    found: set[str] = set()
    for s in d.get("symptoms") or []:
        found |= _concepts(str(s), present_only=False)
    return frozenset(found)


# Words that occur in symptom lists but do not by themselves name a symptom: body parts, sides, time and quantity words,
# and generic nouns. Sharing ONLY such words ("time", "one", "face", "movements") is not a shared symptom (evaluation
# 2026-12-22: "check my appointment time" matched Alzheimer's disease on "time"). They still count in the lexical
# score, which is unchanged; they just cannot be the sole support for showing a candidate.
NON_SYMPTOM_WORDS = frozenset("""
face eye eyes eyelid eyelids mouth lip lips jaw cheek tongue throat neck head forehead temple shoulder arm arms elbow
wrist hand hands finger fingers thumb chest back hip leg legs knee ankle foot feet toe toes side sides body limb limbs
left right both one two half time times day days week weeks month months year years minute minutes hour hours second
seconds onset sudden severe mild moderate episode episodes attack attacks problem problems difficulty difficulties change
changes loss ear ears muscle muscles light lights later stages stage early late movement movements activity rest symptoms symptom sensory psychic signs
patient patients many less like small short usually typical typically cases disease disorder within between finding
amounts pattern term suggestive couple place 1 last lasts lasting
""".split())       # last two lines, 22 Dec 2026: filler of the entries' own prose ("in many patients", "shock-like")


_SUFFIX = re.compile(r"(?:ness|ings?|edly|ed|ly|es|s|y)$")


def _stem(word: str) -> str:
    """Crude suffix strip for SUPPORT only (weak~weakness, droops~drooping, jerky~jerking). Never shortens below 4
    letters. The lexical score keeps exact words."""
    st = _SUFFIX.sub("", word)
    return st if len(st) >= 4 else word


_NON_SYMPTOM_STEMS = frozenset(_stem(w) for w in NON_SYMPTOM_WORDS)


def _support(c: dict, query: str) -> dict:
    """Evidence that the candidate shares a reported, current symptom. Pure function of the query and the entry."""
    kb = get_knowledge_base()
    q_words, entry_words = _tokenize(query), kb.symptom_terms(c["disease_id"])
    terms = sorted(q_words & entry_words)
    # 22 Dec 2026: plus everyday wording for the entry's clinical terms ("eyelids droop" ~ ptosis), see lay_terms.py
    concepts = sorted((_concepts(query) & _entry_concepts(c["disease_id"]))
                      | (lay_terms.in_text(query) & lay_terms.in_entry(kb.get(c["disease_id"]) or {})))
    entry_stems = {_stem(w) for w in entry_words}
    c["matched_terms"] = terms
    c["matched_concepts"] = concepts
    c["supporting_terms"] = sorted({w for w in q_words if _stem(w) in entry_stems
                                    and w not in NON_SYMPTOM_WORDS and _stem(w) not in _NON_SYMPTOM_STEMS})
    c["supported"] = bool(c["supporting_terms"] or concepts)
    return c


def lexical_scores(query: str) -> list[tuple[dict, float, float]]:
    """(entry, score, plain share) for every entry with anything in common with the query. Lexical fallback only.

    Units u of the query: its content words plus the concepts it expresses (symptom_language and lay_terms).
        score(d) = sum of w(u) over units found in d's symptom list / sum of w(u) over ALL units of the query,   in [0, 1]
        w(u) = ln(1 + N / max(df(u), 1))        N = entries, df = entries whose symptom list holds u
    w is the standard inverse-document-frequency weight: a unit found in one entry says more than one found in most.
    Words that name no symptom by themselves (NON_SYMPTOM_WORDS) are left out of both sums. Before 22 Dec 2026 every word
    counted the same, so "arm", "side" or "sudden" outranked the one specific word (12 of 29 holdout misses were ranking).
    The plain share |Q & S_d| / |Q| is the previous score; it still caps the legacy gate value."""
    kb = get_knowledge_base()
    entries = kb.list_all()
    words = _tokenize(query)
    q_words = {w for w in words if w not in NON_SYMPTOM_WORDS}
    spoken, lay = _concepts(query), lay_terms.in_text(query)
    units = {("word", w) for w in q_words} | {("concept", c) for c in spoken} | {("lay", c) for c in lay}
    if not words:
        return []
    of = {d["disease_id"]: ({("word", w) for w in kb.symptom_terms(d["disease_id"])}
                            | {("concept", c) for c in _entry_concepts(d["disease_id"])}
                            | {("lay", c) for c in lay_terms.in_entry(d)}) for d in entries}
    n = len(entries)
    weight = {u: math.log(1 + n / max(sum(u in have for have in of.values()), 1)) for u in units}
    total = math.fsum(sorted(weight.values()))
    out = []
    for d in entries:
        shared = units & of[d["disease_id"]]
        plain = len(words & kb.symptom_terms(d["disease_id"])) / len(words)
        if not shared and not plain:
            continue
        out.append((d, math.fsum(sorted(weight[u] for u in shared)) / total if total else 0.0, plain))
    out.sort(key=lambda x: (-x[1], -x[2], x[0]["preferred_name"].casefold()))
    return out


def _semantic_search_sync(query: str, top_k: int) -> list[dict]:
    query_vector = embed_text(query, task_hint="search query")
    admin = get_supabase_admin_client()
    result = admin.rpc(
        "match_knowledge_chunks",
        {"query_embedding": query_vector, "match_count": top_k},
    ).execute()
    candidates = []
    for row in result.data:
        candidates.append({
            "disease_id": row["disease_id"],
            "preferred_name": row["preferred_name"],
            "icd10_codes": row.get("icd10_codes", []) or [],
            "red_flags": row.get("red_flags", []) or [],
            "source_urls": row.get("source_urls", []) or [],
            "retrieval_score": round(float(row["similarity"]), 3),
            "retrieval_method": "semantic_embedding",
        })
    return candidates


def legacy_gate_value(similarity: float) -> float:
    """0.75 * clip(similarity, 0, 1), rounded DOWN to 2 decimals (math audit 2026-12-22).
    It is compared with the 0.6 autonomy gate. Ordinary rounding could lift a value just under the gate over it
    (0.5999 -> 0.60, i.e. similarity 0.7999 passing a gate meant for >= 0.8); rounding down never can. The 1e-9 guard
    keeps exact products such as 0.8 * 0.75 = 0.6000000000000001 from being cut to 0.59 by float error."""
    s = _finite(similarity)
    if s is None:
        return 0.0                 # not a number (NaN from a zero vector, inf, None): never counts toward the gate
    v = min(max(s, 0.0), 1.0) * LEGACY_CONFIDENCE_SCALE
    return math.floor(v * 100 + 1e-9) / 100


def _finite(x) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _apply_confidence(candidates: list[dict], known_conditions: list[str]) -> list[dict]:
    """Attach the display score and the legacy gate value. Ordering = similarity only (no history prior)."""
    for c in candidates:
        s = _finite(c.get("retrieval_score"))
        if s is None:              # math audit 2026-12-22: a non-finite score is invalid, not "highest" and not a crash
            c["score_invalid"] = True
            c["supported"] = False
            s = 0.0
        c["similarity"] = round(s, 3)
        c["score_kind"] = SCORE_KIND_SEMANTIC if c.get("retrieval_method") == "semantic_embedding" else SCORE_KIND_LEXICAL
        c["score_label"] = SCORE_LABEL
        # The autonomy gate never becomes easier to pass through a change of the lexical score: capped by the old score.
        legacy = legacy_gate_value(min(s, c.pop("gate_ceiling", s)))
        c["confidence"] = legacy                 # legacy key: safety gate / API compatibility only
        c["retrieval_confidence"] = legacy
        c["in_patient_record"] = c["preferred_name"] in known_conditions or c["disease_id"] in known_conditions
        c["history_prior_applied"] = False
    # stable order: similarity, then name, so equal scores never flip between runs
    candidates.sort(key=lambda c: (-c["similarity"], c["preferred_name"].casefold()))
    return candidates


def _finish(candidates: list[dict], query: str, known: list[str], top_k: int) -> dict:
    ranked = _apply_confidence([_support(c, query) for c in candidates], known)
    supported = [c for c in ranked if c["supported"]][:top_k]
    unsupported = [c for c in ranked if not c["supported"]][:top_k]
    for c in unsupported:
        c["rejected_reason"] = ("invalid similarity value (not a finite number)" if c.get("score_invalid") else
                                "no current reported symptom in common with the entry's symptom list (wording similarity only)")
    return {"candidates": supported, "unsupported_candidates": unsupported, "no_match": not supported,
            "query_used": query}


async def match_symptom_profile(symptom_terms: list[str], known_conditions: list[str], top_k: int = 5) -> dict:
    """Candidates with evidence, plus the rejected ones and an explicit no-match flag. Never raises."""
    query = " ".join(t for t in symptom_terms if t)
    if not query.strip():
        return {"candidates": [], "unsupported_candidates": [], "no_match": True, "query_used": ""}
    try:
        found = await asyncio.to_thread(_semantic_search_sync, query, max(top_k, MATCH_COUNT))
        if found:
            return _finish(found, query, known_conditions, top_k)
    except Exception as exc:
        logger.warning("semantic_search_failed_falling_back_to_lexical error=%s", type(exc).__name__)

    candidates = [
        {
            "disease_id": d["disease_id"],
            "preferred_name": d["preferred_name"],
            "icd10_codes": d.get("icd10_codes", []) or [],
            "red_flags": d.get("red_flags", []) or [],
            "source_urls": d.get("source_urls", []) or [],
            "retrieval_score": round(score, 3),
            "gate_ceiling": plain,
            "retrieval_method": "lexical_fallback",
        }
        for d, score, plain in lexical_scores(query)
    ]
    return _finish(candidates, query, known_conditions, top_k)


async def match_symptoms(symptom_terms: list[str], known_conditions: list[str], top_k: int = 5) -> list[dict]:
    """Backwards-compatible: the supported candidates only."""
    return (await match_symptom_profile(symptom_terms, known_conditions, top_k))["candidates"]
