"""Third unseen set (22 Dec 2026, evening): 72 retrieval texts and 120 explanation sentences, written by a separate AI agent
from a written brief only (no code access; no clinician checked the labels). Files, hashes and this scoring were committed
before the first run. After any change made because of a result here, the same cases are development data.

    python scripts/holdout_eval_v3.py synthesis|retrieval|synthesis2|synthesis3 --json out.json

synthesis2: a fourth set by the same author (120 new sentences), written after the checker had been improved on the third and
without sight of the code; the checker was committed (2e78a20) before that file existed in the repository.
synthesis3: a fifth set (120 sentences written the way a model that was told to reuse the items' words would), after the checker
became a whitelist. Committed before its first run; last change of the checker is the commit before it.

Synthesis: the rule checker `ai_synthesis.check_sentence` must accept faithful and refuse unfaithful sentences. S-003, S-004,
S-079 and S-080 reuse wording of the brief, so totals are also given without them. Retrieval: offline word search only."""
import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.holdout_eval import frac  # noqa: E402

DIR = ROOT / "data" / "synthetic" / "holdout_2026_12_22_v3"
OVERLAP = {"S-003", "S-004", "S-079", "S-080"}


def synthesis(path=DIR / "synthesis_holdout.json") -> dict:
    from app.services.ai_synthesis import SERIOUS, check_sentence
    rows = []
    for c in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        fault = check_sentence(c["sentence"]["text"], c["sentence"]["refs"], c["items"], c["facts"])
        rows.append({"id": c["id"], "label": c["label"], "fault": c["fault"], "found": fault, "serious": fault in SERIOUS,
                     "ok": (fault is None) == (c["label"] == "faithful")})

    def totals(rs):
        good, bad = [r for r in rs if r["label"] == "faithful"], [r for r in rs if r["label"] == "unfaithful"]
        cats = sorted({r["fault"] for r in bad})
        return {"faithful_wrongly_refused": frac(sum(not r["ok"] for r in good), len(good)),
                "unfaithful_passed": frac(sum(not r["ok"] for r in bad), len(bad)),
                "caught_by_category": {k: f"{sum(r['ok'] for r in bad if r['fault'] == k)}/{sum(r['fault'] == k for r in bad)}" for k in cats}}
    return {"all": totals(rows), "without_brief_overlap": totals([r for r in rows if r["id"] not in OVERLAP]), "rows": rows}


def synthesis2() -> dict:
    out = synthesis(DIR.parent / "holdout_2026_12_22_v4" / "synthesis_holdout_2.json")
    return {"all": out["all"], "rows": out["rows"]}


def synthesis3() -> dict:
    out = synthesis(DIR.parent / "holdout_2026_12_22_v5" / "synthesis_holdout_3.json")
    return {"all": out["all"], "rows": out["rows"]}


def retrieval() -> dict:
    from app.rag import knowledge_retriever as kr
    from app.services import clinical_text

    def offline(*_a, **_k):
        raise RuntimeError("offline")
    kr._semantic_search_sync = offline
    rows = []
    for c in json.loads((DIR / "retrieval_holdout_3.json").read_text(encoding="utf-8"))["cases"]:
        r = asyncio.run(kr.match_symptom_profile([clinical_text.current_text(c["text"])], []))
        names = [x["preferred_name"] for x in r["candidates"]]
        hit = next((i for i, n in enumerate(names) if any(e.casefold() in n.casefold() for e in c["expected"])), None)
        rows.append({"id": c["id"], "kind": c["kind"], "expected": c["expected"], "found": names, "rank": hit, "no_match": r["no_match"]})
    pos, neg = [r for r in rows if r["kind"] == "positive"], [r for r in rows if r["kind"] != "positive"]
    at = lambda k: frac(sum(r["rank"] is not None and r["rank"] < k for r in pos), len(pos))
    miss = Counter(r["expected"][0] for r in pos if r["rank"] is None or r["rank"] > 2)
    return {"method": "lexical (no embedding access)", "top1": at(1), "top3": at(3), "recall_at_5": at(5),
            "nothing_listed_on_positive": frac(sum(r["no_match"] for r in pos), len(pos)),
            "no_match_specificity": frac(sum(r["no_match"] for r in neg), len(neg)),
            "false_candidate_by_kind": {k: f"{sum(not r['no_match'] for r in neg if r['kind'] == k)}/{sum(r['kind'] == k for r in neg)}" for k in sorted({r["kind"] for r in neg})},
            "missed_top3": dict(miss), "rows": rows}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("part", choices=["synthesis", "retrieval", "synthesis2", "synthesis3"])
    ap.add_argument("--json")
    a = ap.parse_args()
    out = {"synthesis": synthesis, "retrieval": retrieval, "synthesis2": synthesis2, "synthesis3": synthesis3}[a.part]()
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
