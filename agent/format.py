"""Plain-text formatting of tool results for the chat."""

from __future__ import annotations

import json

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


DAY_RO = {"Monday": "luni", "Tuesday": "marti", "Wednesday": "miercuri", "Thursday": "joi",
          "Friday": "vineri", "Saturday": "sambata"}


def activity_line(a: dict, romanian_day: bool = False) -> str:
    """One record as text; ``romanian_day`` adds the Romanian day name for the answer step."""
    weeks = "" if a["week_pattern"] == "all" else f", {a['week_pattern']} weeks"
    day = f"{a['day']} ({DAY_RO[a['day']]})" if romanian_day and a["day"] in DAY_RO else a["day"]
    return (f"{day} {a['start_time']}-{a['end_time']}{weeks}: {a['course_name']} "
            f"({a['activity_type']}, {a['formation']}), room {a['room']}, {a['teacher']}")


WEEKS_RO = {"odd": "săptămâni impare (sapt. 1)", "even": "săptămâni pare (sapt. 2)"}
DAY_RO_TITLE = {"Monday": "Luni", "Tuesday": "Marți", "Wednesday": "Miercuri", "Thursday": "Joi",
                "Friday": "Vineri", "Saturday": "Sâmbătă"}


def answer_line(a: dict, lang: str = "en") -> str:
    """One cited record, shown to the student in their language."""
    if lang != "ro":
        return activity_line(a)
    weeks = "" if a["week_pattern"] == "all" else f", {WEEKS_RO.get(a['week_pattern'], a['week_pattern'])}"
    return (f"{DAY_RO_TITLE.get(a['day'], a['day'])} {a['start_time']}-{a['end_time']}{weeks}: {a['course_name']} "
            f"({a['activity_type']}, {a['formation']}), sala {a['room']}, {a['teacher']}")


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
