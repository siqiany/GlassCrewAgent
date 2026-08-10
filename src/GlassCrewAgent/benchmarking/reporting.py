from __future__ import annotations

import csv
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any


def read_results(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _average(values: list[float | None]) -> float | None:
    valid = [float(value) for value in values if value is not None]
    return mean(valid) if valid else None


def bootstrap_ci(values: list[float], seed: int = 42, samples: int = 2000) -> tuple[float, float]:
    if not values:
        return math.nan, math.nan
    generator = random.Random(seed)
    estimates = sorted(
        mean(generator.choices(values, k=len(values))) for _ in range(samples)
    )
    return estimates[int(samples * 0.025)], estimates[min(samples - 1, int(samples * 0.975))]


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[(row["model_id"], row["benchmark"])].append(row)
    summary = []
    for (model, benchmark), items in sorted(groups.items()):
        scored = [float(x["score"]) for x in items if x.get("score") is not None]
        ci_low, ci_high = bootstrap_ci(scored)
        latencies = [float(x["latency_seconds"]) for x in items]
        summary.append(
            {
                "model_id": model,
                "benchmark": benchmark,
                "n_attempted": len(items),
                "n_scored": len(scored),
                "coverage": len(scored) / len(items) if items else 0,
                "success_rate": mean(float(bool(x["success"])) for x in items),
                "score": mean(scored) if scored else None,
                "score_ci_low": None if math.isnan(ci_low) else ci_low,
                "score_ci_high": None if math.isnan(ci_high) else ci_high,
                "exact_match": _average([x.get("exact_match") for x in items]),
                "token_f1": _average([x.get("token_f1") for x in items]),
                "choice_accuracy": _average([x.get("choice_correct") for x in items]),
                "median_latency_seconds": median(latencies),
                "total_input_tokens": sum(x.get("input_tokens") or 0 for x in items),
                "total_output_tokens": sum(x.get("output_tokens") or 0 for x in items),
            }
        )
    return summary


def write_summary(run_dir: Path) -> tuple[Path, Path]:
    summary = summarize(read_results(run_dir / "results.jsonl"))
    json_path = run_dir / "summary.json"
    csv_path = run_dir / "summary.csv"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    if summary:
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
            writer.writeheader()
            writer.writerows(summary)
    return json_path, csv_path


def plot_summary(run_dir: Path) -> list[Path]:
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return []

    summary_path = run_dir / "summary.json"
    if not summary_path.exists():
        write_summary(run_dir)
    rows = json.loads(summary_path.read_text(encoding="utf-8"))
    scored = [row for row in rows if row["score"] is not None]
    if not scored:
        return []
    models = sorted({row["model_id"] for row in scored})
    benchmarks = sorted({row["benchmark"] for row in scored})
    width = 0.8 / max(1, len(models))
    fig, ax = plt.subplots(figsize=(max(8, len(benchmarks) * 2.2), 5.2))
    for model_index, model in enumerate(models):
        model_rows = {x["benchmark"]: x for x in scored if x["model_id"] == model}
        x_values, scores, lower, upper = [], [], [], []
        for benchmark_index, benchmark in enumerate(benchmarks):
            row = model_rows.get(benchmark)
            if not row:
                continue
            x_values.append(benchmark_index - 0.4 + width / 2 + model_index * width)
            scores.append(row["score"])
            lower.append(row["score"] - row["score_ci_low"])
            upper.append(row["score_ci_high"] - row["score"])
        ax.bar(x_values, scores, width=width, label=model, yerr=[lower, upper], capsize=2)
    ax.set_ylabel("Score (higher is better)")
    ax.set_ylim(0, 1.05)
    ax.set_xticks(range(len(benchmarks)), benchmarks)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()
    score_path = run_dir / "model_scores.png"
    fig.savefig(score_path, dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 5.2))
    for model in models:
        items = [x for x in scored if x["model_id"] == model]
        ax.scatter(
            [x["median_latency_seconds"] for x in items],
            [x["score"] for x in items],
            label=model,
            s=65,
        )
    ax.set_xlabel("Median latency per question (seconds)")
    ax.set_ylabel("Score")
    ax.set_ylim(0, 1.05)
    ax.grid(alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()
    efficiency_path = run_dir / "score_latency.png"
    fig.savefig(efficiency_path, dpi=180)
    plt.close(fig)
    return [score_path, efficiency_path]
