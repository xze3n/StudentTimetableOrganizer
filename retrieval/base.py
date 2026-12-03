"""Shared types for the retrievers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ingest.schema import Activity


@dataclass(frozen=True)
class Hit:
    activity: Activity
    score: float


class Retriever(Protocol):
    name: str

    def search(self, query: str, k: int = 3, group: str | None = None) -> list[Hit]:
        """Top-k activities for the query.

        The retriever is built over the activities of one student context
        (one snapshot). ``group`` narrows results to that group's activities
        plus whole-year activities, which the group also attends.
        """
        ...


def in_group(a: Activity, group: str | None) -> bool:
    return group is None or a.group is None or a.group == group
