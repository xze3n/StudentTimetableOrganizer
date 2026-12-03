"""Load the frozen evaluation snapshot from saved official pages (no network)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ingest.fetch import find_cohort
from ingest.parser import parse_cohort_page, parse_index
from ingest.schema import Activity
from ingest.urls import cohort_url

SNAPSHOT_DIR = Path(__file__).parent / "snapshot"


def _read(path: Path) -> str:
    return path.read_bytes().decode("iso-8859-2")


@lru_cache(maxsize=None)
def load_context(
    academic_year: str, semester: int, specialization: str, teaching_language: str, study_year: int
) -> tuple[Activity, ...]:
    """All activities of one student context, from the saved pages."""
    folder = SNAPSHOT_DIR / f"{academic_year[:4]}-{semester}"
    links = parse_index(_read(folder / "index.html"))
    cohort = find_cohort(links, specialization, teaching_language, study_year)
    page = folder / f"{cohort.cohort_code}.html"
    if not page.exists():
        raise FileNotFoundError(
            f"{page} is not in the frozen snapshot; save the official page there to use this context"
        )
    return tuple(
        parse_cohort_page(
            _read(page), academic_year=academic_year, semester=semester, cohort=cohort,
            source_url=cohort_url(academic_year, semester, cohort.cohort_code),
        )
    )
