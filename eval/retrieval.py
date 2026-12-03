"""Retrieval experiment: Hit@k of TF-IDF, vector and hybrid retrieval on golden scenarios.

    python -m eval.retrieval eval/golden/dev.jsonl
    python -m eval.retrieval eval/golden/dev.jsonl --k 3 5 --out docs/results/retrieval-dev.json

A scenario counts as a hit at k when at least one of its expected activities
is in the top k. Scenarios without expected activities are skipped. Vector
and hybrid retrieval need LM Studio running with the Nomic embedding model;
without it they are skipped and reported as such.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from retrieval.hybrid import HybridRetriever
from retrieval.tfidf import TfidfRetriever
from retrieval.vector import LM_STUDIO_URL, NOMIC_MODEL, ChromaRetriever, LMStudioEmbedder

from .golden import CONTEXT_FIELDS, load

EVAL_CHROMA_DIR = Path("data") / "chroma-eval"


def build_retrievers(activities, embedder, chroma_dir) -> dict:
    out = {"tfidf": TfidfRetriever(activities)}
    if embedder is not None:
        out["vector"] = ChromaRetriever(activities, embedder, persist_dir=chroma_dir)
        out["hybrid"] = HybridRetriever(out["tfidf"], out["vector"])
    return out


def evaluate(scenarios, ks: list[int], embedder=None, chroma_dir=EVAL_CHROMA_DIR) -> dict:
    max_k = max(ks)
    per_context: dict[tuple, dict] = {}
    rows = []
    for s in scenarios:
        if not s.expected.get("activities") or not s.has_full_context():
            continue
        key = tuple(s.context[k] for k in CONTEXT_FIELDS)
        if key not in per_context:
            per_context[key] = build_retrievers(list(s.candidates()), embedder, chroma_dir)
        expected = {a.activity_id for a in s.expected_activities()}
        row = {"id": s.id, "request": s.request, "ranks": {}}
        for name, retriever in per_context[key].items():
            ranked = [h.activity.activity_id for h in retriever.search(s.request, k=max_k, group=s.group)]
            hit_ranks = [i + 1 for i, aid in enumerate(ranked) if aid in expected]
            row["ranks"][name] = min(hit_ranks) if hit_ranks else None
        rows.append(row)

    names = list(next(iter(per_context.values())).keys()) if per_context else []
    summary = {
        name: {
            f"hit@{k}": (sum(1 for r in rows if r["ranks"][name] and r["ranks"][name] <= k) / len(rows)) if rows else 0.0
            for k in ks
        }
        for name in names
    }
    return {"scenarios": len(rows), "summary": summary, "rows": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--k", nargs="+", type=int, default=[3, 5])
    ap.add_argument("--lm-studio", default=LM_STUDIO_URL)
    ap.add_argument("--embedding-model", default=NOMIC_MODEL)
    ap.add_argument("--no-vector", action="store_true", help="run TF-IDF only")
    ap.add_argument("--out", help="write the full results to this JSON file")
    args = ap.parse_args(argv)

    scenarios = [s for f in args.files for s in load(f)]
    embedder = None
    if not args.no_vector:
        candidate = LMStudioEmbedder(args.lm_studio, args.embedding_model)
        if candidate.available():
            embedder = candidate
        else:
            print(f"LM Studio not reachable at {args.lm_studio}: vector and hybrid retrieval skipped.")

    result = evaluate(scenarios, args.k, embedder)
    print(f"{result['scenarios']} scenarios with expected activities")
    for name, scores in result["summary"].items():
        print(f"  {name:7} " + "  ".join(f"{m} {v:.2f}" for m, v in scores.items()))
    misses = [r for r in result["rows"] if any(v is None for v in r["ranks"].values())]
    for r in misses:
        print(f"  miss {r['id']}: {r['ranks']}  ({r['request']})")

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "run_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "files": args.files,
            "embedding_model": embedder.name if embedder else None,
            "k": args.k,
        }
        Path(args.out).write_text(json.dumps({**meta, **result}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
