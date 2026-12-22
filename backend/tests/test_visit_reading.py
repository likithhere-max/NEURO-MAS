"""Faults seen live while the visits of the invented patient were entered (23 Dec 2026)."""
import json
from pathlib import Path

import pytest

from app.rag import knowledge_retriever
from app.services import symptom_language
from app.services.clinical_rules import detect_emergency_detailed
from app.services.knowledge_base import get_knowledge_base

VISITS = json.loads((Path(__file__).parents[2] / "demo/krishna/visits.json").read_text())
LABELS = ("trouble finding words", "difficulty finding words", "memory loss", "confusion getting home", "difficulty with familiar tasks")


@pytest.mark.parametrize("day,text", VISITS)
def test_no_visit_is_an_emergency_whatever_label_the_reader_gives_it(day, text):
    for label in LABELS:
        if "words" in label and "word" not in text.lower():
            continue                                                       # the reader labels what is said, not something else
        for evidence in (text, *[x.strip() + "." for x in text.split(".") if x.strip()]):
            assert not detect_emergency_detailed([text], [{"text": label, "evidence": evidence}])["is_emergency"], (day, label, evidence)


@pytest.mark.parametrize("text", ["I have trouble finding words. It came on suddenly.", "Trouble finding words came on this morning.",
                                  "Trouble finding words came on over 20 minutes.", "My slurred speech came on over the last few hours.",
                                  "Trouble finding words came on slowly today."])
def test_words_that_came_on_now_stay_an_emergency(text):
    assert detect_emergency_detailed([text], [{"text": "trouble finding words", "evidence": text}])["is_emergency"]


def _supported(query):
    found = [{"disease_id": d["disease_id"], "preferred_name": d["preferred_name"], "retrieval_score": 0.6, "retrieval_method": "semantic_embedding"}
             for d in get_knowledge_base().list_all()]
    return [c["preferred_name"] for c in knowledge_retriever._finish(found, query, [], 16)["candidates"]]


def test_last_week_is_not_a_shared_symptom_and_repeated_questions_are():
    assert _supported("This week was the same as last week.") == []
    assert _supported("I still repeat some questions. It is the same as last week.") == ["Alzheimer's disease"]


def test_the_order_of_the_steps_is_not_walking():
    names = lambda t: {m.symptom for m in symptom_language.analyse(t)}
    assert "walking_difficulty" not in names("trouble remembering the order of the steps trouble remembering the order of the steps")
    assert "walking_difficulty" in names("my steps are getting slower") and "walking_difficulty" in names("trouble with steps")


def test_only_known_symptoms_are_called_first_reported():
    from app.services import symptom_history as h
    v = lambda day, *names: {"assessed_at": day, "symptoms": [{"name": n, "status": "present"} for n in names], "said": h.said("")}
    s = h.series(v("2026-10-09", "word finding trouble"), [v("2026-10-05", "sleep well", "daughter reminds about appointments"), v("2026-10-01", "forgetting names")])
    assert [x["symptom"] for x in s["first_reported"]] == ["word-finding difficulty"]
    assert {x["phrase"] for x in s["other_phrases"]} == {"sleep well", "daughter reminds about appointments"}
