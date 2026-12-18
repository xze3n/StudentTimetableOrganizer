"""Plain-text formatting of tool results for the chat."""

from __future__ import annotations

import json

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def activity_line(a: dict) -> str:
    weeks = "" if a["week_pattern"] == "all" else f", {a['week_pattern']} weeks"
    return (f"{a['day']} {a['start_time']}-{a['end_time']}{weeks}: {a['course_name']} "
            f"({a['activity_type']}, {a['formation']}), room {a['room']}, {a['teacher']}")


def source_line(r: dict) -> str:
    return f"{r['source_url']} (snapshot {r['snapshot_id']}, fetched {r['fetched_at']})"


def format_search(r: dict) -> str:
    if r.get("status") != "ok":
        return r.get("message") or json.dumps(r.get("errors", r), ensure_ascii=False)
    if not r["results"]:
        return "I found nothing matching that in the official timetable."
    return "\n".join([activity_line(a) for a in r["results"]] + ["Source: " + source_line(r)])


def format_validation(r: dict) -> str:
    if r.get("status") != "ok":
        return json.dumps(r, indent=2, ensure_ascii=False)
    if r["valid"]:
        return f"Valid against snapshot {r['snapshot_id']}."
    return "Not valid:\n" + "\n".join(f"- {v}" for v in r["violations"])


def format_solve(r: dict) -> str:
    status = r.get("status")
    if status == "infeasible":
        return ("No timetable satisfies all your hard constraints:\n"
                + "\n".join(f"- {c}" for c in r["conflicts"])
                + "\nWhat could you change?")
    if status == "unverified":
        return ("I built a schedule but could not verify it against the official timetable, so I am not showing it:\n"
                + format_validation(r["validation"]))
    if status == "invalid_request":
        return "I could not use that request: " + "; ".join(e["message"] for e in r["errors"])
    if status != "ok":
        return r.get("message") or json.dumps(r, indent=2, ensure_ascii=False)
    acts = sorted(r["activities"], key=lambda a: (DAY_ORDER.index(a["day"]), a["start_time"]))
    lines = [activity_line(a) for a in acts]
    if r["changes"]:
        lines.append("")
        lines.append("Changes from your own group's timetable:")
        lines += [f"- {ch['from']} -> {ch['to']}" for ch in r["changes"]]
        lines.append("These are timetable alternatives from the official records, not approvals: "
                     "ask the teachers before joining another group.")
    for p in r["preferences"]:
        pref = {k: v for k, v in p["preference"].items() if v is not None}
        n = p["violations"]
        lines.append(f"Preference {pref}: {'kept' if n == 0 else f'missed {n} time(s)'}")
    lines.append(f"Validated against snapshot {r['snapshot_id']} ({r['source_url']}).")
    return "\n".join(lines)
