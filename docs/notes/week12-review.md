# Week 12: progress review, RAG experiment and freeze

## Where we are against the plan

Everything listed for Week 12 in Milestone 2 (section 9, "What the repository will contain by Week 12") is in the repository:

| Planned by Week 12 | Status |
|---|---|
| `ingest/`: URL builder, parser, SQLite cache, refresh with snapshot diff, parser tests | Done (Weeks 7–8) |
| `retrieval/`: TF-IDF, Chroma and hybrid retrievers, evaluation and dev results | Done (Week 9; re-run on the final dev set in Week 11) |
| `solver/`, `validator/`: CP-SAT model and independent validator with tests | Done (Week 10) |
| `mcp_server/`: four tools over stdio, plus the command-line chat agent | Done (Weeks 10–11) |
| `eval/golden/`: 40 reviewed scenarios, 10 dev / 30 held-out | Done (Weeks 9–10) |
| `docs/results/`: model, retrieval and RAG tables on the development set | Done (Weeks 11–12) |
| Basic RAG and the corrective RAG experiment | Done (this week) |
| Freeze the app path and the experiment settings | Done (this week, `eval/frozen.json`) |

Left for Weeks 13–14: the single held-out run and its error analysis, the optional calendar export, and the presentation. Week 11 was finished five days after its Sunday deadline. Week 12 is on time.

## The frozen system on the development set

`python -m eval.agent eval/golden/dev.jsonl --rag basic` (`docs/results/rag-dev-basic.json`), Qwen 3.5 4B, hybrid retrieval, k = 3:

| Metric | Week 11 | Week 12 (frozen) |
|---|---|---|
| Correct tool | 100% | 100% |
| Valid structured output on the first try | 100% | 100% |
| Extraction precision / recall / F1 | 0.71 / 0.71 / 0.71 | 1.00 / 1.00 / 1.00 |
| Lookups citing the right records | 100% | 100% |
| Lookup answers with no unsupported claim | (not measured) | 100% |
| Returned schedules that passed validation | 100% | 100% |
| Median seconds per turn | 25 | 23 |

We tuned on these scenarios, so a perfect score here says little about new requests. The held-out run in Week 13 is the real test.

## What changed this week

### 1. Python writes the facts in lookup answers

We added a check for unsupported claims to the evaluation. It looks for rooms, teachers and days in the model's text that are not in the records it cites. The check immediately found a real error that citation accuracy had missed. In dev-01 the answer cited the right record (Thursday 08–10) but said "marți" (Tuesday). Giving the Romanian day name next to each record did not help: the model then answered "marți (luni) de la ora 10:00-12:00".

So the model no longer writes timetable facts. It returns the numbers of the records that answer the question, the student's language, and at most one short note. Python then writes each cited record in that language, with its day, time, room, teacher and week pattern. This matches a rule we set in Milestone 2: the model never creates timetable facts. Lookups also got faster (17 s median instead of 24 s), because the model writes less.

### 2. Extraction: one more worked example instead of more rules

Two dev requests were extracted wrongly in Week 11:
- dev-06: "the lab ends at 8pm, too late" became unavailable 20:00–24:00, which still allows the 18:00–20:00 lab.
- dev-07: "so I don't have FP lab on Tuesday 10-12" became a free-Tuesday preference.

We first added three rules to the prompt: classes last 2 hours, so block the whole class; a named slot is unavailable for those hours only; an outside reason makes a constraint hard. The 4B model's output did not change on either request.

We then removed the rules and added a third worked example. It uses a made-up group (914/2) and course: a seminar that ends at 20:00 is too late for the last train, and another group's teacher already said no. With it, both requests come out right in every run, and dev F1 is 1.00.

The example is modeled on the kind of mistake we saw on dev, so it may fit those two scenarios more than it fixes the problem. The held-out set has 9 switching and extraction scenarios we have not looked at, and it will show which.

We also saw that extraction is not fully deterministic at temperature 0 on CPU. In the run before the fix, dev-07 named the refused subgroup in one run and left it out in the next. We report single runs and note this.

### 3. Basic vs. corrective RAG

Five dev lookups are too few to compare two answer flows. `eval/lookups.py` therefore generates 30 lookup questions from the snapshot with a fixed seed: for each of the five cohorts, 4 questions about one of its group's activities and 2 about a course of another year that this timetable does not have. Course names are written as students type them, in lower case, without diacritics and sometimes shortened. A shortened name is used only if it still names exactly one course. A test checks that the committed file is exactly the generator's output and that every positive question has exactly one correct activity.

Corrective RAG (`--rag corrective`): when the answer step judges that the records do not answer the question, it writes a better query. The agent then searches once more without the exact filters and answers from both sets of records.

| | Basic, dev (5) | Corrective, dev | Basic, generated (30) | Corrective, generated |
|---|---|---|---|---|
| Lookups citing the right records | 100% | 100% | 90% | 90% |
| Answers with no unsupported claim | 100% | 100% | 100% | 100% |
| Lookups that searched a second time | 0% | 20% | 0% | 27% |
| Model calls per lookup | 2.0 | 2.2 | 2.0 | 2.27 |
| Median seconds per lookup | 17 | 18 | 20 | 30 |

Full tables: `docs/results/rag-comparison.md`.

**Decision: basic RAG.** All 20 generated questions about existing activities were answered right by both variants. Both failed on the same 3 of the 10 questions about missing courses, by citing a course with a similar name:
- "calcul afectiv" → Retele de calculatoare;
- "arhitectura sistemelor de calcul" → Arhitectura aplicatiilor cloud;
- "fundamentele programarii" → Bazele programarii logice si functionale.

In two of these the grading step called the wrong record sufficient. In the third it searched again and still cited it. The grader is the same small model that made the mistake, so corrective RAG only added a second search, about 0.3 extra model calls per lookup and 10 seconds. This closest-match error on missing courses is our main known limit for lookups.

### 4. Freeze

`python -m eval.freeze --rag basic` wrote `eval/frozen.json`. It holds the settings (chat model `qwen3.5-4b`, temperature 0, reasoning off, Nomic embeddings, hybrid retrieval, k = 3, basic RAG, snapshot 2026-1) and a SHA-256 of each of the 37 files on the app path: agent, MCP server, retrieval, solver, validator, ingest, the evaluation runner and the snapshot pages. Line endings are ignored, so Windows and Linux checkouts give the same hashes.

- `tests/test_freeze.py` fails if any of those files changes.
- `eval.agent` runs the held-out set only with `--i-am-week-13`, only when the app path matches the freeze, and always with the frozen settings, whatever is passed on the command line. Writing this test showed that the flag check from Week 11 could never have passed, because argparse rejected the unknown flag; it is now a real option.
- If we find a bug on the development set before Week 13, we may fix it and freeze again, with the reason in the freeze note. We never re-freeze because of held-out results.

## Open items

- Teammates: re-review your held-out scenarios before the Week 13 run (the Week 10 changes to elective courses and subgroups).
- Week 13 (due Sun 10 Jan 2027): one held-out run on the frozen system, then error analysis. The optional calendar export is only if time allows.
- Week 14 (due Sun 17 Jan 2027): the presentation: architecture, measured results, limits (closest-match on missing courses, a prompt example tuned on dev, slight run-to-run variation), next steps.

## Checks

`python -m pytest`: 147 tests pass, including the freeze tests and the new tests for corrective RAG, the unsupported-claim check and the generated questions. `python -m eval.freeze --check`: the app path matches the freeze.
