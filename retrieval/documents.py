"""Searchable text for timetable activity records.

The retrieval unit is one complete activity (see Milestone 2, section 5.1).
Its text repeats the important fields in Romanian and English, because
students ask in both ("laboratorul de baze de date", "the databases lab").
"""

from __future__ import annotations

from ingest.schema import DAYS, Activity

DAYS_RO = {en: ro for ro, en in DAYS.items()}

TYPE_WORDS = {
    "Curs": "Curs (lecture, course)",
    "Seminar": "Seminar (seminar)",
    "Laborator": "Laborator (lab, laboratory)",
}

WEEK_WORDS = {
    "all": "every week (saptamanal)",
    "odd": "odd weeks only (sapt. 1, saptamani impare)",
    "even": "even weeks only (sapt. 2, saptamani pare)",
}


def audience_text(a: Activity) -> str:
    if a.group is None:
        return f"whole year {a.formation} (all groups, toate grupele)"
    if a.subgroup:
        return f"group {a.group}, subgroup {a.subgroup} ({a.formation}, grupa {a.group}, semigrupa {a.subgroup})"
    return f"group {a.group} (grupa {a.group})"


def activity_text(a: Activity) -> str:
    """One self-contained description of an activity (about 60-80 tokens)."""
    return (
        f"{a.course_name}. {TYPE_WORDS.get(a.activity_type, a.activity_type)} "
        f"for {audience_text(a)}. "
        f"{a.day} ({DAYS_RO.get(a.day, a.day)}) {a.start_time}-{a.end_time}, {WEEK_WORDS[a.week_pattern]}. "
        f"Room (sala) {a.room}. Teacher (cadru didactic): {a.teacher}. "
        f"{a.specialization}, {a.teaching_language}, year {a.study_year}, "
        f"{a.academic_year} semester {a.semester}."
    )


def activity_metadata(a: Activity) -> dict:
    """Flat metadata for vector-store filters and citations (no None values)."""
    return {
        "activity_id": a.activity_id,
        "academic_year": a.academic_year,
        "semester": a.semester,
        "cohort_code": a.cohort_code,
        "group": a.group or "",
        "subgroup": a.subgroup or "",
        "source_url": a.source_url,
    }
