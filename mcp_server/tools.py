"""The four timetable tools (Milestone 2, section 6.2), as plain Python.

The MCP server in ``server.py`` only wraps these functions, so they can be
tested and called without an MCP client. Every tool answers with plain JSON
data and cites the snapshot it used.
"""

from __future__ import annotations

import functools
import os
import threading
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from ingest.cache import DEFAULT_DB, get_timetable
from ingest.fetch import get_page
from ingest.matching import normalize
from ingest.schema import Activity
from ingest.store import Snapshot, TimetableStore
from retrieval.base import Retriever, in_group
from retrieval.tfidf import TfidfRetriever
from solver.model import solve
from solver.request import Context, TimetableRequest
from validator.check import validate

SEMANTIC_K = 3  # top-k for answering questions; never used for building schedules
_lm_studio_up: bool | None = None


def _snapshot_info(s: Snapshot) -> dict:
    return {
        "snapshot_id": s.snapshot_id,
        "cohort_code": s.cohort_code,
        "source_url": s.source_url,
        "fetched_at": s.fetched_at,
        "record_count": s.record_count,
    }


def _cite(a: Activity, s: Snapshot) -> dict:
    return {**a.to_dict(), "snapshot_id": s.snapshot_id, "fetched_at": s.fetched_at}


def _unknown_group(activities: list[Activity], group: str | None, subgroup: str | None = None) -> dict | None:
    """An error answer when the group (or subgroup) has no classes in this timetable."""
    groups = sorted({a.group for a in activities if a.group})
    if group is not None and group not in groups:
        return {"status": "invalid_request", "errors": [{
            "field": "context.group",
            "message": f"Group {group} is not in this timetable; its groups are {', '.join(groups)}.",
        }]}
    if subgroup is not None and not any(a.group == group and a.subgroup in (None, subgroup) for a in activities):
        return {"status": "invalid_request", "errors": [{
            "field": "context.subgroup", "message": f"Group {group} has no subgroup {subgroup}.",
        }]}
    return None


def default_retriever(activities: list[Activity]) -> Retriever:
    """Hybrid TF-IDF + Chroma when LM Studio serves the embedding model, else TF-IDF.

    ``STO_RETRIEVER`` = tfidf | vector | hybrid forces one variant.
    """
    choice = os.environ.get("STO_RETRIEVER", "auto")
    if choice == "tfidf":
        return TfidfRetriever(activities)
    from retrieval.hybrid import HybridRetriever
    from retrieval.vector import ChromaRetriever, LMStudioEmbedder

    global _lm_studio_up
    embedder = LMStudioEmbedder()
    if choice == "auto":
        if _lm_studio_up is None:  # probe once per process
            _lm_studio_up = embedder.available()
        if not _lm_studio_up:
            return TfidfRetriever(activities)
    vector = ChromaRetriever(activities, embedder)
    if choice == "vector":
        return vector
    return HybridRetriever(TfidfRetriever(activities), vector)


