from __future__ import annotations

import json
import platform
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .models import ModelAdapter
from .schema import BenchmarkExample
from .scoring import score_response


def run_benchmark(
    examples: list[BenchmarkExample],
    adapters: list[ModelAdapter],
    output_dir: Path,
    seed: int = 42,
    repeats: int = 1,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = output_dir / run_id
    run_dir.mkdir()
    random.seed(seed)

    manifest = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "repeats": repeats,
        "models": [adapter.model_id for adapter in adapters],
        "examples": len(examples),
        "python": sys.version,
        "platform": platform.platform(),
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (run_dir / "examples.jsonl").open("w", encoding="utf-8") as handle:
        for example in examples:
            handle.write(json.dumps(example.to_dict(), ensure_ascii=False) + "\n")

    results_path = run_dir / "results.jsonl"
    with results_path.open("w", encoding="utf-8") as handle:
        for repeat in range(repeats):
            for example in examples:
                for adapter in adapters:
                    response = adapter.generate(example)
                    row = score_response(example, response)
                    row["repeat"] = repeat
                    row["timestamp"] = datetime.now(timezone.utc).isoformat()
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
    return run_dir
