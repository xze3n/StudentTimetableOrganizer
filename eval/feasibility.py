"""Independent feasibility check for the golden scheduling scenarios.

    python -m eval.feasibility eval/golden/heldout.jsonl

Uses neither solver/ nor validator/: plain backtracking over the frozen snapshot.
Rules (Milestone 2, 2.2): every whole-year activity is required; for each
course/type the group has, exactly one formation of that course/type in the
year is taken, with all its meetings; hard constraints remove options; no two
chosen meetings overlap on the same day in the same weeks.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict

from .snapshot import load_context

FIELDS = ("academic_year", "semester", "specialization", "teaching_language", "study_year")


def clash(a, b):
    weeks = a.week_pattern == "all" or b.week_pattern == "all" or a.week_pattern == b.week_pattern
    return weeks and a.day == b.day and a.start_time < b.end_time and b.start_time < a.end_time


def blocked(a, hard, formation_group, formation_sub):
    for c in hard:
        t = c["type"]
        if t == "unavailable" and a.day == c["day"] and a.start_time < c["to"] and c["from"] < a.end_time:
            return f"unavailable {c['day']} {c['from']}-{c['to']}"
        if t == "free_day" and a.day == c["day"]:
            return f"free {c['day']}"
        if (t == "refused_alternative" and a.course_name.lower() == c["course"].lower()
                and a.activity_type == c["activity_type"] and formation_group == c["group"]
                and (c.get("subgroup") is None or formation_sub == c["subgroup"])):
            return "refused"
    return None


def check(req):
    ctx = req["context"]
    acts = load_context(*(ctx[k] for k in FIELDS))
    excluded = {c.lower() for c in req.get("excluded_courses", [])}
    hard = req.get("hard_constraints", [])
    acts = [a for a in acts if a.course_name.lower() not in excluded]

    whole = [a for a in acts if a.group is None]
    problems = []
    for a in whole:
        why = blocked(a, hard, None, None)
        if why:
            problems.append(f"lecture {a.course_name} {a.activity_type} {a.day} {a.start_time}-{a.end_time}: {why}")
    for i, a in enumerate(whole):
        for b in whole[i + 1:]:
            if clash(a, b):
                problems.append(f"lectures clash: {a.course_name} / {b.course_name} {a.day} {a.start_time}")
    if problems:
        return False, problems, None

    kinds_with_whole = {(a.course_name, a.activity_type) for a in whole}
    formations = defaultdict(lambda: defaultdict(list))
    for a in acts:
        if a.group is not None:
            formations[(a.course_name, a.activity_type)][a.formation].append(a)
    choices = []
    for kind, forms in sorted(formations.items()):
        if kind in kinds_with_whole:
            continue
        if not any(ms[0].group == ctx["group"] for ms in forms.values()):
            continue  # not in this group's timetable
        opts = []
        for f, ms in sorted(forms.items()):
            if not any(blocked(m, hard, m.group, m.subgroup) for m in ms):
                if not any(clash(m, w) for m in ms for w in whole):
                    opts.append((f, ms))
        if not opts:
            return False, [f"no option left for {kind[0]} {kind[1]}"], None
        choices.append((kind, opts))

    choices.sort(key=lambda c: len(c[1]))
    picked = []

    def search(i, taken):
        if i == len(choices):
            return True
        for f, ms in choices[i][1]:
            if not any(clash(m, t) for m in ms for t in taken):
                picked.append((choices[i][0], f))
                if search(i + 1, taken + ms):
                    return True
                picked.pop()
        return False

    ok = search(0, list(whole))
    return ok, ([] if ok else ["no combination without overlaps"]), (picked if ok else None)


def main(argv: list[str] | None = None) -> int:
    """Print the feasibility of each scheduling scenario; exit 1 if a label disagrees."""
    path = (argv or sys.argv[1:])[0]
    disagree = 0
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        e = r["expected"]
        if e.get("tool") != "solve_timetable":
            continue
        ok, why, witness = check(e["constraints"])
        label = e.get("feasible")
        disagree += label is not None and label != ok
        print(f"{r['id']}: feasible={ok} (labelled {label})")
        for w in why:
            print("   ", w)
        if witness:
            print("    witness:", ", ".join(f"{k[0][:18]} {k[1][:3]} {f}" for k, f in witness))
    return 1 if disagree else 0


if __name__ == "__main__":
    sys.exit(main())
