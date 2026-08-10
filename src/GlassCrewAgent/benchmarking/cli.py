from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .datasets import (
    deterministic_sample,
    load_csv,
    load_json_or_jsonl,
    load_mascqa,
    load_parquet,
)
from .models import adapters_from_config
from .reporting import plot_summary, write_summary
from .runner import run_benchmark


def load_examples(path: Path, benchmark: str | None):
    if benchmark == "mascqa":
        return load_mascqa(path)
    if path.suffix.lower() == ".csv":
        return load_csv(path, benchmark)
    if path.suffix.lower() == ".parquet":
        return load_parquet(path, benchmark)
    return load_json_or_jsonl(path, benchmark)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="GlassCrewAgent benchmark harness")
    commands = root.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run one or more models on a benchmark")
    run.add_argument("--dataset", type=Path, required=True)
    run.add_argument("--benchmark")
    run.add_argument("--models", type=Path, required=True)
    run.add_argument("--output", type=Path, default=Path("benchmark_results"))
    run.add_argument("--limit", type=int)
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--repeats", type=int, default=1)
    report = commands.add_parser("report", help="aggregate and plot an existing run")
    report.add_argument("run_dir", type=Path)
    return root


def main() -> None:
    load_dotenv()
    args = parser().parse_args()
    if args.command == "run":
        config = yaml.safe_load(args.models.read_text(encoding="utf-8"))
        examples = deterministic_sample(
            load_examples(args.dataset, args.benchmark), args.limit, args.seed
        )
        run_dir = run_benchmark(
            examples,
            adapters_from_config(config),
            args.output,
            seed=args.seed,
            repeats=args.repeats,
        )
        write_summary(run_dir)
        plot_summary(run_dir)
        print(run_dir)
    else:
        write_summary(args.run_dir)
        plot_summary(args.run_dir)
        print(args.run_dir / "summary.csv")


if __name__ == "__main__":
    main()
