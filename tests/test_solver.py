"""Tests for the request schema, the CP-SAT solver and the independent validator."""

import pytest
from pydantic import ValidationError

from eval.golden import load
from eval.snapshot import load_context
from ingest.schema import Activity
from solver.model import overlaps, solve
from solver.request import TimetableRequest
from validator.check import validate

CTX = {
    "academic_year": "2026-2027", "semester": 1, "specialization": "Informatica",
    "teaching_language": "romana", "study_year": 2, "group": "221",
}
LABELS = {"all": "", "odd": "sapt. 1", "even": "sapt. 2"}


def act(course, kind, formation, day, start, end, weeks="all"):
    group, _, sub = formation.partition("/")
    whole = not group.isdigit()
    return Activity(
        academic_year="2026-2027", semester=1, cohort_code="I2", specialization="Informatica",
        teaching_language="romana", study_year=2, course_name=course, activity_type=kind,
        formation=formation, group=None if whole else group, subgroup=sub or None, day=day,
        start_time=start, end_time=end, room="R1", teacher="T", frequency_label=LABELS[weeks],
        week_pattern=weeks, source_url="https://www.cs.ubbcluj.ro/files/orar/2026-1/tabelar/I2.html",
    )


def request(**kw) -> TimetableRequest:
    ctx = {**CTX, **kw.pop("context", {})}
    return TimetableRequest.model_validate({"context": ctx, **kw})


def chosen(result) -> set[tuple[str, str, str]]:
    return {(a.course_name, a.activity_type, a.formation) for a in result.activities}


# A small cohort: two groups, one lecture, a seminar per group, labs per subgroup.
SMALL = [
    act("Baze de date", "Curs", "I2", "Monday", "08:00", "10:00"),
    act("Baze de date", "Seminar", "221", "Monday", "10:00", "12:00"),
    act("Baze de date", "Seminar", "222", "Tuesday", "10:00", "12:00"),
    act("Baze de date", "Laborator", "221/1", "Wednesday", "08:00", "10:00"),
    act("Baze de date", "Laborator", "221/2", "Wednesday", "10:00", "12:00"),
    act("Baze de date", "Laborator", "222/1", "Thursday", "08:00", "10:00"),
]


# --- request schema ---------------------------------------------------------------


def test_dev_scenario_constraints_validate_against_the_schema():
    # Development scenarios only: the held-out answers stay untouched until Week 13.
    requests = [s.expected["constraints"] for s in load("eval/golden/dev.jsonl") if s.expected.get("constraints")]
    assert requests
    for r in requests:
        TimetableRequest.model_validate(r)


@pytest.mark.parametrize("bad", [
    {"hard_constraints": [{"type": "unavailable", "day": "Monday", "from": "18:00", "to": "16:00"}]},
    {"hard_constraints": [{"type": "unavailable", "day": "Monday", "from": "8:30", "to": "10:00"}]},
    {"hard_constraints": [{"type": "free_day", "day": "Sunday"}]},
    {"hard_constraints": [{"type": "teleport"}]},
    {"preferences": [{"type": "not_before", "time": "10:00", "priority": 9}]},
    {"context": {"group": "21"}},
    {"timetable": []},  # the model must not hand us a timetable
])
def test_schema_rejects_invalid_requests(bad):
    with pytest.raises(ValidationError):
        request(**bad)


# --- solver -----------------------------------------------------------------------


def test_keeps_own_group_when_nothing_is_asked():
    r = solve(SMALL, request(context={"subgroup": "2"}))
    assert r.status == "ok" and r.changes == []
    assert chosen(r) == {
        ("Baze de date", "Curs", "I2"), ("Baze de date", "Seminar", "221"), ("Baze de date", "Laborator", "221/2"),
    }


def test_moves_seminar_to_an_alternative_group_for_a_hard_constraint():
    r = solve(SMALL, request(hard_constraints=[{"type": "unavailable", "day": "Monday", "from": "10:00", "to": "12:00"}]))
    assert r.status == "ok"
    assert ("Baze de date", "Seminar", "222") in chosen(r)
    assert len(r.changes) == 1


def test_lectures_stay_fixed_and_block_explains_why():
    r = solve(SMALL, request(hard_constraints=[{"type": "free_day", "day": "Monday"}]))
    assert r.status == "infeasible"
    assert any("Curs" in c and "free Monday" in c for c in r.conflicts)


def test_refused_alternative_is_never_chosen():
    hard = [
        {"type": "unavailable", "day": "Monday", "from": "10:00", "to": "12:00"},
        {"type": "refused_alternative", "course": "Baze de date", "activity_type": "Seminar", "group": "222"},
    ]
    r = solve(SMALL, request(hard_constraints=hard))
    assert r.status == "infeasible"
    assert any("Seminar" in c for c in r.conflicts)


