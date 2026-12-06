"""Command-line chat loop that talks to the MCP server over stdio.

    python -m mcp_server.chat

This first version has no language model: a plain message is sent to
search_timetable, and commands call the other tools. In Week 11 Qwen takes
over turning messages into tool calls and structured requests; the loop, the
MCP connection and the tool contracts stay the same.

Commands:
    /context 2026-2027 1 Informatica romana 2 211 [2]   set the student context
    /fetch [refresh]                                    load or refresh the timetable
    /solve request.json                                 build and validate a timetable
    /validate request.json id1 id2 ...                  check a proposed schedule
    /quit
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, get_default_environment, stdio_client


class Chat:
    def __init__(self, session: ClientSession):
        self.session = session
        self.context: dict[str, Any] | None = None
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

    def _ctx_args(self) -> dict:
        c = self.context
        return {k: c[k] for k in ("academic_year", "semester", "specialization", "teaching_language", "study_year")}

    async def handle(self, line: str) -> str | None:
        if not line.strip():
            return ""
        if not line.startswith("/"):
            if self.context is None:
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
            self.context = {
                "academic_year": year, "semester": int(sem), "specialization": spec,
                "teaching_language": lang, "study_year": int(sy), "group": group,
                "subgroup": sub[0] if sub else None,
            }
            return f"Context set: {spec} ({lang}), year {sy}, group {group}{'/' + sub[0] if sub else ''}."
        if self.context is None:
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


def _act(a: dict) -> str:
    weeks = "" if a["week_pattern"] == "all" else f", {a['week_pattern']} weeks"
    return (f"{a['day']} {a['start_time']}-{a['end_time']}{weeks}: {a['course_name']} "
            f"({a['activity_type']}, {a['formation']}), room {a['room']}, {a['teacher']}")


def format_search(r: dict) -> str:
    if r.get("status") != "ok":
        return r.get("message", json.dumps(r))
    if not r["results"]:
        return "I found nothing matching that in the official timetable."
    lines = [_act(a) for a in r["results"]]
    lines.append(f"Source: {r['source_url']} (snapshot {r['snapshot_id']}, fetched {r['fetched_at']})")
    return "\n".join(lines)


def format_validation(r: dict) -> str:
    if r.get("status") not in ("ok",):
        return json.dumps(r, indent=2, ensure_ascii=False)
    if r["valid"]:
        return f"Valid against snapshot {r['snapshot_id']}."
    return "Not valid:\n" + "\n".join(f"- {v}" for v in r["violations"])


def format_solve(r: dict) -> str:
    status = r.get("status")
    if status == "infeasible":
        return "No timetable satisfies all the hard constraints:\n" + "\n".join(f"- {c}" for c in r["conflicts"])
    if status == "unverified":
        return "I built a schedule but could not verify it, so I am not showing it:\n" + format_validation(r["validation"])
    if status != "ok":
        return json.dumps(r, indent=2, ensure_ascii=False)
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    acts = sorted(r["activities"], key=lambda a: (order.index(a["day"]), a["start_time"]))
    lines = [_act(a) for a in acts]
    for ch in r["changes"]:
        lines.append(f"Changed: {ch['from']} -> {ch['to']}")
    for p in r["preferences"]:
        pref = {k: v for k, v in p["preference"].items() if v is not None}
        n = p["violations"]
        lines.append(f"Preference {pref}: {'kept' if n == 0 else f'missed {n} time(s)'}")
    lines.append(f"Validated against snapshot {r['snapshot_id']} ({r['source_url']}).")
    return "\n".join(lines)


async def run(server_cmd: list[str]) -> None:
    # The stdio client only passes a few safe variables on; forward our settings too.
    env = {**get_default_environment(), **{k: v for k, v in os.environ.items() if k.startswith("STO_")}}
    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            chat = Chat(session)
            print("Student Timetable Organizer. /context to start, /quit to exit.")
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


def main() -> None:
    asyncio.run(run([sys.executable, "-m", "mcp_server.server"]))


if __name__ == "__main__":
    main()
