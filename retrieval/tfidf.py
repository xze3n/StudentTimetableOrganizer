"""Keyword baseline: TF-IDF over activity texts."""

from __future__ import annotations

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from ingest.matching import normalize
from ingest.schema import Activity

from .base import Hit, in_group
from .documents import activity_text


class TfidfRetriever:
    """Exact tokens (group numbers, rooms, teacher names) count most here."""

    name = "tfidf"

    def __init__(self, activities: list[Activity]):
        self.activities = list(activities)
        self.vectorizer = TfidfVectorizer(
            preprocessor=normalize,  # no case or diacritics: "Informatică" == "informatica"
            token_pattern=r"(?u)\b\w+\b",  # keep one-character tokens and numbers ("8", "211")
            ngram_range=(1, 2),
            sublinear_tf=True,
        )
        self.matrix = self.vectorizer.fit_transform([activity_text(a) for a in self.activities])

    def search(self, query: str, k: int = 3, group: str | None = None) -> list[Hit]:
        scores = linear_kernel(self.vectorizer.transform([query]), self.matrix).ravel()
        order = sorted(range(len(self.activities)), key=lambda i: -scores[i])
        hits = [Hit(self.activities[i], float(scores[i])) for i in order if in_group(self.activities[i], group)]
        return [h for h in hits[:k] if h.score > 0]
