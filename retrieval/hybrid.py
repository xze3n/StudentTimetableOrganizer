"""Hybrid retrieval: reciprocal rank fusion of keyword and vector rankings."""

from __future__ import annotations

from .base import Hit, Retriever


class HybridRetriever:
    """Combine rankings with reciprocal rank fusion (RRF).

    score(a) = sum over retrievers of 1 / (c + rank), with rank starting at 1.
    RRF uses ranks only, so the very different TF-IDF and cosine score scales
    do not need to be calibrated against each other.
    """

    name = "hybrid"

    def __init__(self, *retrievers: Retriever, c: int = 60, depth: int = 20):
        if len(retrievers) < 2:
            raise ValueError("hybrid retrieval needs at least two retrievers")
        self.retrievers = retrievers
        self.c = c
        self.depth = depth

    def search(self, query: str, k: int = 3, group: str | None = None) -> list[Hit]:
        scores: dict[str, float] = {}
        activities = {}
        for retriever in self.retrievers:
            for rank, hit in enumerate(retriever.search(query, k=self.depth, group=group), start=1):
                aid = hit.activity.activity_id
                activities[aid] = hit.activity
                scores[aid] = scores.get(aid, 0.0) + 1.0 / (self.c + rank)
        best = sorted(scores, key=lambda aid: -scores[aid])[:k]
        return [Hit(activities[aid], scores[aid]) for aid in best]
