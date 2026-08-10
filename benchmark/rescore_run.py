"""Recompute derived scores from saved raw benchmark responses."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.GlassCrewAgent.benchmarking.reporting import plot_summary, write_summary
from src.GlassCrewAgent.benchmarking.schema import BenchmarkExample, ModelResponse
from src.GlassCrewAgent.benchmarking.scoring import score_response


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    examples = {
        row["id"]: BenchmarkExample(**row)
        for row in read_jsonl(args.run_dir / "examples.jsonl")
    }
    rescored = []
    for old in read_jsonl(args.run_dir / "results.jsonl"):
        response = ModelResponse(
            **{
                key: old.get(key)
                for key in (
                    "model_id",
                    "example_id",
                    "text",
                    "latency_seconds",
                    "success",
                    "error",
                    "input_tokens",
                    "output_tokens",
                    "cost_usd",
                )
            }
        )
        row = score_response(examples[response.example_id], response)
        row["repeat"] = old.get("repeat", 0)
        row["timestamp"] = old.get("timestamp")
        rescored.append(row)
    (args.run_dir / "results.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rescored),
        encoding="utf-8",
    )
    write_summary(args.run_dir)
    plot_summary(args.run_dir)


if __name__ == "__main__":
    main()
