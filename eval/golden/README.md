# Golden dataset

40 reviewed scenarios: 10 in `dev.jsonl` (used for tuning) and 30 in `heldout.jsonl` (final evaluation only; never used to tune prompts or retrieval). `examples.jsonl` shows the format and is **not** part of the dataset.

All expected answers refer to the frozen evaluation snapshot in `eval/snapshot/2026-1/` (2026–2027, semester I). Do not refresh those pages; add new cohort pages there if a scenario needs them.

## Writing held-out scenarios

`heldout-template.jsonl` has one fill-in line per category (it is not part of the dataset). Copy the line for your category into `heldout.jsonl`, replace every `<...>` and `ho-NN`, and run `python -m eval.golden eval/golden/heldout.jsonl`.

- **Target:** 30 scenarios (`ho-01` … `ho-30`): 8 lookup, 6 extraction, 6 switching, 4 alternating weeks / unavailable, 6 missing context / nonexistent / infeasible.
- **Cohorts in the snapshot:** Informatica romana years 1–3 (`I1`–`I3`, groups 211–216, 221–226, 231–236), Informatica engleza year 1 (`IE1`, groups 911–916), Inteligenta Artificiala engleza year 2 (`IA2`, groups 1021–1022).
- Write them without looking at retrieval results, and never change prompts or retrieval settings because of a held-out result.
- Get the exact course names from the snapshot, e.g. `python -m ingest.fetch 2026-2027 1 Informatica romana 2 --json out.json` (live site) or by opening the page in `eval/snapshot/2026-1/`.

## One scenario per line

```json
{
  "id": "dev-01",
  "split": "dev",
  "category": "lookup",
  "author": "andrei",
  "reviewer": "samuel",
  "context": {"academic_year": "2026-2027", "semester": 1, "specialization": "Informatica",
              "teaching_language": "romana", "study_year": 1, "group": "211"},
  "request": "where is my FP seminar on tuesday?",
  "expected": {
    "tool": "search_timetable",
    "activities": [{"course_name": "Fundamentele programarii", "activity_type": "Seminar", "formation": "211"}],
    "feasible": null,
    "constraints": null
  },
  "notes": "free text: why this answer, edge cases"
}
```

| Field | Meaning |
|---|---|
| `category` | `lookup`, `extraction`, `switching`, `alternating_weeks`, `unavailable`, `missing_context`, `nonexistent`, `infeasible` |
| `context` | what the student told us; leave out fields the request does not give (for `missing_context`) |
| `expected.tool` | the tool the agent should call: `search_timetable`, `solve_timetable`, `fetch_timetable`, or `none` (clarify / reject) |
| `expected.activities` | the official activities the answer must be based on. Each entry is a set of field values (any `Activity` field) that must match **exactly one** record in the snapshot. Use `[]` when no activity should be cited. |
| `expected.feasible` | scheduling scenarios: whether a valid schedule exists; otherwise `null` |
| `expected.constraints` | scheduling scenarios: the structured request (Milestone 2, section 2.1); otherwise `null` |

## Rules

- Write requests the way students actually write: Romanian or English, abbreviations, no diacritics, typos.
- Derive expected answers from the snapshot, not from memory. `python -m eval.golden` resolves every `activities` entry against the snapshot and fails if one matches no record or several.
- Every scenario needs a `reviewer` different from its `author` before it counts.
- Scheduling scenarios (`solve_timetable`) need `feasible` set to `true` or `false`, checked with `python -m eval.feasibility`. That checker shares no code with the solver, so the labels do not come from the system under test.
- Put the subgroup in `expected.constraints.context` whenever the student states it ("I'm 1022/2").
- Year 3 is mostly optional courses that overlap each other. A year-3 scheduling request must name the student's electives, and `expected.constraints.excluded_courses` then lists every other course in the year.
- Planned split per category: see Milestone 2, section 4.

## Commands

```bash
python -m eval.golden eval/golden/dev.jsonl        # check scenarios
python -m eval.retrieval eval/golden/dev.jsonl     # Hit@k for TF-IDF, vector, hybrid
python -m eval.feasibility eval/golden/heldout.jsonl  # check feasibility labels (independent of the solver)
python -m eval.scheduling eval/golden/dev.jsonl    # solver + validator on dev scheduling scenarios
```
