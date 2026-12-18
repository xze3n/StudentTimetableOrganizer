"""Freeze the app path and the experiment settings before the held-out run (Week 12).

    python -m eval.freeze --rag basic      # write eval/frozen.json
    python -m eval.freeze --check          # does the code still match it?

The freeze records the settings the held-out run must use (chat model,
embedding model, retriever, k, RAG variant, temperature) and a SHA-256 of every
file on the app path: agent, MCP server, retrieval, solver, validator, ingest
and the frozen timetable snapshot. Line endings are ignored, so the hashes are
the same on Windows and Linux checkouts.

``tests/test_freeze.py`` fails when any of those files changes after the
freeze, and ``eval.agent`` refuses to run the held-out set unless the code
matches. Changing the app path after the freeze therefore needs a new freeze,
which we only do for bug fixes found on the development set, never because of
held-out results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "eval" / "frozen.json"
APP_PATH = [
    "agent/*.py", "mcp_server/*.py", "retrieval/*.py", "solver/*.py", "validator/*.py", "ingest/*.py",
    "eval/agent.py", "eval/snapshot.py", "eval/snapshot/2026-1/*.html",
]


def file_hashes() -> dict[str, str]:
    out = {}
    for pattern in APP_PATH:
        for path in sorted(ROOT.glob(pattern)):
            data = path.read_bytes().replace(b"\r\n", b"\n")
            out[path.relative_to(ROOT).as_posix()] = hashlib.sha256(data).hexdigest()
    return out


def settings(rag: str) -> dict:
    from agent.llm import DEFAULT_MODEL
    from mcp_server.tools import SEMANTIC_K
    from retrieval.vector import NOMIC_MODEL

    return {
        "chat_model": DEFAULT_MODEL, "temperature": 0, "reasoning_effort": "none",
        "embedding_model": NOMIC_MODEL, "retriever": "hybrid", "semantic_k": SEMANTIC_K, "rag": rag,
        "snapshot": "eval/snapshot/2026-1",
    }


def load_frozen() -> dict:
    return json.loads(FROZEN.read_text(encoding="utf-8"))


def changes(frozen: dict | None = None) -> list[str]:
    """Files added, removed or changed since the freeze, and settings that differ."""
    frozen = frozen or load_frozen()
    now, then = file_hashes(), frozen["files"]
    out = [f"changed: {f}" for f in sorted(now.keys() & then.keys()) if now[f] != then[f]]
    out += [f"added: {f}" for f in sorted(now.keys() - then.keys())]
    out += [f"removed: {f}" for f in sorted(then.keys() - now.keys())]
    current = settings(frozen["settings"]["rag"])
    out += [f"setting {k}: frozen {v!r}, now {current.get(k)!r}"
            for k, v in frozen["settings"].items() if current.get(k) != v]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rag", choices=["basic", "corrective"], help="RAG variant to freeze")
    ap.add_argument("--note", default="", help="why this freeze was made")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.check:
        diff = changes()
        print("\n".join(diff) if diff else "The app path matches the freeze.")
        return 1 if diff else 0
    if not args.rag:
        ap.error("--rag is required when freezing")
    data = {
        "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": args.note,
        "settings": settings(args.rag),
        "files": file_hashes(),
    }
    FROZEN.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"froze {len(data['files'])} files and the settings in {FROZEN.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
