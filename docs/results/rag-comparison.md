Columns: dev basic, dev corrective, generated basic, generated corrective (all Qwen 3.5 4B, hybrid retrieval).

| Metric | qwen3.5-4b (basic RAG) | qwen3.5-4b (corrective RAG) | qwen3.5-4b (basic RAG) | qwen3.5-4b (corrective RAG) |
|---|---|---|---|---|
| Correct tool | 100% | 100% | 100% | 100% |
| Valid structured output (first try) | 100% | 100% | 100% | 100% |
| Extraction precision | 1.00 | 1.00 | – | – |
| Extraction recall | 1.00 | 1.00 | – | – |
| Extraction F1 | 1.00 | 1.00 | – | – |
| Subgroup from the message | 100% | 100% | – | – |
| Lookups citing the right records | 100% | 100% | 90% | 90% |
| Lookup answers with no unsupported claim | 100% | 100% | 100% | 100% |
| Lookups that searched a second time | 0% | 20% | 0% | 27% |
| Model calls per lookup | 2.00 | 2.20 | 2.00 | 2.27 |
| Median seconds per lookup | 17 | 18 | 20 | 30 |
| Returned schedules that passed validation | 100% | 100% | – | – |
| Median seconds per turn | 23 | 18 | 20 | 30 |
| Total seconds | 343 | 314 | 878 | 973 |