def _serialized(method):
    """One tool call at a time: the SQLite store and the retrievers are not thread-safe."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class Toolbox:
    def __init__(
        self,
        store: TimetableStore | None = None,
        *,
        page_getter: Callable[[str], str] = get_page,
        retriever_factory: Callable[[list[Activity]], Retriever] = default_retriever,
    ):
        if store is None:
            path = Path(os.environ.get("STO_DB", DEFAULT_DB))
            path.parent.mkdir(parents=True, exist_ok=True)
            store = TimetableStore(path)
        self.store = store
        self.page_getter = page_getter
        self.retriever_factory = retriever_factory
        self._lock = threading.Lock()

    # --- shared ---------------------------------------------------------------

    def _load(self, academic_year, semester, specialization, teaching_language, study_year, refresh=False):
        return get_timetable(
            self.store, academic_year, semester, specialization, teaching_language, study_year,
            refresh=refresh, page_getter=self.page_getter,
        )

    def _context_snapshot(self, ctx: Context, snapshot_id: str | None = None):
        """Activities and snapshot for a context: a given snapshot, else the active one."""
        if snapshot_id:
            s = self.store.get_snapshot(snapshot_id)
            if s is None:
                raise LookupError(f"Unknown snapshot {snapshot_id}.")
            if (s.academic_year, s.semester, s.study_year) != (ctx.academic_year, ctx.semester, ctx.study_year):
                raise LookupError(f"Snapshot {snapshot_id} belongs to another semester or study year.")
            return self.store.load_activities(snapshot_id), s
        res = self._load(ctx.academic_year, ctx.semester, ctx.specialization, ctx.teaching_language, ctx.study_year)
        if res.snapshot is None:
            raise LookupError(res.describe())
        return res.activities, res.snapshot

    @staticmethod
    def _parse_request(request: dict) -> TimetableRequest | dict:
        try:
            return TimetableRequest.model_validate(request)
        except ValidationError as e:
            return {"status": "invalid_request", "errors": [
                {"field": ".".join(map(str, err["loc"])), "message": err["msg"]} for err in e.errors()
            ]}

    # --- tools ----------------------------------------------------------------

    @_serialized
    def fetch_timetable(
        self, academic_year: str, semester: int, specialization: str, teaching_language: str,
        study_year: int, refresh: bool = False,
    ) -> dict:
        try:
            res = self._load(academic_year, semester, specialization, teaching_language, study_year, refresh)
        except Exception as e:  # no cache to fall back on
            return {"status": "error", "message": f"{type(e).__name__}: {e}"}
        out = {"status": res.status, "message": res.describe()}
        if res.snapshot is None:
            return {**out, "source_url": res.source_url}
        out.update(_snapshot_info(res.snapshot))
        out["groups"] = sorted({a.group for a in res.activities if a.group})
        out["courses"] = sorted({a.course_name for a in res.activities})
        if res.diff is not None:
            out["diff"] = res.diff.summary()
        if res.error:
            out["error"] = res.error
        return out

    @_serialized
    def search_timetable(
        self, question: str, academic_year: str, semester: int, specialization: str,
        teaching_language: str, study_year: int, group: str | None = None, subgroup: str | None = None, *,
        course: str | None = None, activity_type: str | None = None, day: str | None = None,
        teacher: str | None = None,
    ) -> dict:
        try:
            res = self._load(academic_year, semester, specialization, teaching_language, study_year)
        except Exception as e:
            return {"status": "error", "message": f"{type(e).__name__}: {e}"}
        if res.snapshot is None:
            return {"status": "empty", "message": res.describe(), "results": []}

        if err := _unknown_group(res.activities, group):
            return err

        def keep(a: Activity) -> bool:
            return (
                in_group(a, group)
                and (subgroup is None or a.subgroup is None or a.subgroup == subgroup)
                and (course is None or normalize(course) in normalize(a.course_name))
                and (activity_type is None or a.activity_type == activity_type)
                and (day is None or a.day == day)
                and (teacher is None or normalize(teacher) in normalize(a.teacher))
            )

        # Exact filters first; with no question, or few enough matches, return them all.
        matches = [a for a in res.activities if keep(a)]
        filtered = any(x is not None for x in (course, activity_type, day, teacher))
        if not matches or not question.strip() or (filtered and len(matches) <= SEMANTIC_K):
            mode, found = "exact", matches
        else:
            retriever = self.retriever_factory(matches)
            mode = getattr(retriever, "name", "semantic")
            found = [h.activity for h in retriever.search(question, k=SEMANTIC_K, group=group)]
        return {
            "status": "ok",
            "mode": mode,
            **_snapshot_info(res.snapshot),
            "results": [_cite(a, res.snapshot) for a in found],
        }

    @_serialized
    def solve_timetable(self, request: dict) -> dict:
        req = self._parse_request(request)
        if isinstance(req, dict):
            return req
        try:
            activities, snap = self._context_snapshot(req.context)
        except Exception as e:
            return {"status": "error", "message": f"{type(e).__name__}: {e}"}
        if err := _unknown_group(activities, req.context.group, req.context.subgroup):
            return err
        result = solve(activities, req)
        out = {**result.to_dict(), **_snapshot_info(snap)}
        if result.status == "ok":
            # Never hand back a schedule the independent validator has not accepted.
            check = validate([a.activity_id for a in result.activities], activities, req, snap.snapshot_id)
            out["validation"] = check.to_dict()
            if not check.valid:
                out["status"] = "unverified"
        return out

    @_serialized
    def validate_timetable(self, activity_ids: list[str], request: dict, snapshot_id: str | None = None) -> dict:
        req = self._parse_request(request)
        if isinstance(req, dict):
            return req
        try:
            activities, snap = self._context_snapshot(req.context, snapshot_id)
        except Exception as e:
            return {"status": "error", "message": f"{type(e).__name__}: {e}"}
        if err := _unknown_group(activities, req.context.group, req.context.subgroup):
            return err
        return {"status": "ok", **validate(activity_ids, activities, req, snap.snapshot_id).to_dict()}
