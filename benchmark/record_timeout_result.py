"""Create a traceable failed benchmark row for an externally enforced timeout."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.GlassCrewAgent.benchmarking.cli import load_examples
from src.GlassCrewAgent.benchmarking.schema import ModelResponse
from src.GlassCrewAgent.benchmarking.scoring import score_response


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("example_id")
    parser.add_argument("output", type=Path)
    parser.add_argument("--benchmark", required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--seconds", type=float, required=True)
    args = parser.parse_args()
    examples = {x.id: x for x in load_examples(args.dataset, args.benchmark)}
    example = examples[args.example_id]
    response = ModelResponse(
        model_id=args.model_id,
        example_id=example.id,
        text="",
        latency_seconds=args.seconds,
        success=False,
        error=f"TimeoutError: externally stopped after {args.seconds:.1f} seconds",
    )
    row = score_response(example, response)
    row["repeat"] = 0
    row["timestamp"] = datetime.now(timezone.utc).isoformat()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "examples.jsonl").write_text(
        json.dumps(example.to_dict(), ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.output / "results.jsonl").write_text(
        json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.output / "manifest.json").write_text(
        json.dumps(
            {
                "kind": "externally_enforced_timeout",
                "model_id": args.model_id,
                "example_id": example.id,
                "timeout_seconds": args.seconds,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
