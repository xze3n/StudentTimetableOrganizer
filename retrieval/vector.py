"""Vector retrieval: Nomic embeddings (served by LM Studio) in a persistent Chroma collection."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import chromadb

from ingest.schema import Activity

from .base import Hit, in_group
from .documents import activity_metadata, activity_text

LM_STUDIO_URL = "http://localhost:1234/v1"
NOMIC_MODEL = "text-embedding-nomic-embed-text-v1.5"
DEFAULT_CHROMA_DIR = Path("data") / "chroma"
COLLECTION = "timetable_activities"


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class LMStudioEmbedder:
    """Nomic embeddings through LM Studio's OpenAI-compatible endpoint.

    Nomic expects task prefixes: "search_document: " for stored texts and
    "search_query: " for questions.
    """

    def __init__(self, base_url: str = LM_STUDIO_URL, model: str = NOMIC_MODEL, batch_size: int = 64):
        from openai import OpenAI

        self.client = OpenAI(base_url=base_url, api_key="lm-studio")
        self.model = model
        self.name = model
        self.batch_size = batch_size

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            response = self.client.embeddings.create(model=self.model, input=list(texts[i : i + self.batch_size]))
            out += [d.embedding for d in sorted(response.data, key=lambda d: d.index)]
        return out

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed([f"search_document: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([f"search_query: {text}"])[0]

    def available(self) -> bool:
        try:
            self.client.with_options(max_retries=0, timeout=2.0).models.list()
            return True
        except Exception:
            return False


class ChromaRetriever:
    """Semantic search, restricted to the activities it was built for.

    Embeddings are keyed by ``activity_id``, which only changes when the
    activity itself changes, so after a refresh only new or changed records
    are embedded again.
    """

    name = "vector"

    def __init__(
        self,
        activities: list[Activity],
        embedder: Embedder,
        *,
        client: "chromadb.api.ClientAPI | None" = None,
        persist_dir: str | Path = DEFAULT_CHROMA_DIR,
        collection: str = COLLECTION,
    ):
        self.activities = {a.activity_id: a for a in activities}
        self.embedder = embedder
        self.client = client or chromadb.PersistentClient(path=str(persist_dir))
        # One collection per embedding model, so vectors from different models never mix.
        safe_model = "".join(c if c.isalnum() else "_" for c in embedder.name)[-40:]
        self.collection = self.client.get_or_create_collection(
            f"{collection}__{safe_model}", metadata={"hnsw:space": "cosine"}
        )
        self.newly_embedded = self._index_missing()

    def _index_missing(self) -> int:
        ids = list(self.activities)
        present = set(self.collection.get(ids=ids, include=[])["ids"]) if ids else set()
        missing = [self.activities[i] for i in ids if i not in present]
        if missing:
            texts = [activity_text(a) for a in missing]
            self.collection.upsert(
                ids=[a.activity_id for a in missing],
                documents=texts,
                embeddings=self.embedder.embed_documents(texts),
                metadatas=[activity_metadata(a) for a in missing],
            )
        return len(missing)

    def search(self, query: str, k: int = 3, group: str | None = None) -> list[Hit]:
        allowed = [i for i, a in self.activities.items() if in_group(a, group)]
        if not allowed:
            return []
        result = self.collection.query(
            query_embeddings=[self.embedder.embed_query(query)],
            n_results=min(k, len(allowed)),
            where={"activity_id": {"$in": allowed}},
            include=["distances"],
        )
        return [
            Hit(self.activities[i], 1.0 - d)  # cosine similarity
            for i, d in zip(result["ids"][0], result["distances"][0])
        ]
