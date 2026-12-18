# Week 11: Agent, clarifying questions, citations and model choice

## What we built

| Module | Purpose |
|---|---|
| `agent/llm.py` | Client for the chat model served by LM Studio, at temperature 0 with JSON-schema output. Qwen 3.5 "thinks" for over 1,000 tokens by default (174 s for one short reply on our CPU), so we send `reasoning_effort: "none"` (4 s). |
| `agent/interpret.py` | The JSON schema the model fills for each message: action (`search`, `solve`, `refresh`, `clarify`, `reject`), the context stated in the message, search hints, hard constraints, ranked preferences and excluded courses. It also holds the prompt with the hard-vs-preference rules and two few-shot examples with made-up courses. Python turns the result into the validated `TimetableRequest`. |
| `agent/agent.py` | One turn: load the cached timetable so the model sees the official course and group names, interpret, then check in Python. Python asks for missing context, repairs invalid output once, and rejects course names that are not in the timetable. It then calls the MCP tool. Lookups are answered by the model from the numbered records only, with the cited records, the official page and the snapshot appended. Python formats schedules and marks group changes as alternatives, not approvals. Context, refusals and excluded courses last for the conversation. |
| `agent/format.py` | Plain-text formatting of tool results. |
| `mcp_server/chat.py` | The command-line chat now goes through the agent (`python -m mcp_server.chat --context ...`). Without a loaded model it falls back to plain search. |
| `mcp_server/tools.py` | `fetch_timetable` also returns the course names, and `search_timetable` takes a subgroup, so a 221/2 student no longer sees 221/1's lab. |
| `eval/agent.py`, `eval/compare.py` | End-to-end evaluation through the real MCP server on the frozen snapshot, scoring tool choice, valid structured output, extraction precision/recall/F1, subgroup, citations, validated schedules and latency. `eval/compare.py` builds the comparison table. The held-out file is refused until Week 13. |

The Milestone 2 document now has the workflow diagram from the instructor's feedback (section 6.3). It shows every decision the agent and Python make for a message, and traces dev-04 from the student's message to the validated answer.

## Clarifying questions

- **Missing context.** Python checks for specialization, language and year (plus the group for scheduling) before any search or solve, and asks for exactly the missing fields (dev-09).
- **Unclear wording.** The model returns `clarify` with a question when it cannot tell what the student wants, or whether something is a requirement or a wish.
- **Invalid output.** When the model's request fails the schema, or names a course that is not in the timetable, it gets its own answer back with the errors and one more try. If that also fails, the assistant asks the student to rephrase. It never solves a request it could not validate.
- **No valid schedule.** The solver's explanation is shown, and the student is asked what they can change. For year 3 this includes which optional courses they take.

## Model comparison (development set)

`python -m eval.agent eval/golden/dev.jsonl --model <id>` for each model, all on the same agent code, prompts, frozen snapshot and hybrid retrieval, on a laptop CPU (16 GB RAM, no GPU). The table is in `docs/results/model-comparison-dev.md` and the full runs are in `docs/results/agent-dev-*.json`.

| Dev set (10 scenarios) | Qwen 3.5 4B | Llama 3.2 3B Instruct | Qwen 3.5 9B |
|---|---|---|---|
| Correct tool | 100% | 80% | 90% |
| Valid structured output on the first try | 100% | 100% | 100% |
| Extraction precision / recall / F1 | 0.71 / 0.71 / 0.71 | 0.25 / 0.14 / 0.18 | 1.00 / 0.71 / 0.83 |
| Subgroup taken from the message | 100% | 100% | 100% |
| Lookups citing the right records | 100% | 60% | 60% |
| Returned schedules that passed validation | 100% | 100% | 100% |
| Median seconds per turn | 25 | 18 | 62 |

**Choice: Qwen 3.5 4B** (now the default). The F1-only decision rule from Milestone 2 would have picked the 9B, but on the development set F1 rests on 4 scenarios and 7 constraints, and both Qwen models found the same 5. On every other criterion we listed, the 4B did better: tool choice, grounded answers and latency. Milestone 2, section 7 records the choice and the reasons.

### Errors we saw

- **Qwen 3.5 4B.** dev-06 ("the lab ends at 8pm, too late") became unavailable 20:00–24:00, where 18:00–24:00 is needed to avoid that lab. dev-07 ("so I don't have FP lab on Tuesday 10–12") became a free-Tuesday preference instead of a hard 10–12 block; the scenario notes already mark this one as ambiguous.
- **Qwen 3.5 9B.** dev-03 gave the wrong day for the lab (Tuesday instead of Thursday) and cited nothing. In dev-08 it said nothing is on Friday at 8, though both alternating seminars were retrieved. dev-06 was answered as a lookup ("you cannot attend") instead of being solved.
- **Llama 3.2 3B.** It treated two scheduling requests as lookups and wrote few constraints. In the first run it reused "Algoritmi" from a few-shot example as a refused course. This showed that nothing checked course names, so Python now rejects names that are not in the timetable, and we re-ran all three models after that fix.

The first search in a new cohort is slow (up to 2–3 minutes) while Chroma embeds its records. After that the embeddings are cached.

## Retrieval on the final development set

`python -m eval.retrieval eval/golden/dev.jsonl --k 3 5 --out docs/results/retrieval-dev.json` (it replaces the run on the draft scenarios):

| Retriever | Hit@3 | Hit@5 |
|---|---|---|
| TF-IDF | 0.67 | 1.00 |
| Vector (Nomic) | 1.00 | 1.00 |
| Hybrid | 1.00 | 1.00 |

## Checks

`python -m pytest`: 138 tests pass. The 13 new agent tests use a scripted model, so they run without LM Studio. They cover missing context, official course names in the prompt, cited answers, unknown courses, the repair retry, giving up after two bad answers, refusals across turns, switches presented as alternatives, the semester from the date, and extraction scoring.

## Next (Week 12, progress review)

- Prompt work on the development scenarios (dev-06, dev-07), then re-measure.
- Basic RAG vs. the one-retry corrective RAG experiment.
- Freeze the app path and the settings.
- Teammates re-review their held-out scenarios.
