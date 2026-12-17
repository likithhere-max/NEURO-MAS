"""
The readers compared on a benchmark file. `final` is the one the app ships; the others show what each part adds.

    python -m ml.research.symptom_ablation data/benchmarks/symptom_sealed_v1.jsonl --out <file.json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.preprocessing import MultiLabelBinarizer

from app.services import symptom_features, symptom_language
from ml.research import independent
from ml.research.symptom_benchmark import current, load, score
from ml.synthetic.spec import SYMPTOMS

HPO = Path(__file__).resolve().parents[2] / "data" / "benchmarks" / "hpo_terms_build.json"


def legacy(text: str) -> dict[str, str]:
    return {k: "present" if v else "denied" for k, v in symptom_features.legacy_mentions(text).items()}


def no_context(text: str) -> dict[str, str]:
    return {m.symptom: "present" for m in symptom_language.analyse(text)}


@contextmanager
def _without_spelling():
    real = symptom_language._correct
    symptom_language._correct = lambda word: word
    try:
        yield
    finally:
        symptom_language._correct = real


def no_spelling(text: str) -> dict[str, str]:
    with _without_spelling():
        return current(text)


DEVELOPMENT = ("symptom_dev.jsonl", "symptom_sealed_v1.jsonl")   # v1 became development data once it was scored


def learned_reader(threshold: float = 0.3, *, sentences_from: tuple[str, ...] = ()):
    """A character n-gram classifier trained on a few hundred example phrases: the statistical alternative."""
    texts, labels = [], []
    hpo = json.loads(HPO.read_text(encoding="utf-8"))["synonyms"]
    for source in (SYMPTOMS, independent.PARAPHRASES, hpo):
        for symptom, phrases in source.items():
            for phrase in phrases:
                texts.append(phrase.replace("{d}", ""))
                labels.append([symptom])
    for name in sentences_from:
        for case in load(HPO.parent / name):
            texts.append(case["text"])
            labels.append([k for k, v in case["labels"].items() if v == "present"])
    binary = MultiLabelBinarizer()
    y = binary.fit_transform(labels)
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
    model = OneVsRestClassifier(LogisticRegression(C=10, class_weight="balanced", max_iter=2000)).fit(
        vec.fit_transform(texts), y)

    def read(text: str) -> dict[str, str]:
        p = model.predict_proba(vec.transform([text]))[0]
        return {s: "present" for s, v in zip(binary.classes_, p) if v >= threshold}

    return read


def hybrid(threshold: float = 0.5, *, sentences_from: tuple[str, ...] = ()):
    learned = learned_reader(threshold, sentences_from=sentences_from)

    def read(text: str) -> dict[str, str]:
        got = current(text)
        if not any(v == "present" for v in got.values()) and not got:
            got = learned(text)
        return got

    return read


def readers(scored: str = "") -> dict:
    seen = tuple(n for n in DEVELOPMENT if n != scored)          # never train on the file being scored
    extra = {"final + classifier also trained on development sentences": hybrid(sentences_from=seen)}
    return {**extra, "legacy (previous release)": legacy, "final": current, "without spelling correction": no_spelling,
            "without context status": no_context, "learned classifier only": learned_reader(),
            "final + classifier when nothing was read": hybrid()}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    cases = load(a.path)
    report = {"file": a.path.name, "file_sha256": hashlib.sha256(a.path.read_bytes()).hexdigest(),
              "reader_version": symptom_language.VERSION,
              "reader_sha256": hashlib.sha256(Path(symptom_language.__file__).read_bytes()).hexdigest(),
              "readers": {name: score(cases, reader) for name, reader in readers(a.path.name).items()}}
    for name, r in report["readers"].items():
        print(f"{name:42s} recall {r['recall']['value']:.3f}  precision {r['precision']['value']:.3f}  f1 {r['f1']:.3f}")
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
