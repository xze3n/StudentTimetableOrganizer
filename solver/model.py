"""CP-SAT timetable solver (Milestone 2, section 2.2).

Unit of choice: a *bundle* = all meetings of one course and activity type for
one formation (e.g. the "Fundamentele programarii" lab of 211/2). For each
course/type the student must attend, the solver picks exactly one bundle:
their own group's, or an alternative from another group or subgroup of the
same year. Whole-year activities (lectures, and seminars/labs held for the
whole year) are fixed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from ortools.sat.python import cp_model

from ingest.matching import normalize
from ingest.schema import Activity

from .request import (
    FewerDays, FreeDay, NotAfter, NotBefore, PreferFreeDay, RefusedAlternative,
    ShorterGaps, TimetableRequest, Unavailable,
)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
HOURS = range(7, 22)  # one-hour slots 07:00-22:00
SWITCH_COST = 1  # tie-breaker: fewer group changes


def hour(t: str) -> int:
    return int(t[:2])


def weeks_overlap(a: str, b: str) -> bool:
    return a == "all" or b == "all" or a == b


def overlaps(a: Activity, b: Activity) -> bool:
    return (
        a.day == b.day
        and a.start_time < b.end_time
        and b.start_time < a.end_time
        and weeks_overlap(a.week_pattern, b.week_pattern)
    )


def in_window(a: Activity, day: str, start: str, end: str) -> bool:
    return a.day == day and a.start_time < end and start < a.end_time


@dataclass(frozen=True)
class Bundle:
    course: str
    activity_type: str
    formation: str
    group: str | None
    subgroup: str | None
    activities: tuple[Activity, ...]

    @property
    def whole_year(self) -> bool:
        return self.group is None

    def describe(self) -> str:
        times = ", ".join(
            f"{a.day} {a.start_time}-{a.end_time}" + ("" if a.week_pattern == "all" else f" ({a.week_pattern} weeks)")
            for a in self.activities
        )
        return f"{self.course} {self.activity_type} {self.formation} [{times}]"


@dataclass
class Requirement:
    course: str
    activity_type: str
    own: list[Bundle]  # the student's published bundle(s); several when the subgroup is unknown
    options: list[Bundle]  # own + alternatives allowed by the hard constraints


@dataclass
class SolveResult:
    status: str  # "ok" | "infeasible"
    activities: list[Activity] = field(default_factory=list)
    changes: list[tuple[str, str]] = field(default_factory=list)  # (from formation bundle, to bundle)
    preference_report: list[dict] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)  # infeasible: why
    objective: int | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "activity_ids": [a.activity_id for a in self.activities],
            "activities": [a.to_dict() for a in self.activities],
            "changes": [{"from": f, "to": t} for f, t in self.changes],
            "preferences": self.preference_report,
            "conflicts": self.conflicts,
            "objective": self.objective,
        }


def build_bundles(activities: list[Activity]) -> list[Bundle]:
    grouped: dict[tuple, list[Activity]] = defaultdict(list)
    for a in activities:
        grouped[(a.course_name, a.activity_type, a.formation)].append(a)
    return [
        Bundle(c, t, f, acts[0].group, acts[0].subgroup, tuple(sorted(acts, key=lambda a: (a.day, a.start_time))))
        for (c, t, f), acts in grouped.items()
    ]


def _is_own(b: Bundle, group: str, subgroup: str | None) -> bool:
    if b.whole_year:
        return True
    if b.group != group:
        return False
    return b.subgroup is None or subgroup is None or b.subgroup == subgroup


def _refused(b: Bundle, r: RefusedAlternative) -> bool:
    return (
        normalize(b.course) == normalize(r.course)
        and b.activity_type == r.activity_type
        and b.group == r.group
        and (r.subgroup is None or b.subgroup == r.subgroup)
    )


def _blocked_by(b: Bundle, c) -> bool:
    if isinstance(c, Unavailable):
        return any(in_window(a, c.day, c.start, c.end) for a in b.activities)
    if isinstance(c, FreeDay):
        return any(a.day == c.day for a in b.activities)
    if isinstance(c, RefusedAlternative):
        return _refused(b, c)
    return False


def requirements(activities: list[Activity], request: TimetableRequest, hard=None) -> list[Requirement]:
    """What the student must attend, with the options each requirement allows."""
    ctx = request.context
    hard = request.hard_constraints if hard is None else hard
    excluded = {normalize(c) for c in request.excluded_courses}
    by_kind: dict[tuple[str, str], list[Bundle]] = defaultdict(list)
    for b in build_bundles(activities):
        if normalize(b.course) not in excluded:
            by_kind[(b.course, b.activity_type)].append(b)

    reqs = []
    for (course, kind), bundles in sorted(by_kind.items()):
        whole = [b for b in bundles if b.whole_year]
        if whole:  # fixed for everyone in the year
            for b in whole:
                reqs.append(Requirement(course, kind, [b], [b] if not any(_blocked_by(b, c) for c in hard) else []))
            continue
        own = [b for b in bundles if _is_own(b, ctx.group, ctx.subgroup)]
        if not own:
            continue  # not part of this group's timetable (e.g. a group-specific course)
        options = [b for b in bundles if not any(_blocked_by(b, c) for c in hard)]
        reqs.append(Requirement(course, kind, own, options))
    return reqs


def solve(activities: list[Activity], request: TimetableRequest, time_limit_s: float = 10.0) -> SolveResult:
    reqs = requirements(activities, request)
    model = cp_model.CpModel()

    x: dict[tuple[int, int], cp_model.IntVar] = {}
    for i, r in enumerate(reqs):
        for j, _ in enumerate(r.options):
            x[i, j] = model.NewBoolVar(f"x_{i}_{j}")
        model.AddExactlyOne([x[i, j] for j in range(len(r.options))])  # empty options -> infeasible

    chosen = [(i, j, b) for i, r in enumerate(reqs) for j, b in enumerate(r.options)]
    # No two selected bundles may overlap (taking week patterns into account).
    for (i1, j1, b1), (i2, j2, b2) in combinations(chosen, 2):
        if i1 != i2 and any(overlaps(a, b) for a in b1.activities for b in b2.activities):
            model.AddBoolOr([x[i1, j1].Not(), x[i2, j2].Not()])

    # Day and hour occupancy for preferences.
    day_used = {d: model.NewBoolVar(f"day_{d}") for d in DAYS}
    occ = {(d, h): model.NewBoolVar(f"occ_{d}_{h}") for d in DAYS for h in HOURS}
    covering: dict[tuple[str, int], list] = defaultdict(list)
    on_day: dict[str, list] = defaultdict(list)
    for i, j, b in chosen:
        for a in b.activities:
            on_day[a.day].append(x[i, j])
            for h in range(hour(a.start_time), hour(a.end_time)):
                covering[a.day, h].append(x[i, j])
    for d in DAYS:
        for v in on_day[d]:
            model.AddImplication(v, day_used[d])
        model.AddBoolOr(on_day[d]).OnlyEnforceIf(day_used[d]) if on_day[d] else model.Add(day_used[d] == 0)
        for h in HOURS:
            vs = covering[d, h]
            for v in vs:
                model.AddImplication(v, occ[d, h])
            model.AddBoolOr(vs).OnlyEnforceIf(occ[d, h]) if vs else model.Add(occ[d, h] == 0)

    terms = []  # (weight, expression, preference index)
    pref_exprs = []
    for k, p in enumerate(request.preferences):
        weight = 10 ** (6 - p.priority)
        if isinstance(p, NotBefore):
            expr = sum(
                x[i, j] for i, j, b in chosen for a in b.activities
                if (p.day is None or a.day == p.day) and a.start_time < p.time
            )
        elif isinstance(p, NotAfter):
            expr = sum(
                x[i, j] for i, j, b in chosen for a in b.activities
                if (p.day is None or a.day == p.day) and a.end_time > p.time
            )
        elif isinstance(p, PreferFreeDay):
            expr = day_used[p.day]
        elif isinstance(p, FewerDays):
            expr = sum(day_used.values())
        elif isinstance(p, ShorterGaps):
            gaps = []
            hs = list(HOURS)
            for d in DAYS:
                for n, h in enumerate(hs[1:-1], start=1):
                    before = model.NewBoolVar(f"b_{d}_{h}")
                    after = model.NewBoolVar(f"a_{d}_{h}")
                    model.AddMaxEquality(before, [occ[d, g] for g in hs[:n]])
                    model.AddMaxEquality(after, [occ[d, g] for g in hs[n + 1:]])
                    gap = model.NewBoolVar(f"g_{d}_{h}")
                    model.Add(gap >= before + after - 1 - occ[d, h])
                    gaps.append(gap)
            expr = sum(gaps)
        else:  # pragma: no cover - schema guarantees the types
            continue
        pref_exprs.append((k, p, expr))
        terms.append(weight * expr)

    switches = sum(
        x[i, j] for i, r in enumerate(reqs) for j, b in enumerate(r.options) if b not in r.own
    )
    model.Minimize(sum(terms) + SWITCH_COST * switches)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return SolveResult("infeasible", conflicts=explain_infeasible(activities, request, reqs))

    picked = [b for i, j, b in chosen if solver.Value(x[i, j])]
    acts = sorted({a for b in picked for a in b.activities}, key=lambda a: (DAYS.index(a.day), a.start_time))
    changes = []
    for i, r in enumerate(reqs):
        b = next(b for j, b in enumerate(r.options) if solver.Value(x[i, j]))
        if b not in r.own:
            changes.append((" / ".join(o.describe() for o in r.own), b.describe()))
    report = [
        {"preference": p.model_dump(by_alias=True), "violations": int(solver.Value(expr))}
        for _, p, expr in pref_exprs
    ]
    return SolveResult("ok", acts, changes, report, objective=int(solver.ObjectiveValue()))


def _feasible(activities, request, hard) -> bool:
    req = request.model_copy(update={"hard_constraints": hard, "preferences": []})
    reqs = requirements(activities, req)
    if any(not r.options for r in reqs):
        return False
    model = cp_model.CpModel()
    x = {(i, j): model.NewBoolVar("") for i, r in enumerate(reqs) for j in range(len(r.options))}
    for i, r in enumerate(reqs):
        model.AddExactlyOne([x[i, j] for j in range(len(r.options))])
    chosen = [(i, j, b) for i, r in enumerate(reqs) for j, b in enumerate(r.options)]
    for (i1, j1, b1), (i2, j2, b2) in combinations(chosen, 2):
        if i1 != i2 and any(overlaps(a, b) for a in b1.activities for b in b2.activities):
            model.AddBoolOr([x[i1, j1].Not(), x[i2, j2].Not()])
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 5
    return s.Solve(model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)


def explain_infeasible(activities, request: TimetableRequest, reqs: list[Requirement]) -> list[str]:
    """Human-readable reasons, so the assistant can ask what the student can change."""
    reasons = []
    # 1. Whole-year activities that clash with each other: usually parallel optional courses.
    fixed = [r.own[0] for r in reqs if r.own and r.own[0].whole_year]
    for b1, b2 in combinations(fixed, 2):
        if b1.course != b2.course and any(overlaps(a, b) for a in b1.activities for b in b2.activities):
            reasons.append(
                f"'{b1.course}' and '{b2.course}' are held at the same time for the whole year; "
                "they are probably optional courses. Which of them does the student take?"
            )
    # 2. Requirements left with no option by the hard constraints.
    for r in reqs:
        if not r.options:
            blockers = [
                c for c in request.hard_constraints
                if all(_blocked_by(b, c) for b in r.own)
            ]
            what = "; ".join(_describe_constraint(c) for c in blockers) or "the hard constraints"
            reasons.append(f"No possible {r.activity_type} for '{r.course}': {what} rules out every option.")
    # 3. Hard constraints whose removal alone makes the request feasible.
    if not reasons:
        for c in request.hard_constraints:
            rest = [o for o in request.hard_constraints if o is not c]
            if _feasible(activities, request, rest):
                reasons.append(f"Without '{_describe_constraint(c)}' a valid timetable exists.")
    if not reasons:
        reasons.append("The hard constraints together leave no conflict-free timetable.")
    return reasons


def _describe_constraint(c) -> str:
    if isinstance(c, Unavailable):
        return f"unavailable {c.day} {c.start}-{c.end}"
    if isinstance(c, FreeDay):
        return f"free {c.day}"
    if isinstance(c, RefusedAlternative):
        sub = f"/{c.subgroup}" if c.subgroup else ""
        return f"refused {c.course} {c.activity_type} of {c.group}{sub}"
    return str(c)
