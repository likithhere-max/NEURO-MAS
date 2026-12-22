"""Where does each retrieval miss happen? (first holdout; it is development data from 22 Dec 2026 on)

For every positive case whose expected condition is not in the top 3, the FIRST stage that loses it:
  kb_coverage   the condition is not in the live knowledge base
  extraction    the full text would support the condition, but the text handed to retrieval does not (clause dropped)
  vocabulary    even the full text shares no usable word or concept with the entry (lay words against medical terms).
                The support filter then also hides the condition from EMBEDDING retrieval, however well it ranked there.
  ranking       supported and retrieved, but placed 4th or lower
    python scripts/retrieval_failure_analysis.py [--json out.json]"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def analyse(cases: list[dict]) -> list[dict]:
    import app.rag.knowledge_retriever as kr
    from app.services.knowledge_base import get_knowledge_base
    from scripts.research_eval_2026_12_22 import run_case
    seen: list[str] = []
    orig = kr._finish

    def spy(candidates, query, known, top_k):
        seen.append(query)
        return orig(candidates, query, known, top_k)
    kr._finish = spy
    rows = []
    try:
        for c in cases:
            if c["kind"] != "positive":
                continue
            seen.clear()
            r = await run_case(c)
            query, exp = (seen[0] if seen else ""), c["expect"]
            in_kb = get_knowledge_base().get(exp) is not None
            sup_q = in_kb and kr._support({"disease_id": exp}, query)["supported"]
            sup_t = in_kb and kr._support({"disease_id": exp}, c["text"])["supported"]
            stage = ("ok" if r["top3"] else "kb_coverage" if not in_kb else "ranking" if sup_q else
                     "extraction" if sup_t else "vocabulary")
            rows.append({"id": c["id"], "expect": exp, "stage": stage, "supported": bool(sup_q),
                         "rank": r["top5"].index(exp) + 1 if exp in r["top5"] else None, "top3": r["top"], "query": query})
    finally:
        kr._finish = orig
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    from scripts import ai_verification_eval as hv
    from app.core.config import get_settings
    get_settings().gemini_api_key = ""
    hv._quiet_agents()
    cases = json.loads((ROOT / "data/synthetic/holdout_2026_12_22/retrieval_holdout.json").read_text())["cases"]
    rows = asyncio.run(analyse(cases))
    out = {"n": len(rows), "stages": dict(Counter(r["stage"] for r in rows)),
           "expected_supported": f"{sum(r['supported'] for r in rows)}/{len(rows)}",
           "ceiling_note": "a case whose condition is not 'supported' cannot be found by ANY retriever, embeddings included",
           "rows": rows}
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    for r in rows:
        if r["stage"] != "ok":
            print(r["id"], r["expect"], r["stage"], r["rank"], "|", r["query"][:150])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
