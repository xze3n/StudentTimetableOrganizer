# Golden dataset

40 reviewed scenarios: 10 in `dev.jsonl` (used for tuning) and 30 in `heldout.jsonl` (final evaluation only; never used to tune prompts or retrieval). `examples.jsonl` shows the format and is **not** part of the dataset.

All expected answers refer to the frozen evaluation snapshot in `eval/snapshot/2026-1/` (2026–2027, semester I). Do not refresh those pages; add new cohort pages there if a scenario needs them.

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
- Planned split per category: see Milestone 2, section 4.

## Commands

```bash
python -m eval.golden eval/golden/dev.jsonl        # check scenarios
python -m eval.retrieval eval/golden/dev.jsonl     # Hit@k for TF-IDF, vector, hybrid
```
