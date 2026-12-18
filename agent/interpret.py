"""Turn a student's message into a structured interpretation (Milestone 2, section 2.1).

The model fills a small, flat JSON object; Python then validates it and builds
the ``TimetableRequest``. The model never produces a timetable.
"""

from __future__ import annotations

from pydantic import ValidationError

from solver.request import TimetableRequest

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
TYPES = ["Curs", "Seminar", "Laborator"]
ACTIONS = ["search", "solve", "refresh", "clarify", "reject"]
TOOL_FOR_ACTION = {"search": "search_timetable", "solve": "solve_timetable", "refresh": "fetch_timetable"}


def _null(t, **kw):
    return {"type": [t, "null"], **kw}


_HARD = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["unavailable", "free_day", "refused_alternative"]},
        "day": _null("string", enum=DAYS + [None]),
        "from": _null("string"),
        "to": _null("string"),
        "course": _null("string"),
        "activity_type": _null("string", enum=TYPES + [None]),
        "group": _null("string"),
        "subgroup": _null("string", enum=["1", "2", None]),
    },
    "required": ["type", "day", "from", "to", "course", "activity_type", "group", "subgroup"],
    "additionalProperties": False,
}
_PREF = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["not_before", "not_after", "free_day", "fewer_days", "shorter_gaps"]},
        "day": _null("string", enum=DAYS + [None]),
        "time": _null("string"),
        "priority": {"type": "integer"},
    },
    "required": ["type", "day", "time", "priority"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ACTIONS},
        "context": {
            "type": "object",
            "properties": {
                "specialization": _null("string"),
                "teaching_language": _null("string"),
                "study_year": _null("integer"),
                "group": _null("string"),
                "subgroup": _null("string", enum=["1", "2", None]),
            },
            "required": ["specialization", "teaching_language", "study_year", "group", "subgroup"],
            "additionalProperties": False,
        },
        "question": {"type": "string"},
        "course": _null("string"),
        "activity_type": _null("string", enum=TYPES + [None]),
        "day": _null("string", enum=DAYS + [None]),
        "hard_constraints": {"type": "array", "items": _HARD},
        "preferences": {"type": "array", "items": _PREF},
        "excluded_courses": {"type": "array", "items": {"type": "string"}},
        "message": _null("string"),
    },
    "required": [
        "action", "context", "question", "course", "activity_type", "day",
        "hard_constraints", "preferences", "excluded_courses", "message",
    ],
    "additionalProperties": False,
}

SYSTEM = """You help students of the Faculty of Mathematics and Computer Science (UBB Cluj) with their official timetable.
Read the student's latest message and fill the JSON object. You never write a timetable yourself.

action:
- "search": a question about the timetable (when, where, who teaches, which week).
- "solve": the student wants a timetable built or changed (constraints, preferences, switching a seminar/lab, a refused group).
- "refresh": the student asks to reload or update the official timetable.
- "clarify": you cannot tell what they want, or whether something is a requirement or a wish; put the question in "message".
- "reject": the request is not about the timetable; explain briefly in "message".

context: only what the student states in this message (e.g. "I'm in 222/2" gives group "222", subgroup "2"). Otherwise null. Never guess.

search: "question" is the question rewritten as a short search query that uses the official course name. "course" is the official course name from the list below when the question is about one course, else null; never put a course that is not in the list. "activity_type": Curs (lecture/course), Seminar, Laborator (lab). "day" only if the student names a day.

solve:
- hard_constraints are things the student cannot do ("can't", "nu pot", "at all", a job, a fixed training, a teacher said no).
  - "can't after 18 on Monday" -> {"type": "unavailable", "day": "Monday", "from": "18:00", "to": "24:00"}
  - "can't before 12 on Wednesday" -> unavailable Wednesday 00:00-12:00
  - "can't come on Friday at all" -> {"type": "free_day", "day": "Friday"}
  - "the teacher of 214's lab said I can't join" -> {"type": "refused_alternative", "course": <official name>, "activity_type": "Laborator", "group": "214", "subgroup": null or "1"/"2" if named}
- preferences are wishes ("I'd rather", "would be nice", "as vrea", "daca se poate", "ideal"), with priority 1 for the most important, 2 for the next, in the order the student ranks them (default: the order mentioned).
  - "not before 10" -> {"type": "not_before", "time": "10:00", "day": null}; "finish by 4pm" -> {"type": "not_after", "time": "16:00"}
  - "Friday free if possible" -> {"type": "free_day", "day": "Friday"}; "as few days as possible" -> {"type": "fewer_days"}; "few gaps" -> {"type": "shorter_gaps"}
- Each statement is either a hard constraint or a preference, never both. A wish ("I'd rather not start before 10") is only a preference.
- When a student asks to move one class because of its time, express the reason as a constraint on that time (e.g. "the lab at 8 on Monday is too early" -> not_before 10:00 on Monday), not as a choice of group.
- excluded_courses: official names of courses the student says they do not take (e.g. optional courses they did not choose).
- Times are whole hours "HH:00". Unused fields are null. Use [] when there is nothing.
- Course names in the answer must come from the official list below. The examples that follow use made-up courses.
"""

