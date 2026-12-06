"""Scheduling check: run the solver and validator on golden scheduling scenarios.

    python -m eval.scheduling eval/golden/dev.jsonl --out docs/results/scheduling-dev.json

Each scenario's expected structured request is given to the solver directly,
so this measures the solver and the validator alone, not the language model's
extraction (that comes in Week 11). Runs on the frozen snapshot, no network.
The held-out file is only run once, in Week 13, on the frozen system.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from solver.model import solve
from solver.request import TimetableRequest
from validator.check import validate

from .golden import CONTEXT_FIELDS, load
from .snapshot import load_context


def evaluate(scenarios) -> dict:
    rows = []
    for s in scenarios:
        if s.expected.get("tool") != "solve_timetable" or not s.expected.get("constraints"):
            continue
        req = TimetableRequest.model_validate(s.expected["constraints"])
        official = list(load_context(*(s.expected["constraints"]["context"][k] for k in CONTEXT_FIELDS)))
        t0 = time.perf_counter()
        result = solve(official, req)
        elapsed = time.perf_counter() - t0
        row = {
            "id": s.id,
            "category": s.raw["category"],
            "expected_feasible": s.expected.get("feasible"),
            "status": result.status,
            "seconds": round(elapsed, 2),
        }
        if result.status == "ok":
            check = validate([a.activity_id for a in result.activities], official, req)
            row.update(
                valid=check.valid,
                violations=check.violations,
                changes=[f"{f} -> {t}" for f, t in result.changes],
                preference_violations=[p["violations"] for p in result.preference_report],
            )
        else:
            row["conflicts"] = result.conflicts
        expected = s.expected.get("feasible")
        row["matches_expected"] = None if expected is None else expected == (result.status == "ok")
        rows.append(row)
    return {
        "scenarios": len(rows),
        "feasible": sum(r["status"] == "ok" for r in rows),
        "valid": sum(bool(r.get("valid")) for r in rows),
        "mismatches": [r["id"] for r in rows if r["matches_expected"] is False],
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    report = evaluate(load(args.path))
    for r in report["rows"]:
        tag = "valid" if r.get("valid") else r["status"]
        print(f"{r['id']:7} {r['category']:12} {tag:10} expected feasible={r['expected_feasible']} ({r['seconds']}s)")
        for line in r.get("changes", []) + r.get("violations", []) + r.get("conflicts", []):
            print(f"        {line}")
    print(f"{report['valid']}/{report['scenarios']} valid schedules; mismatches: {report['mismatches'] or 'none'}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    ok = not report["mismatches"] and all(r.get("valid", True) for r in report["rows"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
