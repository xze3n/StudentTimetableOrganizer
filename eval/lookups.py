"""Generate timetable lookup questions from the frozen snapshot (Week 12 RAG experiment).

    python -m eval.lookups --out eval/synthetic/lookups.jsonl

The 5 development lookups are too few to compare basic and corrective RAG, so
we add questions generated from templates. Each positive question targets one
activity of the student's own group, so the expected answer is known. Each
negative question asks about a course of another year, which this timetable
does not have, so the right answer cites nothing.
The questions are written in the cohort's teaching language, with course names
in lower case and without diacritics, sometimes shortened, as students type
them. They come only from the snapshot, never from held-out scenarios, and the
file is generated once with a fixed seed and committed.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from ingest.matching import normalize

from .snapshot import load_context

YEAR, SEM = "2026-2027", 1
COHORTS = [  # the five contexts of the golden set
    ("Informatica", "romana", 1),
    ("Informatica", "romana", 2),
    ("Informatica", "romana", 3),
    ("Informatica", "engleza", 1),
    ("Inteligenta Artificiala", "engleza", 2),
]
TYPE_WORDS = {
    "romana": {"Curs": "cursul", "Seminar": "seminarul", "Laborator": "laboratorul"},
    "engleza": {"Curs": "lecture", "Seminar": "seminar", "Laborator": "lab"},
}
TEMPLATES = {
    "romana": [
        "cand e {type} de {course}?",
        "in ce sala am {type} de {course}?",
        "cine tine {type} de {course}?",
        "{type} de {course} in ce zi e si la ce ora?",
    ],
    "engleza": [
        "when is the {course} {type}?",
        "which room is our {course} {type} in?",
        "who teaches the {course} {type}?",
        "what day and time is the {type} for {course}?",
    ],
}
NEGATIVE = {
    "romana": "la ce ora e {type} de {course}?",
    "engleza": "what time is the {course} {type}?",
}
POSITIVE_PER_COHORT = 4
NEGATIVE_PER_COHORT = 2


STOPWORDS = {"de", "si", "a", "al", "ale", "in", "la", "pe", "cu", "pentru"}


def student_name(course: str, rng: random.Random, others: set[str] = frozenset()) -> str:
    """Lower case, no diacritics, sometimes only the first two words.

    The short form is used only when no other course of the timetable starts
    with it, so the question still names exactly one course.
    """
    words = normalize(course).split()
    if len(words) > 2 and words[1] not in STOPWORDS and rng.random() < 0.5:
        short = " ".join(words[:2])
        if not any(normalize(o).startswith(short) for o in others if o != course):
            return short
    return " ".join(words)


def unique(acts, a) -> bool:
    return sum(1 for b in acts if (b.course_name, b.activity_type, b.formation)
               == (a.course_name, a.activity_type, a.formation)) == 1


def generate(seed: int = 12) -> list[dict]:
    rng = random.Random(seed)
    all_courses = {c: {a.course_name for a in load_context(YEAR, SEM, *c)} for c in COHORTS}
    out = []
    for spec, lang, year in COHORTS:
        acts = load_context(YEAR, SEM, spec, lang, year)
        groups = sorted({a.group for a in acts if a.group})
        group = rng.choice(groups)
        mine = [a for a in acts if (a.group is None or a.group == group) and unique(acts, a)]
        mine.sort(key=lambda a: (a.course_name, a.activity_type, a.formation))
        picks = rng.sample(mine, POSITIVE_PER_COHORT)
        for n, a in enumerate(picks, 1):
            context = {"academic_year": YEAR, "semester": SEM, "specialization": spec,
                       "teaching_language": lang, "study_year": year, "group": group}
            if a.subgroup:
                context["subgroup"] = a.subgroup
            q = rng.choice(TEMPLATES[lang]).format(
                type=TYPE_WORDS[lang][a.activity_type],
                course=student_name(a.course_name, rng, all_courses[(spec, lang, year)]))
            out.append({
                "id": f"syn-{len(out) + 1:02d}", "split": "synthetic", "category": "lookup",
                "author": "generated", "context": context, "request": q,
                "expected": {"tool": "search_timetable", "feasible": None, "constraints": None,
                             "activities": [{"course_name": a.course_name, "activity_type": a.activity_type,
                                             "formation": a.formation}]},
                "notes": f"seed {seed}; answer: {a.day} {a.start_time}-{a.end_time}, {a.room}, {a.teacher}",
            })
        own = [normalize(c) for c in all_courses[(spec, lang, year)]]
        other = sorted(c for c in set().union(*(v for k, v in all_courses.items() if k != (spec, lang, year)))
                       if not any(normalize(c) in o or o in normalize(c) for o in own)
                       and len(normalize(c).split()) <= 4)  # short, clearly different names
        for course in rng.sample(other, NEGATIVE_PER_COHORT):
            q = NEGATIVE[lang].format(type=TYPE_WORDS[lang][rng.choice(["Curs", "Seminar", "Laborator"])],
                                      course=normalize(course))
            out.append({
                "id": f"syn-{len(out) + 1:02d}", "split": "synthetic", "category": "nonexistent",
                "author": "generated",
                "context": {"academic_year": YEAR, "semester": SEM, "specialization": spec,
                            "teaching_language": lang, "study_year": year, "group": group},
                "request": q,
                "expected": {"tool": "search_timetable", "feasible": None, "constraints": None, "activities": []},
                "notes": f"seed {seed}; '{course}' is taught in another year, not in this timetable",
            })
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=12)
    ap.add_argument("--out", default="eval/synthetic/lookups.jsonl")
    args = ap.parse_args(argv)
    rows = generate(args.seed)
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"wrote {len(rows)} questions to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
