"""Merge interrupted benchmark run directories without duplicating examples."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.GlassCrewAgent.benchmarking.reporting import write_summary


def read_jsonl(path: Path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_jsonl(path: Path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--allowed-examples", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    examples = {}
    results = {}
    for run in args.inputs:
        for row in read_jsonl(run / "examples.jsonl"):
            examples[row["id"]] = row
        for row in read_jsonl(run / "results.jsonl"):
            key = (row["model_id"], row["example_id"], row.get("repeat", 0))
            results[key] = row
    if args.allowed_examples:
        allowed = {
            row["id"] for row in read_jsonl(args.allowed_examples)
        }
        examples = {key: row for key, row in examples.items() if key in allowed}
        results = {
            key: row for key, row in results.items() if row["example_id"] in allowed
        }
    write_jsonl(args.output / "examples.jsonl", examples.values())
    write_jsonl(args.output / "results.jsonl", results.values())
    manifest = {
        "merged_from": [str(path) for path in args.inputs],
        "examples": len(examples),
        "results": len(results),
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    write_summary(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
