# Student Timetable Organizer

A local assistant for students of the Faculty of Mathematics and Computer Science (UBB Cluj). You describe what you need in Romanian or English ("I can't come after 18 on Mondays, and I'd rather not start before 10"). The assistant answers questions about the official timetable with citations, and builds a personal timetable that respects your constraints, checked against the official records.

- A local language model (Qwen, through LM Studio) only turns the message into a structured request and words the answer.
- An OR-Tools CP-SAT solver builds the timetable from the official records.
- An independent validator checks every proposed timetable before it is shown.
- Answers to questions come from retrieval over the official records (TF-IDF + Nomic embeddings in Chroma), and every answer cites the official page and snapshot.

Design and plan: [`docs/MILESTONE-2.md`](docs/MILESTONE-2.md). Weekly notes: [`docs/notes/`](docs/notes). Results: [`docs/results/`](docs/results).

## Setup

Python 3.12:

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; on Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

[LM Studio](https://lmstudio.ai) with its local server on `http://localhost:1234`:

- chat model: `qwen3.5-4b` (the default, chosen on the development set; set `STO_MODEL` to use another, e.g. `qwen/qwen3.5-9b`);
- embedding model: `text-embedding-nomic-embed-text-v1.5`.

Without LM Studio, the tools, solver and validator still work. Search then uses TF-IDF only, and the chat sends plain messages straight to search.

## Use

```bash
python -m mcp_server.chat --context 2026-2027 1 Informatica romana 2 221 2
```

The context fields are academic year, semester, specialization, teaching language, year of study, group and (optional) subgroup. Then ask, for example:

```text
> cand e laboratorul de baze de date?
> I can't come after 18 on Mondays and I'd rather not start before 10
```

The MCP server runs on its own as well (stdio), for any MCP client:

```bash
python -m mcp_server.server
```

Its tools are `fetch_timetable`, `search_timetable`, `solve_timetable` and `validate_timetable`. The official timetable is fetched from cs.ubbcluj.ro on first use and cached in `data/timetable.sqlite`. Refresh it with `/fetch refresh` in the chat.

## Tests and evaluation

```bash
python -m pytest                                          # unit and integration tests (offline)
python -m eval.golden eval/golden/dev.jsonl eval/golden/heldout.jsonl   # check the golden dataset
python -m eval.retrieval eval/golden/dev.jsonl --k 3 5    # retrieval Hit@k (TF-IDF, vector, hybrid)
python -m eval.scheduling eval/golden/dev.jsonl           # solver + validator on scheduling scenarios
python -m eval.agent eval/golden/dev.jsonl --model qwen3.5-4b   # end-to-end agent (needs LM Studio)
python -m eval.agent eval/synthetic/lookups.jsonl --rag corrective   # RAG experiment on generated lookups
python -m eval.lookups                                    # regenerate those 30 lookups (fixed seed)
python -m eval.freeze --check                             # does the app path still match the freeze?
```

The evaluation runs on a frozen snapshot of the official pages (`eval/snapshot/2026-1/`), never on the live site. The prompts, settings and app-path code are frozen in `eval/frozen.json`. The held-out scenarios are run once, in Week 13, on the frozen system:

```bash
python -m eval.agent eval/golden/heldout.jsonl --i-am-week-13 --out docs/results/agent-heldout.json
```

## Layout

| Folder | Contents |
|---|---|
| `ingest/` | URL builder, HTML parser, SQLite cache with snapshots, refresh and diff |
| `retrieval/` | TF-IDF, Chroma (Nomic) and hybrid retrievers |
| `solver/` | Structured request schema and the CP-SAT model |
| `validator/` | Independent timetable validator |
| `mcp_server/` | The four MCP tools, the stdio server and the command-line chat |
| `agent/` | The agent loop: model client, interpretation, clarification, citations |
| `eval/` | Golden dataset, frozen snapshot and evaluation scripts |
| `tests/` | Tests on saved official pages |

University project for the UDLLM course, Faculty of Mathematics and Computer Science, Babeș-Bolyai University, 2026–2027.