def test_preference_moves_lab_but_hard_constraints_win():
    pref = [{"type": "not_before", "time": "10:00"}]
    r = solve(SMALL, request(context={"subgroup": "1"}, preferences=pref))
    assert ("Baze de date", "Laborator", "221/2") in chosen(r)  # 10:00 instead of 08:00
    assert r.preference_report[0]["violations"] == 1  # the lecture at 08:00 cannot move


def test_odd_and_even_weeks_do_not_clash():
    acts = [
        act("A", "Curs", "I2", "Monday", "08:00", "10:00", "odd"),
        act("B", "Curs", "I2", "Monday", "08:00", "10:00", "even"),
    ]
    assert not overlaps(*acts)
    assert solve(acts, request()).status == "ok"


def test_weekly_and_odd_week_clash():
    acts = [
        act("A", "Curs", "I2", "Monday", "08:00", "10:00"),
        act("B", "Curs", "I2", "Monday", "09:00", "11:00", "odd"),
    ]
    r = solve(acts, request())
    assert r.status == "infeasible"
    assert any("optional" in c for c in r.conflicts)  # overlapping lectures: ask about optional courses


def test_excluded_course_is_dropped():
    acts = [
        act("A", "Curs", "I2", "Monday", "08:00", "10:00"),
        act("Optional", "Curs", "I2", "Monday", "08:00", "10:00"),
    ]
    r = solve(acts, request(excluded_courses=["optional"]))
    assert r.status == "ok" and chosen(r) == {("A", "Curs", "I2")}


def test_conflict_explanation_names_the_constraint_to_drop():
    hard = [
        {"type": "unavailable", "day": "Monday", "from": "10:00", "to": "12:00"},
        {"type": "unavailable", "day": "Tuesday", "from": "08:00", "to": "20:00"},
    ]
    r = solve(SMALL, request(hard_constraints=hard))
    assert r.status == "infeasible"
    assert any("No possible Seminar" in c for c in r.conflicts)


# --- validator ----------------------------------------------------------------------


def test_validator_accepts_solver_output_on_the_official_snapshot():
    official = list(load_context("2026-2027", 1, "Informatica", "romana", 2))
    req = request(
        context={"subgroup": "2"},
        hard_constraints=[{"type": "unavailable", "day": "Monday", "from": "18:00", "to": "24:00"}],
        preferences=[{"type": "not_before", "time": "10:00"}, {"type": "fewer_days", "priority": 2}],
        excluded_courses=["Teoria si metodologia instruirii. Teoria si metodologia evaluarii"],
    )
    r = solve(official, req)
    assert r.status == "ok"
    result = validate([a.activity_id for a in r.activities], official, req, "snap")
    assert result.valid, result.violations
    assert result.snapshot_id == "snap"


def test_validator_reports_each_kind_of_violation():
    req = request(
        context={"subgroup": "2"},
        hard_constraints=[
            {"type": "unavailable", "day": "Wednesday", "from": "08:00", "to": "10:00"},
            {"type": "refused_alternative", "course": "Baze de date", "activity_type": "Seminar", "group": "222"},
        ],
    )
    ids = {(a.activity_type, a.formation): a.activity_id for a in SMALL}
    cases = {
        "not in the official": [ids["Curs", "I2"], ids["Seminar", "221"], ids["Laborator", "221/2"], "deadbeef"],
        "Missing whole-year": [ids["Seminar", "221"], ids["Laborator", "221/2"]],
        "No Seminar": [ids["Curs", "I2"], ids["Laborator", "221/2"]],
        "several groups": [ids["Curs", "I2"], ids["Seminar", "221"], ids["Laborator", "221/2"], ids["Laborator", "222/1"]],
        "unavailable period": [ids["Curs", "I2"], ids["Seminar", "221"], ids["Laborator", "221/1"]],
        "refused": [ids["Curs", "I2"], ids["Seminar", "222"], ids["Laborator", "221/2"]],
        "more than once": [ids["Curs", "I2"], ids["Curs", "I2"], ids["Seminar", "221"], ids["Laborator", "221/2"]],
    }
    for expected, proposal in cases.items():
        result = validate(proposal, SMALL, req)
        assert not result.valid
        assert any(expected in v for v in result.violations), (expected, result.violations)


def test_validator_detects_overlaps_but_not_across_odd_and_even_weeks():
    acts = [
        act("A", "Curs", "I2", "Monday", "08:00", "10:00", "odd"),
        act("B", "Curs", "I2", "Monday", "08:00", "10:00", "even"),
        act("C", "Curs", "I2", "Monday", "09:00", "11:00"),
    ]
    ok = validate([a.activity_id for a in acts[:2]], acts[:2], request())
    assert ok.valid
    bad = validate([a.activity_id for a in acts], acts, request())
    assert sum("overlaps" in v for v in bad.violations) == 2