EXAMPLES = [
    (
        "I'm in 913/1. I have football practice on Wednesdays after 16 so I really can't be there. "
        "Also I'd love to have shorter breaks between classes.",
        {"action": "solve", "context": {"specialization": None, "teaching_language": None, "study_year": None, "group": "913", "subgroup": "1"},
         "question": "", "course": None, "activity_type": None, "day": None,
         "hard_constraints": [{"type": "unavailable", "day": "Wednesday", "from": "16:00", "to": "24:00", "course": None, "activity_type": None, "group": None, "subgroup": None}],
         "preferences": [{"type": "shorter_gaps", "day": None, "time": None, "priority": 1}],
         "excluded_courses": [], "message": None},
    ),
    (
        "I'm in 914/2. The OOP seminar on Thursday ends at 20:00, too late for my last train. "
        "The 913 seminar teacher already said no. Any other group so I'm not there Thursday 18-20?",
        {"action": "solve", "context": {"specialization": None, "teaching_language": None, "study_year": None, "group": "914", "subgroup": "2"},
         "question": "", "course": None, "activity_type": None, "day": None,
         "hard_constraints": [
             {"type": "unavailable", "day": "Thursday", "from": "18:00", "to": "24:00", "course": None, "activity_type": None, "group": None, "subgroup": None},
             {"type": "refused_alternative", "day": None, "from": None, "to": None, "course": "Programare orientata obiect", "activity_type": "Seminar", "group": "913", "subgroup": None}],
         "preferences": [], "excluded_courses": [], "message": None},
    ),
    (
        "cine tine laboratorul de algoritmi si in ce sala?",
        {"action": "search", "context": {"specialization": None, "teaching_language": None, "study_year": None, "group": None, "subgroup": None},
         "question": "Algoritmi Laborator profesor sala", "course": "Algoritmi", "activity_type": "Laborator", "day": None,
         "hard_constraints": [], "preferences": [], "excluded_courses": [], "message": None},
    ),
]


def build_messages(message: str, known: dict, courses: list[str] | None, groups: list[str] | None, history: list[dict]) -> list[dict]:
    import json

    facts = [f"Known student context: {json.dumps({k: v for k, v in known.items() if v is not None})}"]
    if courses:
        facts.append("Official course names in this timetable: " + "; ".join(courses))
    if groups:
        facts.append("Groups in this timetable: " + ", ".join(groups))
    msgs = [{"role": "system", "content": SYSTEM + "\n" + "\n".join(facts)}]
    for user, reply in EXAMPLES:
        msgs += [{"role": "user", "content": user}, {"role": "assistant", "content": json.dumps(reply)}]
    msgs += history[-4:]
    msgs.append({"role": "user", "content": message})
    return msgs


def _clean_hard(c: dict) -> dict:
    t = c["type"]
    if t == "unavailable":
        return {"type": t, "day": c["day"], "from": c["from"], "to": c["to"]}
    if t == "free_day":
        return {"type": t, "day": c["day"]}
    out = {"type": t, "course": c["course"], "activity_type": c["activity_type"], "group": c["group"]}
    if c.get("subgroup"):
        out["subgroup"] = c["subgroup"]
    return out


def _clean_pref(p: dict) -> dict:
    t = p["type"]
    out = {"type": t, "priority": min(max(int(p.get("priority") or 1), 1), 5)}
    if t in ("not_before", "not_after"):
        out["time"] = p["time"]
        if p.get("day"):
            out["day"] = p["day"]
    elif t == "free_day":
        out["day"] = p["day"]
    return out


def to_request(interp: dict, context: dict, session_hard: list[dict], session_excluded: list[str]) -> TimetableRequest:
    """Build and validate the solver input. Raises ValidationError with the fields to fix."""
    hard = [_clean_hard(c) for c in interp["hard_constraints"]]
    for c in session_hard:  # refusals reported earlier in the conversation still apply
        if c not in hard:
            hard.append(c)
    excluded = list(dict.fromkeys(list(session_excluded) + list(interp["excluded_courses"])))
    return TimetableRequest.model_validate({
        "context": context,
        "hard_constraints": hard,
        "preferences": [_clean_pref(p) for p in interp["preferences"]],
        "excluded_courses": excluded,
    })


def describe_errors(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())


class UnknownCourse(ValueError):
    """A course name in the request that is not in the student's timetable."""


def official_course_names(request: TimetableRequest, courses: list[str] | None) -> TimetableRequest:
    """Replace course names by their official spelling; unknown names raise UnknownCourse."""
    if not courses:
        return request
    from ingest.matching import normalize

    by_key = {normalize(c): c for c in courses}
    unknown = []

    def official(name: str) -> str:
        if normalize(name) not in by_key:
            unknown.append(name)
            return name
        return by_key[normalize(name)]

    for c in request.hard_constraints:
        if c.type == "refused_alternative":
            c.course = official(c.course)
    request.excluded_courses = [official(c) for c in request.excluded_courses]
    if unknown:
        raise UnknownCourse(
            "these courses are not in the student's timetable: " + ", ".join(repr(u) for u in unknown)
            + "; use only official course names from the list"
        )
    return request
