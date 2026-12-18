"""Command-line chat with the timetable assistant, over the MCP server (stdio).

    python -m mcp_server.chat
    python -m mcp_server.chat --context 2026-2027 1 Informatica romana 2 221 2

Plain messages go to the agent: the local model (LM Studio, ``STO_MODEL``)
turns them into tool calls and structured requests, Python validates them,
and the MCP tools answer from the official timetable. Without a loaded model
the loop still works, sending messages straight to search_timetable.

Commands:
    /context 2026-2027 1 Informatica romana 2 211 [2]   set the student context
    /fetch [refresh]                                    load or refresh the timetable
    /solve request.json                                 build and validate a timetable
    /validate request.json id1 id2 ...                  check a proposed schedule
    /quit
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, get_default_environment, stdio_client

from agent.agent import Agent, mcp_caller
from agent.format import format_search, format_solve, format_validation
from agent.llm import LLM


class Chat:
    def __init__(self, session: ClientSession, agent: Agent | None = None):
        self.session = session
        self.agent = agent
        self.context: dict[str, Any] | None = agent.context if agent else None
        self.last_ids: list[str] = []

    async def call(self, tool: str, **args) -> dict:
        res = await self.session.call_tool(tool, args)
        if getattr(res, "structuredContent", None):
            data = res.structuredContent
            return data.get("result", data) if set(data) == {"result"} else data
        text = "".join(getattr(c, "text", "") for c in getattr(res, "content", []))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"status": "error", "message": text}

    def _has_context(self) -> bool:
        return bool(self.context) and all(self.context.get(k) for k in ("specialization", "teaching_language", "study_year"))

    def _ctx_args(self) -> dict:
        c = self.context
        return {k: c[k] for k in ("academic_year", "semester", "specialization", "teaching_language", "study_year")}

    async def handle(self, line: str) -> str | None:
        if not line.strip():
            return ""
        if not line.startswith("/"):
            if self.agent is not None:
                turn = await self.agent.turn(line)
                if turn.result and turn.result.get("activity_ids"):
                    self.last_ids = turn.result["activity_ids"]
                return turn.reply
            if not self._has_context():
                return "Set your context first, e.g. /context 2026-2027 1 Informatica romana 2 211 2"
            r = await self.call("search_timetable", question=line, group=self.context.get("group"), **self._ctx_args())
            return format_search(r)
        cmd, *args = shlex.split(line)
        if cmd == "/quit":
            return None
        if cmd == "/context":
            if len(args) < 6:
                return "Usage: /context <year> <semester> <specialization> <language> <study year> <group> [subgroup]"
            year, sem, spec, lang, sy, group, *sub = args
            self.context = self.context if self.context is not None else {}
            self.context.update({
                "academic_year": year, "semester": int(sem), "specialization": spec,
                "teaching_language": lang, "study_year": int(sy), "group": group,
                "subgroup": sub[0] if sub else None,
            })
            return f"Context set: {spec} ({lang}), year {sy}, group {group}{'/' + sub[0] if sub else ''}."
        if not self._has_context():
            return "Set your context first with /context."
        if cmd == "/fetch":
            r = await self.call("fetch_timetable", refresh=args[:1] == ["refresh"], **self._ctx_args())
            return r.get("message", json.dumps(r))
        if cmd == "/solve":
            if not args:
                return "Usage: /solve request.json"
            req = json.loads(Path(args[0]).read_text(encoding="utf-8"))
            req.setdefault("context", self.context)
            r = await self.call("solve_timetable", request=req)
            self.last_ids = r.get("activity_ids", [])
            return format_solve(r)
        if cmd == "/validate":
            if not args:
                return "Usage: /validate request.json [activity ids...] (defaults to the last solved schedule)"
            req = json.loads(Path(args[0]).read_text(encoding="utf-8"))
            req.setdefault("context", self.context)
            r = await self.call("validate_timetable", activity_ids=args[1:] or self.last_ids, request=req)
            return format_validation(r)
        return f"Unknown command {cmd}."


async def run(server_cmd: list[str], context: dict | None = None, use_llm: bool = True) -> None:
    # The stdio client only passes a few safe variables on; forward our settings too.
    env = {**get_default_environment(), **{k: v for k, v in os.environ.items() if k.startswith("STO_")}}
    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            agent = None
            if use_llm:
                llm = LLM()
                if llm.available():
                    agent = Agent(mcp_caller(session), llm, context=context)
                else:
                    print(f"Model {llm.model} is not loaded in LM Studio; plain messages go to search only.")
            chat = Chat(session, agent)
            if agent is None and context:
                chat.context = dict(context)
            print("Student Timetable Organizer. Ask about your timetable, or /quit to exit.")
            while True:
                try:
                    line = await asyncio.to_thread(input, "> ")
                except EOFError:
                    break
                try:
                    reply = await chat.handle(line)
                except Exception as e:  # keep the loop alive on bad input
                    reply = f"Error: {type(e).__name__}: {e}"
                if reply is None:
                    break
                print(reply)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Chat with the timetable assistant.")
    ap.add_argument("--context", nargs="+", metavar="FIELD",
                    help="year semester specialization language study_year [group [subgroup]]")
    ap.add_argument("--no-llm", action="store_true", help="do not use the language model")
    args = ap.parse_args(argv)
    context = None
    if args.context:
        keys = ["academic_year", "semester", "specialization", "teaching_language", "study_year", "group", "subgroup"]
        context = dict(zip(keys, args.context))
        for k in ("semester", "study_year"):
            if k in context:
                context[k] = int(context[k])
    asyncio.run(run([sys.executable, "-m", "mcp_server.server"], context, use_llm=not args.no_llm))


if __name__ == "__main__":
    main()
