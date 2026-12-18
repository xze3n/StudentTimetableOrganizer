"""The conversational agent (Milestone 2, section 6.1).

One turn:
1. Load the student's timetable (if the context is known) so the model sees the
   official course and group names.
2. Ask the model for a structured interpretation of the message.
3. Python checks it: missing context -> ask; invalid constraints -> one retry
   with the errors, then ask.
4. Call the MCP tool: search_timetable, solve_timetable (validated) or
   fetch_timetable.
5. Lookups are answered by the model from the retrieved records only, with
   numbered citations: the model picks the records, Python writes their day,
   time, room and teacher; schedules are formatted by Python. With
   ``rag="corrective"`` the model also judges whether the records answer the
   question; if not, it rewrites the query and the agent searches once more
   without the exact filters before answering (the Week 12 experiment).

Context, refusals and excluded courses last for the current conversation only.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date

from pydantic import ValidationError

from .format import activity_line, answer_line, format_solve, source_line
from .interpret import (
    SCHEMA, TOOL_FOR_ACTION, UnknownCourse, build_messages, describe_errors, official_course_names, to_request,
)
from .llm import LLM

ToolCaller = Callable[[str, dict], Awaitable[dict]]
CONTEXT_FIELDS = ("specialization", "teaching_language", "study_year")
FIELD_NAMES = {
    "specialization": "specialization (e.g. Informatica)",
    "teaching_language": "teaching language",
    "study_year": "year of study",
    "group": "group (e.g. 211)",
}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "language": {"type": "string", "enum": ["ro", "en"]},
        "cited": {"type": "array", "items": {"type": "integer"}},
        "note": {"type": "string"},
    },
    "required": ["language", "cited", "note"],
    "additionalProperties": False,
}
ANSWER_SYSTEM = """A student asks about the official UBB timetable. Choose which of the numbered records below answer the question.
- "cited": the numbers of the records that answer it. If two activities share a slot in alternating weeks, cite both.
- If none of the records is the activity the student asks about (for example the course is not in their timetable), cite nothing. Never use the closest match.
- "language": "ro" if the student writes in Romanian, else "en".
- "note": at most one short sentence in the student's language, only for what the records do not say by themselves (for example that the two seminars alternate: odd weeks = sapt. 1, even weeks = sapt. 2), or that the timetable has no such activity. Otherwise "". Never write days, times, rooms or teachers in the note: the records are shown to the student as they are.
- Never say that a teacher approved a change.
"""
GRADE_SCHEMA = {
    "type": "object",
    "properties": {**ANSWER_SCHEMA["properties"], "sufficient": {"type": "boolean"}, "better_query": {"type": "string"}},
    "required": ["sufficient", "language", "cited", "note", "better_query"],
    "additionalProperties": False,
}
GRADE_RULES = """- "sufficient" is true only if the records contain the activity the student asks about. If it is false, "better_query" is a new short search query for the official timetable (official course name in Romanian, activity type Curs/Seminar/Laborator, group), and "cited" may be empty.
"""
NOT_FOUND = {"ro": "Orarul oficial nu are o activitate care să răspundă la această întrebare.",
             "en": "The official timetable has no activity that answers this question."}
RAG_MODES = ("basic", "corrective")


def current_semester(today: date | None = None) -> tuple[str, int]:
    d = today or date.today()
    start = d.year if d.month >= 9 else d.year - 1
    semester = 1 if d.month >= 9 or d.month <= 2 else 2
    return f"{start}-{start + 1}", semester


@dataclass
class Turn:
    reply: str
    action: str  # search | solve | refresh | clarify | reject | error
    tool: str  # the main MCP tool used, or "none"
    tool_calls: list[dict] = field(default_factory=list)
    interpretation: dict | None = None
    request: dict | None = None
    cited: list[dict] = field(default_factory=list)
    result: dict | None = None
    json_retries: int = 0
    llm_calls: int = 0
    seconds: float = 0.0
    corrected: bool = False  # corrective RAG searched a second time
    answer_note: str = ""  # the only text of a lookup answer written by the model


class Agent:
    def __init__(self, tools: ToolCaller, llm: LLM | None = None, context: dict | None = None,
                 rag: str = "basic"):
        if rag not in RAG_MODES:
            raise ValueError(f"rag must be one of {RAG_MODES}")
        self.rag = rag
        self.tools = tools
        self.llm = llm or LLM()
        year, sem = current_semester()
        self.context: dict = {"academic_year": year, "semester": sem, **(context or {})}
        self.session_hard: list[dict] = []  # refused alternatives reported in this conversation
        self.session_excluded: list[str] = []
        self.history: list[dict] = []
        self._calls: list[dict] = []

    async def _call(self, tool: str, **args) -> dict:
        args = {k: v for k, v in args.items() if v is not None}
        self._calls.append({"tool": tool, "args": args})
        return await self.tools(tool, args)

    def _ctx_args(self) -> dict:
        return {k: self.context[k] for k in ("academic_year", "semester", *CONTEXT_FIELDS)}

    def _missing(self, need_group: bool) -> list[str]:
        fields = list(CONTEXT_FIELDS) + (["group"] if need_group else [])
        return [f for f in fields if self.context.get(f) in (None, "")]

    async def _timetable_facts(self) -> tuple[list[str] | None, list[str] | None]:
        if self._missing(False):
            return None, None
        r = await self._call("fetch_timetable", **self._ctx_args())
        return r.get("courses"), r.get("groups")

    def _interpret(self, message: str, courses, groups, repair: tuple[dict, str] | None = None) -> dict:
        msgs = build_messages(message, self.context, courses, groups, self.history)
        if repair:  # show the model its previous answer and what was wrong with it
            previous, errors = repair
            msgs += [{"role": "assistant", "content": json.dumps(previous)},
                     {"role": "user", "content": "That JSON has invalid fields: " + errors
                      + ". Remove or fix those entries and answer again with the full JSON."}]
        return self.llm.json(msgs, SCHEMA, name="interpretation")

    def _merge_context(self, stated: dict) -> None:
        for k, v in stated.items():
            if v in (None, ""):
                continue
            if k in ("group", "subgroup") or self.context.get(k) in (None, ""):
                self.context[k] = str(v) if k in ("group", "subgroup") else v
        if stated.get("group") and not stated.get("subgroup") and self.context.get("subgroup"):
            if stated["group"] != self.context.get("group"):
                self.context["subgroup"] = None

    async def turn(self, message: str) -> Turn:
        t0 = time.perf_counter()
        calls0 = self.llm.stats.calls
        self._calls = []
        out = await self._turn(message)
        out.tool_calls = self._calls
        out.llm_calls = self.llm.stats.calls - calls0
        out.seconds = round(time.perf_counter() - t0, 2)
        self.history += [{"role": "user", "content": message}, {"role": "assistant", "content": out.reply}]
        return out

    async def _turn(self, message: str) -> Turn:
        courses, groups = await self._timetable_facts()
        retries = 0
        try:
            interp = self._interpret(message, courses, groups)
        except ValueError:
            retries += 1
            try:
                interp = self._interpret(message, courses, groups)
            except ValueError as e:
                return Turn(f"Sorry, I could not understand that ({e}). Could you rephrase it?", "error", "none",
                            json_retries=retries)
        self._merge_context(interp["context"])
        action = interp["action"]

        if action in ("clarify", "reject"):
            reply = interp.get("message") or "Could you tell me a bit more about what you need?"
            return Turn(reply, action, "none", interpretation=interp, json_retries=retries)

        missing = self._missing(need_group=(action == "solve"))
        if missing:
            ask = ", ".join(FIELD_NAMES[f] for f in missing)
            return Turn(f"To answer that from the official timetable I need your {ask}.", "clarify", "none",
                        interpretation=interp, json_retries=retries)
        if courses is None:  # the context just became known: interpret again with the course names
            courses, groups = await self._timetable_facts()
            interp = self._interpret(message, courses, groups)
            self._merge_context(interp["context"])
            action = interp["action"] if interp["action"] in TOOL_FOR_ACTION else action

        if action == "refresh":
            r = await self._call("fetch_timetable", refresh=True, **self._ctx_args())
            return Turn(r.get("message", json.dumps(r)), action, "fetch_timetable", interpretation=interp,
                        result=r, json_retries=retries)
        if action == "search":
            return await self._search(message, interp, courses, retries)
        return await self._solve(message, interp, courses, groups, retries)

    async def _search(self, message: str, interp: dict, courses, retries: int) -> Turn:
        course = interp.get("course")
        if course and courses and course not in courses:
            course = None  # only official names are used as exact filters
        where = {**self._ctx_args(), "group": self.context.get("group"), "subgroup": self.context.get("subgroup")}
        r = await self._call(
            "search_timetable", question=interp.get("question") or message, **where,
            course=course, activity_type=interp.get("activity_type"), day=interp.get("day"),
        )
        if r.get("status") != "ok":
            msg = r.get("message") or "; ".join(e["message"] for e in r.get("errors", []))
            return Turn(msg, "search", "search_timetable", interpretation=interp, result=r, json_retries=retries)
        records = r["results"][:12]
        corrected = False
        if self.rag == "basic":
            ans = self._answer(message, records, ANSWER_SCHEMA, ANSWER_SYSTEM)
        else:
            ans = self._answer(message, records, GRADE_SCHEMA, ANSWER_SYSTEM + GRADE_RULES)
            if not ans["sufficient"] or not ans["cited"]:
                corrected = True  # one retry: rewritten query, no exact filters, then answer again
                r2 = await self._call("search_timetable", question=ans["better_query"] or message, **where)
                seen = {a["activity_id"] for a in records}
                records += [a for a in r2.get("results", []) if a["activity_id"] not in seen]
                ans = self._answer(message, records, ANSWER_SCHEMA, ANSWER_SYSTEM)
        cited = [records[i - 1] for i in dict.fromkeys(ans["cited"]) if 1 <= i <= len(records)]
        lang = ans["language"] if ans["language"] in NOT_FOUND else "en"
        note = ans["note"].strip()
        if not cited:
            reply = NOT_FOUND[lang]
        else:  # the facts come from the cited records, never from the model's wording
            lines = "\n".join(f"[{i}] {answer_line(a, lang)}" for i, a in enumerate(cited, 1))
            label = "Orar oficial" if lang == "ro" else "Official timetable"
            reply = (note + "\n\n" if note else "") + lines + f"\n{label}: " + source_line(r)
        return Turn(reply, "search", "search_timetable", interpretation=interp, cited=cited, result=r,
                    json_retries=retries, corrected=corrected, answer_note=note)

    def _answer(self, message: str, records: list[dict], schema: dict, system: str) -> dict:
        numbered = "\n".join(f"[{i}] {activity_line(a, romanian_day=True)}"
                             for i, a in enumerate(records, 1)) or "(no records)"
        return self.llm.json(
            [{"role": "system", "content": system},
             {"role": "user", "content": f"Records:\n{numbered}\n\nStudent's question: {message}"}],
            schema, name="answer",
        )

    async def _solve(self, message: str, interp: dict, courses, groups, retries: int) -> Turn:
        ctx = {k: self.context.get(k) for k in ("academic_year", "semester", *CONTEXT_FIELDS, "group", "subgroup")}

        def build(i):
            return official_course_names(to_request(i, ctx, self.session_hard, self.session_excluded), courses)

        def errors(e: Exception) -> str:
            return describe_errors(e) if isinstance(e, ValidationError) else str(e)

        try:
            req = build(interp)
        except (ValidationError, UnknownCourse) as e:
            retries += 1
            interp = self._interpret(message, courses, groups, repair=(interp, errors(e)))
            try:
                req = build(interp)
            except (ValidationError, UnknownCourse) as e2:
                return Turn("I could not turn that into a valid request (" + errors(e2)
                            + "). Could you say it differently?", "clarify", "none", interpretation=interp,
                            json_retries=retries)
        request = req.model_dump(by_alias=True, exclude_none=True)
        for c in request["hard_constraints"]:
            if c["type"] == "refused_alternative" and c not in self.session_hard:
                self.session_hard.append(c)
        self.session_excluded = request["excluded_courses"]
        r = await self._call("solve_timetable", request=request)
        return Turn(format_solve(r), "solve", "solve_timetable", interpretation=interp, request=request,
                    result=r, json_retries=retries)


def mcp_caller(session) -> ToolCaller:
    """Call tools through an MCP ClientSession (stdio) or an in-memory mcp Client."""

    async def call(tool: str, args: dict) -> dict:
        res = await session.call_tool(tool, args)
        data = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
        if data:
            return data.get("result", data) if set(data) == {"result"} else data
        text = "".join(getattr(c, "text", "") for c in getattr(res, "content", []))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"status": "error", "message": text}

    return call
