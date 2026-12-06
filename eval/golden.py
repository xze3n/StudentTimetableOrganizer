"""Load and check golden scenarios against the frozen snapshot.

    python -m eval.golden eval/golden/dev.jsonl [more files...]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, fields
from pathlib import Path

from ingest.schema import Activity

from .snapshot import load_context

CATEGORIES = {
    "lookup", "extraction", "switching", "alternating_weeks", "unavailable",
    "missing_context", "nonexistent", "infeasible",
}
TOOLS = {"search_timetable", "solve_timetable", "fetch_timetable", "none"}
SPLITS = {"dev", "heldout", "example"}
ACTIVITY_FIELDS = {f.name for f in fields(Activity)}
CONTEXT_FIELDS = ("academic_year", "semester", "specialization", "teaching_language", "study_year")


@dataclass
class Scenario:
    raw: dict
    line: int

    @property
    def id(self) -> str:
        return self.raw.get("id", f"line {self.line}")

    @property
    def context(self) -> dict:
        return self.raw.get("context", {})

    @property
    def group(self) -> str | None:
        return self.context.get("group")

    @property
    def request(self) -> str:
        return self.raw["request"]

    @property
    def expected(self) -> dict:
        return self.raw.get("expected", {})

    def has_full_context(self) -> bool:
        return all(k in self.context for k in CONTEXT_FIELDS)

    def candidates(self) -> tuple[Activity, ...]:
        return load_context(*(self.context[k] for k in CONTEXT_FIELDS))

    def expected_activities(self) -> list[Activity]:
        """Resolve each expected selector to exactly one activity."""
        out = []
        acts = self.candidates()
        for selector in self.expected.get("activities") or []:
            found = [a for a in acts if all(getattr(a, k) == v for k, v in selector.items())]
            if len(found) != 1:
                raise ValueError(f"{self.id}: selector {selector} matches {len(found)} activities, expected 1")
            out.append(found[0])
        return out


def load(path: str | Path) -> list[Scenario]:
    scenarios = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            scenarios.append(Scenario(json.loads(line), n))
    return scenarios


def problems(s: Scenario, seen_ids: set[str]) -> list[str]:
    p = []
    r = s.raw
    for key in ("id", "split", "category", "author", "request", "expected"):
        if not r.get(key):
            p.append(f"missing {key}")
    if s.id in seen_ids:
        p.append("duplicate id")
    if r.get("split") not in SPLITS:
        p.append(f"split must be one of {sorted(SPLITS)}")
    if r.get("category") not in CATEGORIES:
        p.append(f"category must be one of {sorted(CATEGORIES)}")
    if s.expected.get("tool") not in TOOLS:
        p.append(f"expected.tool must be one of {sorted(TOOLS)}")
    if r.get("split") != "example" and (not r.get("reviewer") or r.get("reviewer") == r.get("author")):
        p.append("needs a reviewer other than the author")
    feasible = s.expected.get("feasible")
    if s.expected.get("tool") == "solve_timetable":
        if not isinstance(feasible, bool):
            p.append("scheduling scenarios need expected.feasible true or false")
        if not s.expected.get("constraints"):
            p.append("scheduling scenarios need expected.constraints")
    elif feasible is not None:
        p.append("expected.feasible must be null unless the tool is solve_timetable")
    for selector in s.expected.get("activities") or []:
        unknown = set(selector) - ACTIVITY_FIELDS
        if unknown:
            p.append(f"unknown activity fields {sorted(unknown)}")
    if not p and s.expected.get("activities"):
        if not s.has_full_context():
            p.append("expected activities need a full context to resolve")
        else:
            try:
                s.expected_activities()
            except (ValueError, LookupError, FileNotFoundError) as exc:
                p.append(str(exc))
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    args = ap.parse_args(argv)

    seen: set[str] = set()
    bad = 0
    scenarios = []
    for f in args.files:
        for s in load(f):
            for msg in problems(s, seen):
                print(f"{f}:{s.line} {s.id}: {msg}")
                bad += 1
            seen.add(s.id)
            scenarios.append(s)
    print(f"{len(scenarios)} scenarios, {bad} problems")
    print("by split:", dict(Counter(s.raw.get("split") for s in scenarios)))
    print("by category:", dict(Counter(s.raw.get("category") for s in scenarios)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
