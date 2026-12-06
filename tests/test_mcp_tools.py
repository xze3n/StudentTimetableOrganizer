"""Tests for the four MCP tools, on saved official pages (no network)."""

import asyncio
from pathlib import Path

import pytest
from mcp.client import Client

from ingest.store import TimetableStore
from mcp_server import server
from mcp_server.tools import Toolbox
from retrieval.tfidf import TfidfRetriever

SNAPSHOT = Path(__file__).parent.parent / "eval" / "snapshot" / "2026-1"
CTX = dict(academic_year="2026-2027", semester=1, specialization="Informatica", teaching_language="romana", study_year=2)
TOOLS = {"fetch_timetable", "search_timetable", "solve_timetable", "validate_timetable"}


class SavedSite:
    def __init__(self):
        self.calls = 0

    def __call__(self, url: str) -> str:
        self.calls += 1
        return (SNAPSHOT / url.rsplit("/", 1)[1]).read_bytes().decode("iso-8859-2")


@pytest.fixture
def site():
    return SavedSite()


@pytest.fixture
def tb(site):
    return Toolbox(TimetableStore(":memory:"), page_getter=site, retriever_factory=TfidfRetriever)


def req(**kw):
    return {"context": {**CTX, "group": "221", "subgroup": "2", **kw.pop("context", {})}, **kw}


def test_fetch_caches_and_cites_the_source(tb, site):
    first = tb.fetch_timetable(**CTX)
    assert first["status"] == "fetched"
    assert first["source_url"].endswith("/2026-1/tabelar/I2.html")
    assert first["groups"] == ["221", "222", "223", "224", "225", "226"]
    calls = site.calls
    again = tb.fetch_timetable(**CTX)
    assert again["status"] == "cached" and again["snapshot_id"] == first["snapshot_id"]
    assert site.calls == calls  # served from SQLite


def test_fetch_reports_errors_instead_of_raising(tb):
    out = tb.fetch_timetable("2026-2027", 1, "Astronomie", "klingon", 9)
    assert out["status"] == "error"


def test_search_semantic_top3_with_citations(tb):
    out = tb.search_timetable("cand e laboratorul de baze de date", group="221", **CTX)
    assert out["status"] == "ok" and len(out["results"]) <= 3
    top = out["results"][0]
    assert top["course_name"] == "Baze de date"
    assert top["snapshot_id"] == out["snapshot_id"] and top["source_url"].endswith("I2.html")
    assert all(r["group"] in (None, "221") for r in out["results"])


def test_search_exact_filters_return_every_match(tb):
    out = tb.search_timetable("", activity_type="Curs", **CTX)
    assert out["mode"] == "exact"
    assert len(out["results"]) > 3 and all(r["activity_type"] == "Curs" for r in out["results"])


def test_search_rejects_a_group_from_another_year(tb):
    out = tb.search_timetable("baze de date", group="211", **CTX)
    assert out["status"] == "invalid_request"


def test_solve_returns_a_validated_schedule(tb):
    out = tb.solve_timetable(req(
        hard_constraints=[{"type": "unavailable", "day": "Monday", "from": "18:00", "to": "24:00"}],
        excluded_courses=["Teoria si metodologia instruirii. Teoria si metodologia evaluarii"],
    ))
    assert out["status"] == "ok"
    assert out["validation"]["valid"] and out["validation"]["snapshot_id"] == out["snapshot_id"]
    assert not any(a["day"] == "Monday" and a["end_time"] > "18:00" for a in out["activities"])


def test_solve_rejects_malformed_requests_before_solving(tb):
    out = tb.solve_timetable(req(hard_constraints=[{"type": "unavailable", "day": "Monday", "from": "20:00", "to": "18:00"}]))
    assert out["status"] == "invalid_request" and out["errors"]
    assert tb.solve_timetable(req(context={"group": "211"}))["status"] == "invalid_request"


def test_solve_explains_infeasible_requests(tb):
    out = tb.solve_timetable(req(hard_constraints=[{"type": "free_day", "day": "Thursday"}]))
    assert out["status"] == "infeasible" and out["conflicts"]


def test_validate_against_a_given_snapshot(tb):
    solved = tb.solve_timetable(req())
    ids = solved["activity_ids"]
    ok = tb.validate_timetable(ids, req(), solved["snapshot_id"])
    assert ok["valid"] and ok["snapshot_id"] == solved["snapshot_id"]
    bad = tb.validate_timetable(ids[1:] + ["deadbeef"], req(), solved["snapshot_id"])
    assert not bad["valid"] and len(bad["violations"]) >= 2
    assert tb.validate_timetable(ids, req(), "no-such-snapshot")["status"] == "error"


def test_tools_are_exposed_over_mcp(tb, monkeypatch):
    monkeypatch.setattr(server, "_toolbox", tb)

    async def run():
        async with Client(server.mcp) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            res = await client.call_tool("fetch_timetable", CTX)
            return names, res

    names, res = asyncio.run(run())
    assert names == TOOLS
    assert not res.is_error
    assert res.structured_content["status"] == "fetched", res.structured_content
