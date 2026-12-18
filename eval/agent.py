"""End-to-end agent evaluation on golden scenarios (model comparison, Milestone 2 section 7).

    python -m eval.agent eval/golden/dev.jsonl --model qwen3.5-4b --out docs/results/agent-dev-qwen3.5-4b.json

Each scenario runs in a fresh conversation: the agent gets the scenario's
known context and the student's message, and talks to the real MCP server,
whose tools read the frozen evaluation snapshot (no network). The chat model
must be loaded in LM Studio.

Scores per scenario:
- tool: the main tool the agent used equals expected.tool (``none`` = asked or refused);
- json_ok: the model's first interpretation was valid JSON for the schema;
- extraction: hard constraints, preferences and excluded courses compared as
  sets with the expected request (micro precision/recall/F1), plus the subgroup;
- citations: lookups cite every expected activity; questions about activities
  that do not exist cite nothing;
- schedule: a returned schedule passed the validator, and feasibility matches;
- latency: seconds per turn and model calls.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from agent.agent import Agent, mcp_caller
from agent.llm import LLM
from ingest.matching import normalize
from ingest.store import TimetableStore
from mcp_server import server
from mcp_server.tools import Toolbox
from retrieval.tfidf import TfidfRetriever

from .golden import load
from .snapshot import SNAPSHOT_DIR

EVAL_CHROMA_DIR = Path("data") / "chroma-eval"


def saved_pages(url: str) -> str:
    folder = SNAPSHOT_DIR / url.split("/orar/")[1].split("/")[0]
    return (folder / url.rsplit("/", 1)[1]).read_bytes().decode("iso-8859-2")


def make_retriever_factory(kind: str):
    if kind == "tfidf":
        return TfidfRetriever
    from retrieval.hybrid import HybridRetriever
    from retrieval.vector import ChromaRetriever, LMStudioEmbedder

    embedder = LMStudioEmbedder()

    def factory(activities):
        return HybridRetriever(TfidfRetriever(activities), ChromaRetriever(activities, embedder, persist_dir=EVAL_CHROMA_DIR))

    return factory


def items(request: dict | None) -> set[tuple]:
    if not request:
        return set()
    out = set()
    for c in request.get("hard_constraints", []):
        t = c["type"]
        if t == "unavailable":
            out.add((t, c["day"], c["from"], c["to"]))
        elif t == "free_day":
            out.add((t, c["day"]))
        else:
            out.add((t, normalize(c["course"]), c["activity_type"], c["group"], c.get("subgroup")))
    for p in request.get("preferences", []):
        t = p["type"]
        if t in ("not_before", "not_after"):
            out.add(("pref_" + t, p.get("day"), p["time"]))
        elif t == "free_day":
            out.add(("pref_free_day", p["day"]))
        else:
            out.add(("pref_" + t,))
    for c in request.get("excluded_courses", []):
        out.add(("excluded", normalize(c)))
    return out


def matches(selector: dict, activity: dict) -> bool:
    return all(activity.get(k) == v for k, v in selector.items())


async def run_scenario(s, llm: LLM) -> dict:
    async with server_client() as client:
        ag = Agent(mcp_caller(client), llm, context=dict(s.context))
        try:
            t = await ag.turn(s.request)
        except Exception as e:  # a crash counts as a failed scenario, not a failed run
            return {"id": s.id, "category": s.raw["category"], "error": f"{type(e).__name__}: {e}",
                    "tool_ok": False, "json_ok": False}
    exp = s.expected
    row = {
        "id": s.id, "category": s.raw["category"], "expected_tool": exp.get("tool"), "tool": t.tool,
        "tool_ok": t.tool == exp.get("tool"), "json_ok": t.json_retries == 0, "action": t.action,
        "seconds": t.seconds, "llm_calls": t.llm_calls, "reply": t.reply,
    }
    if exp.get("constraints"):
        want, got = items(exp["constraints"]), items(t.request)
        row.update(expected_items=sorted(map(str, want)), got_items=sorted(map(str, got)),
                   tp=len(want & got), fp=len(got - want), fn=len(want - got))
        want_sub = exp["constraints"]["context"].get("subgroup")
        row["subgroup_ok"] = (ag.context.get("subgroup") or None) == want_sub
    if exp.get("tool") == "search_timetable":
        sel = exp.get("activities") or []
        if sel:
            row["citations_ok"] = all(any(matches(x, a) for a in t.cited) for x in sel)
        else:
            row["citations_ok"] = not t.cited
        row["cited"] = [f"{a['course_name']} {a['activity_type']} {a['formation']}" for a in t.cited]
    if t.tool == "solve_timetable" and t.result:
        row["solve_status"] = t.result.get("status")
        if t.result.get("status") == "ok":
            row["schedule_valid"] = bool(t.result.get("validation", {}).get("valid"))
        if exp.get("feasible") is not None:
            row["feasible_ok"] = (t.result.get("status") == "ok") == exp["feasible"]
    return row


_toolbox: Toolbox | None = None


def server_client():
    from mcp.client import Client

    server._toolbox = _toolbox
    return Client(server.mcp)


def summarize(rows: list[dict]) -> dict:
    def rate(key):
        vals = [r[key] for r in rows if key in r]
        return round(sum(vals) / len(vals), 3) if vals else None

    tp = sum(r.get("tp", 0) for r in rows)
    fp = sum(r.get("fp", 0) for r in rows)
    fn = sum(r.get("fn", 0) for r in rows)
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    secs = sorted(r["seconds"] for r in rows if "seconds" in r)
    return {
        "scenarios": len(rows),
        "tool_accuracy": rate("tool_ok"),
        "valid_json_rate": rate("json_ok"),
        "extraction_precision": round(p, 3),
        "extraction_recall": round(rc, 3),
        "extraction_f1": round(2 * p * rc / (p + rc), 3) if p + rc else 0.0,
        "subgroup_accuracy": rate("subgroup_ok"),
        "citation_accuracy": rate("citations_ok"),
        "schedule_valid_rate": rate("schedule_valid"),
        "feasibility_accuracy": rate("feasible_ok"),
        "median_seconds": secs[len(secs) // 2] if secs else None,
        "total_seconds": round(sum(secs), 1),
        "errors": [r["id"] for r in rows if "error" in r],
    }


async def evaluate(scenarios, llm: LLM, retriever: str) -> dict:
    global _toolbox
    _toolbox = Toolbox(TimetableStore(":memory:"), page_getter=saved_pages,
                       retriever_factory=make_retriever_factory(retriever))
    rows = []
    for s in scenarios:
        row = await run_scenario(s, llm)
        rows.append(row)
        flag = "ok " if row.get("tool_ok") else "BAD"
        print(f"{s.id:7} {flag} tool={row.get('tool')} ({row.get('seconds', '-')}s)"
              + (f" F1 items tp={row['tp']} fp={row['fp']} fn={row['fn']}" if "tp" in row else "")
              + (f" citations={row['citations_ok']}" if "citations_ok" in row else "")
              + (f" error={row['error']}" if "error" in row else ""), flush=True)
    return {"summary": summarize(rows), "rows": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path")
    ap.add_argument("--model", help="LM Studio model id (default: STO_MODEL or the agent default)")
    ap.add_argument("--retriever", choices=["hybrid", "tfidf"], default="hybrid")
    ap.add_argument("--only", nargs="*", help="scenario ids to run")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if "heldout" in Path(args.path).name and "--i-am-week-13" not in sys.argv:
        print("The held-out set is run once, on the frozen system, in Week 13.", file=sys.stderr)
        return 2
    llm = LLM(args.model)
    if not llm.available():
        print(f"Model {llm.model} is not available in LM Studio.", file=sys.stderr)
        return 1
    scenarios = [s for s in load(args.path) if not args.only or s.id in args.only]
    report = asyncio.run(evaluate(scenarios, llm, args.retriever))
    report.update(model=llm.model, retriever=args.retriever, files=[args.path],
                  run_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    print(json.dumps(report["summary"], indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
