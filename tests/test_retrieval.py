"""Tests for searchable text, TF-IDF / vector / hybrid retrieval and the golden-scenario checks."""

import hashlib
import json
import math
import re

import chromadb
import pytest

from eval.golden import Scenario, load, problems
from eval.retrieval import evaluate
from eval.snapshot import load_context
from ingest.matching import normalize
from retrieval.base import Hit
from retrieval.documents import activity_text
from retrieval.hybrid import HybridRetriever
from retrieval.tfidf import TfidfRetriever
from retrieval.vector import ChromaRetriever

CONTEXT = ("2026-2027", 1, "Informatica", "romana", 1)


@pytest.fixture(scope="module")
def i1():
    return list(load_context(*CONTEXT))


class FakeEmbedder:
    """Deterministic bag-of-words hashing embedder: no LM Studio needed."""

    name = "fake-hash-64"

    def __init__(self):
        self.documents_embedded = 0

    def _vec(self, text):
        v = [0.0] * 64
        for tok in re.findall(r"\w+", normalize(text)):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 64] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        self.documents_embedded += len(texts)
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


def find(acts, **fields):
    [a] = [a for a in acts if all(getattr(a, k) == v for k, v in fields.items())]
    return a


# --- documents ------------------------------------------------------------------


def test_activity_text_is_bilingual(i1):
    lab = find(i1, formation="211/2", day="Monday", start_time="18:00")
    text = activity_text(lab)
    for part in ("Arhitectura sistemelor de calcul", "lab", "Laborator", "Monday", "Luni",
                 "group 211", "subgroup 2", "L002", "MARGINEAN", "every week"):
        assert part in text
    odd = find(i1, formation="211", activity_type="Seminar", week_pattern="odd")
    assert "odd weeks" in activity_text(odd) and "sapt. 1" in activity_text(odd)


# --- TF-IDF ---------------------------------------------------------------------


def test_tfidf_finds_exact_tokens(i1):
    r = TfidfRetriever(i1)
    [top, *_] = r.search("laborator arhitectura semigrupa 211/2", k=3)
    assert top.activity.formation == "211/2"
    assert top.activity.course_name == "Arhitectura sistemelor de calcul"
    assert r.search("room L002", k=1)[0].activity.room == "L002"


def test_tfidf_ignores_diacritics(i1):
    r = TfidfRetriever(i1)
    assert r.search("Logică computațională", k=1)[0].activity.course_name == "Logica computationala"


def test_group_filter_keeps_whole_year_activities(i1):
    r = TfidfRetriever(i1)
    hits = r.search("seminar", k=50, group="214")
    groups = {h.activity.group for h in hits}
    assert groups <= {"214", None}
    assert "214" in groups


def test_tfidf_no_match_returns_nothing(i1):
    assert TfidfRetriever(i1).search("qwertyuiop", k=3) == []


# --- vector ---------------------------------------------------------------------


def test_vector_indexes_once_and_searches(i1):
    client = chromadb.EphemeralClient()
    emb = FakeEmbedder()
    first = ChromaRetriever(i1, emb, client=client, collection="t1")
    assert first.newly_embedded == len(i1)
    again = ChromaRetriever(i1, emb, client=client, collection="t1")
    assert again.newly_embedded == 0  # persisted: nothing re-embedded
    hits = again.search("Arhitectura sistemelor de calcul laborator 211/2 L002", k=3, group="211")
    assert len(hits) == 3
    assert all(h.activity.group in ("211", None) for h in hits)
    assert any(h.activity.room == "L002" for h in hits)


def test_vector_only_returns_its_own_activities(i1):
    client = chromadb.EphemeralClient()
    emb = FakeEmbedder()
    ChromaRetriever(i1, emb, client=client, collection="t2")
    subset = [a for a in i1 if a.group == "213"]
    r = ChromaRetriever(subset, emb, client=client, collection="t2")
    assert r.newly_embedded == 0
    assert {h.activity.group for h in r.search("seminar", k=5)} == {"213"}


# --- hybrid ---------------------------------------------------------------------


class Fixed:
    def __init__(self, name, ranking):
        self.name, self.ranking = name, ranking

    def search(self, query, k=3, group=None):
        return [Hit(a, 1.0) for a in self.ranking[:k]]


def test_rrf_prefers_agreement(i1):
    a, b, c, d = i1[:4]
    hybrid = HybridRetriever(Fixed("x", [a, b, c]), Fixed("y", [c, d, b]))
    ranked = [h.activity for h in hybrid.search("q", k=4)]
    # b and c appear in both lists; a and d only once.
    assert set(ranked[:2]) == {b, c}
    assert ranked[0] == c  # rank 3 + rank 1 beats rank 2 + rank 3


def test_hybrid_needs_two_retrievers(i1):
    with pytest.raises(ValueError):
        HybridRetriever(TfidfRetriever(i1))


# --- golden scenarios -------------------------------------------------------------


def test_examples_are_valid():
    scenarios = load("eval/golden/examples.jsonl")
    assert len(scenarios) == 3
    seen = set()
    for s in scenarios:
        assert problems(s, seen) == []
        seen.add(s.id)


def scenario(**overrides):
    raw = json.loads(open("eval/golden/examples.jsonl", encoding="utf-8").readline())
    raw.update(split="dev", reviewer="b", author="a", id="dev-x")
    for k, v in overrides.items():
        raw[k] = v
    return Scenario(raw, 1)


def test_scenario_needs_independent_reviewer():
    assert "needs a reviewer other than the author" in problems(scenario(reviewer="a"), set())


def test_ambiguous_selector_is_rejected():
    s = scenario(expected={"tool": "search_timetable", "activities": [{"activity_type": "Seminar"}]})
    [msg] = problems(s, set())
    assert "matches" in msg and "expected 1" in msg


def test_unknown_category_and_tool_rejected():
    msgs = problems(scenario(category="trivia", expected={"tool": "google", "activities": []}), set())
    assert any("category" in m for m in msgs) and any("expected.tool" in m for m in msgs)


def test_evaluate_tfidf_only():
    result = evaluate(load("eval/golden/examples.jsonl"), [3, 5])
    assert result["scenarios"] == 3
    assert set(result["summary"]) == {"tfidf"}
    assert result["summary"]["tfidf"]["hit@5"] == 1.0


def test_heldout_template_covers_every_category():
    from eval.golden import CATEGORIES

    rows = [json.loads(line) for line in open("eval/golden/heldout-template.jsonl", encoding="utf-8")]
    assert {r["category"] for r in rows} == CATEGORIES
    assert all(r["split"] == "heldout" for r in rows)
