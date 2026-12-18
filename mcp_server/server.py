"""Local MCP server for the Student Timetable Organizer (stdio transport).

    python -m mcp_server.server

Environment: ``STO_DB`` (SQLite path, default data/timetable.sqlite) and
``STO_RETRIEVER`` (auto | tfidf | vector | hybrid).
"""

from __future__ import annotations

import threading
from typing import Any

from mcp.server.mcpserver import MCPServer

from .tools import Toolbox

mcp = MCPServer(
    "student-timetable",
    instructions=(
        "Tools over the official UBB Computer Science timetable. Use search_timetable for questions, "
        "solve_timetable for building a schedule (it already validates the result), validate_timetable "
        "to check a proposed schedule, and fetch_timetable to load or refresh a semester."
    ),
)
_toolbox: Toolbox | None = None
_toolbox_lock = threading.Lock()


def toolbox() -> Toolbox:
    global _toolbox
    with _toolbox_lock:
        if _toolbox is None:
            _toolbox = Toolbox()
        return _toolbox


@mcp.tool()
def fetch_timetable(
    academic_year: str, semester: int, specialization: str, teaching_language: str,
    study_year: int, refresh: bool = False,
) -> dict[str, Any]:
    """Load the official timetable of one specialization, language and study year (all groups).

    academic_year like "2026-2027"; semester 1 or 2. Uses the local cache unless refresh is true.
    Returns the snapshot ID, source URL, fetch time, record count, cache status, groups and course names.
    """
    return toolbox().fetch_timetable(academic_year, semester, specialization, teaching_language, study_year, refresh)


@mcp.tool()
def search_timetable(
    question: str, academic_year: str, semester: int, specialization: str, teaching_language: str,
    study_year: int, group: str | None = None, subgroup: str | None = None, course: str | None = None,
    activity_type: str | None = None, day: str | None = None, teacher: str | None = None,
) -> dict[str, Any]:
    """Answer a timetable question with cited official records.

    Optional exact filters: group (e.g. "211"), subgroup ("1"/"2", hides the other half-group's labs), course, activity_type (Curs/Seminar/Laborator),
    day (English name) and teacher. With a question, returns the top 3 matching records;
    with filters only, returns every match.
    """
    return toolbox().search_timetable(
        question, academic_year, semester, specialization, teaching_language, study_year, group, subgroup,
        course=course, activity_type=activity_type, day=day, teacher=teacher,
    )


@mcp.tool()
def solve_timetable(request: dict[str, Any]) -> dict[str, Any]:
    """Build the best timetable for a structured request and validate it.

    request = {"context": {academic_year, semester, specialization, teaching_language, study_year,
    group, subgroup?}, "hard_constraints": [...], "preferences": [...], "excluded_courses": [...]}.
    Returns the chosen activities, the group changes, the preference report, the snapshot ID and
    the validation result, or the reasons the request cannot be satisfied.
    """
    return toolbox().solve_timetable(request)


@mcp.tool()
def validate_timetable(
    activity_ids: list[str], request: dict[str, Any], snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Check a proposed schedule (activity IDs) against the official snapshot and the request."""
    return toolbox().validate_timetable(activity_ids, request, snapshot_id)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
