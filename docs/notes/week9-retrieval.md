# Week 9 — Retrieval and golden-dataset setup

## What we built

| Module | Purpose |
|---|---|
| `retrieval/documents.py` | One searchable text per activity, with key fields in Romanian and English ("Laborator (lab, laboratory)", "Monday (Luni)", "odd weeks only (sapt. 1)"), plus flat metadata for filters and citations. |
| `retrieval/tfidf.py` | Keyword baseline: TF-IDF over word 1–2-grams, ignoring case and diacritics, keeping numbers such as group 211 or "8". |
| `retrieval/vector.py` | Nomic `text-embedding-nomic-embed-text-v1.5` through LM Studio, stored in a persistent Chroma collection (cosine). Uses Nomic's `search_document:` / `search_query:` prefixes. Embeddings are keyed by `activity_id`, so only new or changed activities are embedded after a refresh. |
| `retrieval/hybrid.py` | Reciprocal rank fusion (c = 60) of the TF-IDF and vector rankings. Ranks only, so the two score scales need no calibration. |
| `eval/snapshot/2026-1/` | Frozen evaluation snapshot: saved official pages (index, I1, I2, I3, IE1, IA2). Golden answers refer to these pages only. |
| `eval/golden.py` | Loads scenarios and checks them: required fields, valid category and tool, an independent reviewer, and that every expected activity matches exactly one record in the snapshot. |
| `eval/retrieval.py` | Hit@k for TF-IDF, vector and hybrid retrieval; writes full results to JSON with `--out`. Runs TF-IDF only when LM Studio is not reachable. |

Every retriever works on one student context (one snapshot) and supports a group filter that keeps the group's own activities and the whole-year activities the group also attends.

## Golden dataset

The format is documented in `eval/golden/README.md`. `eval/golden/examples.jsonl` holds 3 example scenarios that show the format; they are **not** part of the dataset.

**Still to do (team):** the 10 development scenarios in `eval/golden/dev.jsonl`, written by us and each reviewed by a second team member (2–3 each), following the category split in Milestone 2, section 4.

## First run (format check only)

On the 3 example scenarios, with Nomic loaded in LM Studio:

| Retriever | Hit@3 | Hit@5 |
|---|---|---|
| TF-IDF | 1.00 | 1.00 |
| Vector | 0.67 | 1.00 |
| Hybrid | 1.00 | 1.00 |

Three examples are far too few to compare retrievers; this run only shows that the pipeline works end to end. The real comparison is on the 10 development scenarios once they are written.

## Tests

`tests/test_retrieval.py` (14 tests) covers the bilingual text, TF-IDF on exact tokens and diacritics, the group filter, Chroma indexing without re-embedding and restriction to the retriever's own activities (with a deterministic fake embedder, so no LM Studio is needed), the RRF ordering, and the golden-scenario checks. Total: 94 tests.
