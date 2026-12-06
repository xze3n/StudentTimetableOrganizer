"""Independent validation of a proposed timetable (Milestone 2, section 2.3).

This module deliberately shares no logic with the solver: it re-derives what
the student must attend from the official records and checks the proposal
against them. A schedule is only shown to the student when this passes.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ingest.matching import normalize
from ingest.schema import Activity
from solver.request import FreeDay, RefusedAlternative, TimetableRequest, Unavailable


@dataclass
class ValidationResult:
    valid: bool
    violations: list[str] = field(default_factory=list)
    snapshot_id: str | None = None

    def to_dict(self) -> dict:
        return {"valid": self.valid, "violations": self.violations, "snapshot_id": self.snapshot_id}


def _clash(a: Activity, b: Activity) -> bool:
    same_weeks = "all" in (a.week_pattern, b.week_pattern) or a.week_pattern == b.week_pattern
    return a.day == b.day and a.start_time < b.end_time and b.start_time < a.end_time and same_weeks


def _label(a: Activity) -> str:
    weeks = "" if a.week_pattern == "all" else f", {a.week_pattern} weeks"
    return f"{a.course_name} {a.activity_type} {a.formation} ({a.day} {a.start_time}-{a.end_time}{weeks})"


def validate(
    activity_ids: list[str],
    official: list[Activity],
    request: TimetableRequest,
    snapshot_id: str | None = None,
) -> ValidationResult:
    v: list[str] = []
    by_id = {a.activity_id: a for a in official}
    ctx = request.context
    excluded = {normalize(c) for c in request.excluded_courses}

    # 1. Every proposed activity exists in the official snapshot.
    proposed = []
    for aid in activity_ids:
        if aid in by_id:
            proposed.append(by_id[aid])
        else:
            v.append(f"Activity {aid} is not in the official timetable snapshot.")
    if len(set(activity_ids)) != len(activity_ids):
        v.append("The proposal lists the same activity more than once.")

    cohort = {a.cohort_code for a in official}
    for a in proposed:
        # 4. Alternatives stay within the student's specialization, language and year.
        if a.cohort_code not in cohort:
            v.append(f"{_label(a)} belongs to another year or programme.")
        if normalize(a.course_name) in excluded:
            v.append(f"{_label(a)} is a course the student said they do not take.")

    # 2-3. Coverage: what the student's own published timetable contains.
    def own(a: Activity) -> bool:
        if a.group is None:
            return True
        if a.group != ctx.group:
            return False
        return a.subgroup is None or ctx.subgroup is None or a.subgroup == ctx.subgroup

    official_by_kind = defaultdict(list)
    for a in official:
        if normalize(a.course_name) not in excluded:
            official_by_kind[(a.course_name, a.activity_type)].append(a)
    proposed_by_kind = defaultdict(list)
    for a in proposed:
        proposed_by_kind[(a.course_name, a.activity_type)].append(a)

    for kind, acts in official_by_kind.items():
        whole_year = [a for a in acts if a.group is None]
        if whole_year:
            for a in whole_year:  # lectures and other whole-year activities: always required
                if a not in proposed:
                    v.append(f"Missing whole-year activity {_label(a)}.")
            continue
        if not any(own(a) for a in acts):
            continue  # not part of this group's timetable
        chosen = proposed_by_kind.get(kind, [])
        formations = {a.formation for a in chosen}
        if not chosen:
            v.append(f"No {kind[1]} for '{kind[0]}' in the proposal.")
        elif len(formations) > 1:
            v.append(f"'{kind[0]}' {kind[1]} is taken with several groups at once: {sorted(formations)}.")
        else:
            [f] = formations
            meetings = [a for a in acts if a.formation == f]
            if set(meetings) != set(chosen):
                v.append(f"'{kind[0]}' {kind[1]} of {f} is only partly included.")

    for kind, chosen in proposed_by_kind.items():
        if kind not in official_by_kind and normalize(kind[0]) not in excluded:
            v.append(f"'{kind[0]}' {kind[1]} is not part of this timetable.")

    # 5-6. Hard constraints, including refused alternatives.
    for c in request.hard_constraints:
        for a in proposed:
            if isinstance(c, Unavailable) and a.day == c.day and a.start_time < c.end and c.start < a.end_time:
                v.append(f"{_label(a)} falls in the unavailable period {c.day} {c.start}-{c.end}.")
            elif isinstance(c, FreeDay) and a.day == c.day:
                v.append(f"{_label(a)} is on {c.day}, which must stay free.")
            elif (
                isinstance(c, RefusedAlternative)
                and normalize(a.course_name) == normalize(c.course)
                and a.activity_type == c.activity_type
                and a.group == c.group
                and (c.subgroup is None or a.subgroup == c.subgroup)
            ):
                v.append(f"{_label(a)} is an alternative the student reported as refused.")

    # 7. No overlaps, taking odd/even weeks into account.
    for i, a in enumerate(proposed):
        for b in proposed[i + 1:]:
            if _clash(a, b):
                v.append(f"{_label(a)} overlaps with {_label(b)}.")

    return ValidationResult(not v, v, snapshot_id)
