"""Tests for the agent loop with a scripted model (no LM Studio needed).

The MCP tools are real and read the frozen evaluation snapshot.
"""

import asyncio
from datetime import date

import pytest
from mcp.client import Client

from agent.agent import Agent, current_semester, mcp_caller
from agent.interpret import SCHEMA
from agent.llm import CallStats
from eval.agent import items, saved_pages
from ingest.store import TimetableStore
from mcp_server import server
from mcp_server.tools import Toolbox
from retrieval.tfidf import TfidfRetriever

CTX = {"academic_year": "2026-2027", "semester": 1, "specialization": "Informatica",
       "teaching_language": "romana", "study_year": 2, "group": "222"}
NO_CTX = {"specialization": None, "teaching_language": None, "study_year": None, "group": None, "subgroup": None}


def interp(action="search", context=None, **kw):
    base = {"action": action, "context": {**NO_CTX, **(context or {})}, "question": "", "course": None,
            "activity_type": None, "day": None, "hard_constraints": [], "preferences": [],
            "excluded_courses": [], "message": None}
    return {**base, **kw}


def hard(type, **kw):
    base = {"type": type, "day": None, "from": None, "to": None, "course": None,
            "activity_type": None, "group": None, "subgroup": None}
    return {**base, **kw}


class ScriptedLLM:
    """Returns the scripted replies in order and records what it was asked."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []
        self.stats = CallStats()
        self.model = "scripted"

    def json(self, messages, schema, name="reply"):
        self.prompts.append((name, messages))
        self.stats.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture(autouse=True)
def frozen_tools(monkeypatch):
    tb = Toolbox(TimetableStore(":memory:"), page_getter=saved_pages, retriever_factory=TfidfRetriever)
    monkeypatch.setattr(server, "_toolbox", tb)


def run(llm, messages, context=CTX):
    async def go():
        async with Client(server.mcp) as client:
            ag = Agent(mcp_caller(client), llm, context=dict(context))
            return ag, [await ag.turn(m) for m in messages]

    return asyncio.run(go())


def test_missing_context_asks_instead_of_searching():
    llm = ScriptedLLM(interp("search", question="db lab"))
    ag, [t] = run(llm, ["when is my db lab?"], context={"academic_year": "2026-2027", "semester": 1})
    assert t.tool == "none" and t.action == "clarify"
    assert "specialization" in t.reply and "year of study" in t.reply
    assert not any(c["tool"] == "search_timetable" for c in t.tool_calls)


def test_model_sees_official_course_names():
    llm = ScriptedLLM(interp("clarify", message="Do you mean the lecture or the lab?"))
    run(llm, ["baze de date?"])
    system = llm.prompts[0][1][0]["content"]
    assert "Baze de date" in system and "221, 222" in system


def test_lookup_is_answered_from_cited_records():
    llm = ScriptedLLM(
        interp("search", context={"subgroup": "2"}, question="Retele de calculatoare Laborator",
               course="Retele de calculatoare", activity_type="Laborator"),
        {"answer": "Joi 12-14, sala MOS-S15.", "cited": [1, 7]},  # 7 does not exist: ignored
    )
    ag, [t] = run(llm, ["unde am lab de retele? sunt in 222/2"])
    assert t.tool == "search_timetable" and ag.context["subgroup"] == "2"
    search = next(c for c in t.tool_calls if c["tool"] == "search_timetable")
    assert search["args"]["subgroup"] == "2" and search["args"]["course"] == "Retele de calculatoare"
    assert [a["formation"] for a in t.cited] == ["222/2"]
    assert "Sources:" in t.reply and "I2.html" in t.reply and "snapshot" in t.reply


def test_unknown_course_is_not_used_as_filter_and_nothing_is_cited():
    llm = ScriptedLLM(interp("search", question="machine learning seminar", course="Machine Learning"),
                      {"answer": "Nu exista un seminar de machine learning in orar.", "cited": []})
    _, [t] = run(llm, ["de la ce ora e seminarul de machine learning?"])
    search = next(c for c in t.tool_calls if c["tool"] == "search_timetable")
    assert "course" not in search["args"]
    assert t.cited == [] and "Sources" not in t.reply


def test_invalid_request_is_repaired_once_then_solved_and_validated():
    bad = interp("solve", hard_constraints=[hard("unavailable", day=None, **{"from": "00:00", "to": "10:00"})])
    good = interp("solve", hard_constraints=[hard("unavailable", day="Monday", **{"from": "18:00", "to": "24:00"})],
                  preferences=[{"type": "not_before", "day": None, "time": "10:00", "priority": 1}])
    llm = ScriptedLLM(bad, good)
    _, [t] = run(llm, ["can't do Monday evenings, rather not before 10"])
    assert t.json_retries == 1
    repair = llm.prompts[1][1]
    assert repair[-2]["role"] == "assistant" and "invalid fields" in repair[-1]["content"]
    assert t.tool == "solve_timetable" and t.result["status"] == "ok"
    assert t.result["validation"]["valid"]
    assert t.request["hard_constraints"] == [{"type": "unavailable", "day": "Monday", "from": "18:00", "to": "24:00"}]


def test_unrepairable_request_asks_the_student():
    bad = interp("solve", hard_constraints=[hard("free_day", day=None)])
    _, [t] = run(ScriptedLLM(bad, bad), ["no fridays"])
    assert t.tool == "none" and t.action == "clarify"


def test_refusals_last_for_the_conversation():
    refused = hard("refused_alternative", course="Baze de date", activity_type="Laborator", group="221", subgroup="1")
    llm = ScriptedLLM(interp("solve", hard_constraints=[refused]),
                      interp("solve", preferences=[{"type": "fewer_days", "day": None, "time": None, "priority": 1}]))
    _, [t1, t2] = run(llm, ["221/1's DB teacher said no", "now with fewer days please"])
    for t in (t1, t2):
        assert any(c["type"] == "refused_alternative" and c["group"] == "221" for c in t.request["hard_constraints"])
    assert not any(a["formation"] == "221/1" and a["course_name"] == "Baze de date" for a in t2.result["activities"])


def test_switch_reply_is_not_presented_as_an_approval():
    llm = ScriptedLLM(interp("solve", context={"subgroup": "2"},
                             hard_constraints=[hard("unavailable", day="Monday", **{"from": "18:00", "to": "24:00"})]))
    _, [t] = run(llm, ["I'm 222/2, the DB lab Monday 18-20 is too late"])
    assert t.result["status"] == "ok" and t.result["changes"]
    assert "not approvals" in t.reply


def test_invalid_json_twice_gives_up_politely():
    _, [t] = run(ScriptedLLM(ValueError("not json"), ValueError("not json")), ["???"])
    assert t.action == "error" and t.tool == "none" and t.json_retries == 1


def test_schema_is_strict_for_structured_output():
    assert SCHEMA["additionalProperties"] is False
    assert set(SCHEMA["required"]) == set(SCHEMA["properties"])


def test_current_semester():
    assert current_semester(date(2026, 12, 18)) == ("2026-2027", 1)
    assert current_semester(date(2027, 1, 20)) == ("2026-2027", 1)
    assert current_semester(date(2027, 4, 1)) == ("2026-2027", 2)
    assert current_semester(date(2027, 10, 1)) == ("2027-2028", 1)


def test_extraction_items_ignore_priority_and_course_case():
    a = {"hard_constraints": [{"type": "refused_alternative", "course": "Baze de Date", "activity_type": "Laborator", "group": "221"}],
         "preferences": [{"type": "not_before", "time": "10:00", "priority": 2}], "excluded_courses": []}
    b = {"hard_constraints": [{"type": "refused_alternative", "course": "baze de date", "activity_type": "Laborator", "group": "221"}],
         "preferences": [{"type": "not_before", "time": "10:00", "priority": 1}], "excluded_courses": []}
    assert items(a) == items(b) and len(items(a)) == 2


def test_unknown_course_names_are_repaired_and_spelling_made_official():
    wrong = hard("refused_alternative", course="Algoritmi", activity_type="Laborator", group="221")
    right = hard("refused_alternative", course="baze de date", activity_type="Laborator", group="221")
    llm = ScriptedLLM(interp("solve", hard_constraints=[wrong]), interp("solve", hard_constraints=[right]))
    _, [t] = run(llm, ["221's DB lab teacher said no"])
    assert t.json_retries == 1 and "not in the student's timetable" in llm.prompts[1][1][-1]["content"]
    assert t.request["hard_constraints"][0]["course"] == "Baze de date"
    assert t.result["status"] == "ok"
