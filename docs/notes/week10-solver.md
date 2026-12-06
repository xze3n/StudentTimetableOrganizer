# Week 10: Request schema, solver, validator and MCP tools

## What we built

| Module | Purpose |
|---|---|
| `solver/request.py` | The structured request, the only input the solver accepts (pydantic, unknown fields rejected). It has the context (year, semester, specialization, language, study year, group, optional subgroup), the hard constraints (`unavailable`, `free_day`, `refused_alternative`), the ranked preferences (`not_before`, `not_after`, `free_day`, `fewer_days`, `shorter_gaps`, priority 1 = most important) and `excluded_courses`. Times are whole hours (`HH:00`). |
| `solver/model.py` | OR-Tools CP-SAT model. Activities are grouped into *bundles*: all meetings of one course, type and formation. Lectures and other whole-year activities are fixed. For each seminar/lab the student picks exactly one bundle among the year's groups, which keeps the alternatives within the same specialization, language and year. Hard constraints remove options, and overlapping bundles exclude each other, taking odd/even weeks into account. Preferences are weighted by priority (each level outweighs all lower ones), and a small cost for every group change keeps the student's own group when nothing else matters. |
| `solver/model.py` (`explain_infeasible`) | When nothing fits, it reports why: fixed lectures that clash (most likely optional courses, so the assistant asks which ones the student takes), seminars/labs with no option left and the constraint that removed them, and any single hard constraint whose removal makes the request feasible. |
| `validator/check.py` | Independent check that shares no code with the solver. Every ID must exist in the snapshot and belong to the same cohort. Every whole-year activity must be present. Each of the group's seminars/labs must be covered by exactly one complete formation. Refused alternatives, unavailable periods and free days must be respected, and there must be no overlaps (week-aware). Preferences do not affect validity. |
| `mcp_server/tools.py` | The four tools as plain functions over the SQLite cache: `fetch_timetable`, `search_timetable`, `solve_timetable`, `validate_timetable`. Every answer cites the snapshot ID, source URL and fetch time. `solve_timetable` runs the validator before returning and marks an unverified result as `unverified`. Malformed requests and groups that do not exist in the timetable come back as `invalid_request` with the fields to fix. |
| `mcp_server/server.py` | Local MCP server over stdio (`python -m mcp_server.server`). |
| `mcp_server/chat.py` | Command-line chat loop that starts the server and talks to it over MCP (`python -m mcp_server.chat`). |
| `eval/scheduling.py` | Runs the solver and validator on the golden scheduling scenarios, using their expected structured requests. |

### Optional courses

The official tabular pages do not mark which courses are optional, so several lectures in the same year overlap (Week 8 found 302 overlaps). Students say which courses they do not take in `excluded_courses`. When lectures still clash, the solver does not guess. It reports the clash and the assistant asks the student which of the courses they actually take.

### Search behaviour

Exact filters (group, course, type, day, teacher) are applied first. With only filters, or with three matches or fewer, every match is returned. With a question, the top 3 come from the hybrid retriever when LM Studio serves the Nomic model, and otherwise from TF-IDF (`STO_RETRIEVER` forces a variant). The top-3 limit applies only to answering questions, never to solving or validating.

## Checks

`python -m pytest`: 125 tests pass (30 new this week).

| What | Test |
|---|---|
| Conflict handling | Overlapping lectures make the request infeasible, and the explanation asks about optional courses. An excluded course is dropped. |
| Fixed lectures | A free day that contains a lecture is infeasible, and the explanation names the lecture and the constraint. |
| Seminar/lab alternatives | An unavailable period moves the seminar to another group of the same year. A `not_before` preference moves a lab to the other subgroup. With no request, the student's own group is kept. |
| Refusals | A refused alternative is never chosen. If it was the only option left, the request is infeasible. |
| Odd/even weeks | Odd and even meetings in the same slot do not clash, but a weekly and an odd-week meeting do. |
| Validation | The validator accepts solver output on the official snapshot. It reports unknown IDs, missing lectures, missing or doubled seminars/labs, unavailable periods, refused groups, duplicates and overlaps. |
| MCP tools | Fetching caches and cites the source, and errors are reported, not raised. Search returns the top 3 with citations, or every exact match. Solve returns a validated schedule, rejects malformed requests and groups from another year, and explains infeasible requests. Validate works against a given snapshot. All four tools are listed and callable through an MCP client. |

### Development scenarios

`python -m eval.scheduling eval/golden/dev.jsonl` (full output in `docs/results/scheduling-dev.json`):

| Scenario | Result |
|---|---|
| dev-04 (211, Monday evening unavailable, not before 10) | Valid. Three seminars/labs moved to other groups. |
| dev-05 (222, fewer days, free Friday) | Valid. Three seminars/labs moved. |
| dev-06 (222, Monday evening unavailable) | Valid. Own group kept, nothing on Monday evening. |
| dev-07 (911, refused lab 911/2, Tuesday 10–12 unavailable) | Valid. The lab moved to 914/2. |

Each of these schedules passed the validator, which proves the four requests are feasible, so `expected.feasible` is now `true` for dev-04 to dev-07. The golden checker now requires `feasible` to be `true` or `false` for every `solve_timetable` scenario. It flags 14 held-out scenarios (ho-04 to ho-08, ho-14 to ho-17, ho-23 to ho-26, ho-28), which their authors label by hand from the snapshot pages. We did not run the held-out scenarios: they are run once, on the frozen system, in Week 13.

### Manual run over stdio

The chat loop connected to the server and answered a lookup with citations ("cand e laboratorul de baze de date?" for group 221). It built a validated schedule for 221/2 with Monday evening unavailable and confirmed it with `/validate`.

## Fixes along the way

- The SQLite connection is now shared across threads (`check_same_thread=False`), and tool calls are serialized with a lock. The MCP server runs tools on worker threads.
- The LM Studio availability probe no longer retries (2 s timeout). The chat client forwards `STO_*` settings to the server process.

## Next (Week 11)

Connect Qwen to the chat loop: messages become structured requests and tool calls, with clarifying questions when the context or a constraint is unclear. Compare the three candidate models on the development set.
