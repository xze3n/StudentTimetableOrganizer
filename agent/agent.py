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
   numbered citations; schedules are formatted by Python.

Context, refusals and excluded courses last for the current conversation only.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date

from pydantic import ValidationError

from .format import activity_line, format_solve, source_line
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
    "properties": {"answer": {"type": "string"}, "cited": {"type": "array", "items": {"type": "integer"}}},
    "required": ["answer", "cited"],
    "additionalProperties": False,
}
ANSWER_SYSTEM = """You answer a student's question about the official UBB timetable using ONLY the numbered records below.
- Answer in the student's language (Romanian or English), briefly.
- Use the exact day, time, room and teacher from the records. "odd weeks" = sapt. 1, "even weeks" = sapt. 2; if two activities share a slot in alternating weeks, explain the alternation.
- "cited" lists the numbers of the records your answer uses.
- If none of the records answers the question (for example the course does not exist), say that the timetable has no such activity and cite nothing. Never guess or use the closest match.
- Never say that a teacher approved a change.
"""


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


class Agent:
    def __init__(self, tools: ToolCaller, llm: LLM | None = None, context: dict | None = None):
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
        r = await self._call(
            "search_timetable", question=interp.get("question") or message, **self._ctx_args(),
            group=self.context.get("group"), subgroup=self.context.get("subgroup"),
            course=course, activity_type=interp.get("activity_type"), day=interp.get("day"),
        )
        if r.get("status") != "ok":
            msg = r.get("message") or "; ".join(e["message"] for e in r.get("errors", []))
            return Turn(msg, "search", "search_timetable", interpretation=interp, result=r, json_retries=retries)
        records = r["results"][:12]
        numbered = "\n".join(f"[{i}] {activity_line(a)}" for i, a in enumerate(records, 1)) or "(no records)"
        ans = self.llm.json(
            [{"role": "system", "content": ANSWER_SYSTEM},
             {"role": "user", "content": f"Records:\n{numbered}\n\nStudent's question: {message}"}],
            ANSWER_SCHEMA, name="answer",
        )
        cited = [records[i - 1] for i in dict.fromkeys(ans["cited"]) if 1 <= i <= len(records)]
        reply = ans["answer"].strip()
        if cited:
            reply += "\n\nSources:\n" + "\n".join(f"[{i}] {activity_line(a)}" for i, a in enumerate(cited, 1))
            reply += "\nOfficial timetable: " + source_line(r)
        return Turn(reply, "search", "search_timetable", interpretation=interp, cited=cited, result=r,
                    json_retries=retries)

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
