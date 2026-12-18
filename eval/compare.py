"""Markdown table comparing agent evaluation runs (one JSON report per model).

    python -m eval.compare docs/results/agent-dev-*.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROWS = [
    ("Correct tool", "tool_accuracy", "rate"),
    ("Valid structured output (first try)", "valid_json_rate", "rate"),
    ("Extraction precision", "extraction_precision", "num"),
    ("Extraction recall", "extraction_recall", "num"),
    ("Extraction F1", "extraction_f1", "num"),
    ("Subgroup from the message", "subgroup_accuracy", "rate"),
    ("Lookups citing the right records", "citation_accuracy", "rate"),
    ("Lookup answers with no unsupported claim", "supported_answer_rate", "rate"),
    ("Lookups that searched a second time", "corrected_rate", "rate"),
    ("Model calls per lookup", "lookup_llm_calls", "num"),
    ("Median seconds per lookup", "lookup_median_seconds", "sec"),
    ("Returned schedules that passed validation", "schedule_valid_rate", "rate"),
    ("Median seconds per turn", "median_seconds", "sec"),
    ("Total seconds", "total_seconds", "sec"),
]


def fmt(v, kind):
    if v is None:
        return "–"
    if kind == "rate":
        return f"{v:.0%}"
    if kind == "sec":
        return f"{v:.0f}"
    return f"{v:.2f}"


def table(paths: list[str]) -> str:
    reports = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    names = [r["model"] + (f" ({r['rag']} RAG)" if "rag" in r else "") for r in reports]
    lines = ["| Metric | " + " | ".join(names) + " |",
             "|---|" + "---|" * len(reports)]
    for label, key, kind in ROWS:
        if all(r["summary"].get(key) is None for r in reports):
            continue
        lines.append(f"| {label} | " + " | ".join(fmt(r["summary"].get(key), kind) for r in reports) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(table(sys.argv[1:]))
