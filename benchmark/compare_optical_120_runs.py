"""Create publication-style comparisons for completed optical-120 benchmark runs."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


DEFAULT_RUNS = {
    "GlassSimAgent": Path("benchmark_results/optical-120-agent-final"),
    "DeepSeek V4 Flash": Path("benchmark_results/optical-120-deepseek-v4-flash/20260720T084556Z"),
    "DeepSeek V4 Pro": Path(
        "benchmark_results/optical-120-deepseek-v4-pro/20260720T084556Z"
    ),
    "Qwen3 Max": Path("benchmark_results/optical-120-qwen3-max/20260720T084556Z"),
}
THRESHOLDS = (0.01, 0.05, 0.10)


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def bootstrap_ci(
    values: np.ndarray, *, seed: int = 42, samples: int = 10_000
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    means = np.mean(
        rng.choice(values, size=(samples, len(values)), replace=True), axis=1
    )
    return tuple(np.quantile(means, [0.025, 0.975]))


def load_run(label: str, path: Path) -> dict:
    rows = read_jsonl(path / "results.jsonl")
    if len(rows) != 120:
        raise ValueError(f"{label}: expected 120 rows, found {len(rows)}")
    ids = [row["example_id"] for row in rows]
    if len(set(ids)) != 120:
        raise ValueError(f"{label}: example IDs are not unique")
    errors = np.array(
        [
            float(row["numeric_relative_error"])
            if row.get("numeric_relative_error") is not None
            else math.inf
            for row in rows
        ]
    )
    scores = np.array([float(row.get("score") or 0.0) for row in rows])
    latencies = np.array([float(row["latency_seconds"]) for row in rows])
    output_tokens = np.array(
        [float(row["output_tokens"]) for row in rows if row.get("output_tokens")]
    )
    low, high = bootstrap_ci(scores)
    return {
        "label": label,
        "path": str(path),
        "rows": rows,
        "ids": ids,
        "errors": errors,
        "scores": scores,
        "latencies": latencies,
        "output_tokens": output_tokens,
        "mean_score": float(np.mean(scores)),
        "success_rate": float(np.mean([row.get("success", False) for row in rows])),
        "score_ci_low": float(low),
        "score_ci_high": float(high),
        "median_latency_seconds": float(np.median(latencies)),
        "mean_latency_seconds": float(np.mean(latencies)),
        "p90_latency_seconds": float(np.quantile(latencies, 0.90)),
        "threshold_accuracy": {
            f"{int(t * 100)}pct": float(np.mean(errors <= t)) for t in THRESHOLDS
        },
        "median_output_tokens": (
            float(np.median(output_tokens)) if output_tokens.size else None
        ),
        "total_output_tokens": (
            int(np.sum(output_tokens)) if output_tokens.size else None
        ),
    }


def style_axes(ax: plt.Axes) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.22, linewidth=0.7)


def plot_threshold_accuracy(runs: list[dict], output: Path) -> None:
    fig, ax = plt.subplots(figsize=(8.2, 4.8), constrained_layout=True)
    x = np.arange(len(runs))
    width = 0.23
    colors = ("#2166ac", "#67a9cf", "#d1e5f0")
    for idx, (threshold, color) in enumerate(zip(THRESHOLDS, colors)):
        values = [
            run["threshold_accuracy"][f"{int(threshold * 100)}pct"] * 100
            for run in runs
        ]
        bars = ax.bar(
            x + (idx - 1) * width,
            values,
            width,
            label=f"Relative error ≤ {int(threshold * 100)}%",
            color=color,
            edgecolor="#333333",
            linewidth=0.5,
        )
        ax.bar_label(bars, fmt="%.0f%%", padding=2, fontsize=8)
    ax.set_xticks(x, [run["label"] for run in runs], rotation=12, ha="right")
    ax.set_ylabel("Accuracy (%)")
    ax.set_ylim(0, 105)
    ax.legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.01))
    style_axes(ax)
    fig.savefig(output / "threshold_accuracy.png", dpi=300)
    fig.savefig(output / "threshold_accuracy.pdf")
    fig.savefig(output / "threshold_accuracy.svg")
    plt.close(fig)


def plot_score_latency(runs: list[dict], output: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.2, 4.8), constrained_layout=True)
    for marker, run in zip(("o", "s", "^", "D"), runs):
        x = run["median_latency_seconds"]
        y = run["mean_score"]
        yerr = np.array(
            [[y - run["score_ci_low"]], [run["score_ci_high"] - y]]
        )
        ax.errorbar(
            x,
            y,
            yerr=yerr,
            marker=marker,
            markersize=8,
            capsize=3,
            linewidth=1.2,
            label=run["label"],
        )
        ax.annotate(run["label"], (x, y), xytext=(6, 5), textcoords="offset points")
    ax.set_xscale("log")
    ax.set_xlabel("Median latency per question (s, log scale)")
    ax.set_ylabel("Mean continuous score")
    ax.set_ylim(0.68, 1.0)
    style_axes(ax)
    fig.savefig(output / "score_latency_tradeoff.png", dpi=300)
    fig.savefig(output / "score_latency_tradeoff.pdf")
    plt.close(fig)


def plot_error_ecdf(runs: list[dict], output: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.2, 4.8), constrained_layout=True)
    for run in runs:
        capped = np.minimum(run["errors"] * 100, 100)
        x = np.sort(capped)
        y = np.arange(1, len(x) + 1) / len(x) * 100
        ax.step(x, y, where="post", linewidth=1.8, label=run["label"])
    for threshold in (1, 5, 10):
        ax.axvline(threshold, color="#777777", linewidth=0.7, linestyle="--")
    ax.set_xscale("symlog", linthresh=0.1)
    ax.set_xlim(0, 110)
    ax.set_ylim(0, 102)
    ax.set_xlabel("Absolute relative error (%)")
    ax.set_ylabel("Questions at or below error (%)")
    ax.legend(frameon=False, loc="lower right")
    style_axes(ax)
    fig.savefig(output / "relative_error_ecdf.png", dpi=300)
    fig.savefig(output / "relative_error_ecdf.pdf")
    plt.close(fig)


def plot_difficulty_accuracy(runs: list[dict], output: Path) -> None:
    difficulties = ("easy", "medium", "hard")
    fig, axes = plt.subplots(
        1, 3, figsize=(10.2, 4.1), sharey=True, constrained_layout=True
    )
    for ax, difficulty in zip(axes, difficulties):
        values = []
        for run in runs:
            selected = [
                row
                for row in run["rows"]
                if str(row.get("category", "")).endswith(difficulty)
            ]
            values.append(
                100
                * np.mean(
                    [
                        row.get("numeric_relative_error") is not None
                        and row["numeric_relative_error"] <= 0.05
                        for row in selected
                    ]
                )
            )
        bars = ax.bar(
            np.arange(len(runs)),
            values,
            color="#67a9cf",
            edgecolor="#333333",
            linewidth=0.5,
        )
        ax.bar_label(bars, fmt="%.0f%%", padding=2, fontsize=8)
        ax.set_title(difficulty.capitalize())
        ax.set_xticks(
            np.arange(len(runs)),
            [run["label"] for run in runs],
            rotation=35,
            ha="right",
        )
        ax.set_ylim(0, 105)
        style_axes(ax)
    axes[0].set_ylabel("Accuracy at ≤5% relative error (%)")
    fig.savefig(output / "difficulty_accuracy.png", dpi=300)
    fig.savefig(output / "difficulty_accuracy.pdf")
    plt.close(fig)


def write_outputs(runs: list[dict], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    serializable = [
        {key: value for key, value in run.items() if key not in {"rows", "ids", "errors", "scores", "latencies", "output_tokens"}}
        for run in runs
    ]
    (output / "comparison_summary.json").write_text(
        json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (output / "comparison_summary.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        fields = [
            "model",
            "mean_score",
            "success_rate",
            "score_ci_low",
            "score_ci_high",
            "accuracy_1pct",
            "accuracy_5pct",
            "accuracy_10pct",
            "median_latency_seconds",
            "p90_latency_seconds",
            "median_output_tokens",
            "total_output_tokens",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            writer.writerow(
                {
                    "model": run["label"],
                    "mean_score": run["mean_score"],
                    "success_rate": run["success_rate"],
                    "score_ci_low": run["score_ci_low"],
                    "score_ci_high": run["score_ci_high"],
                    "accuracy_1pct": run["threshold_accuracy"]["1pct"],
                    "accuracy_5pct": run["threshold_accuracy"]["5pct"],
                    "accuracy_10pct": run["threshold_accuracy"]["10pct"],
                    "median_latency_seconds": run["median_latency_seconds"],
                    "p90_latency_seconds": run["p90_latency_seconds"],
                    "median_output_tokens": run["median_output_tokens"],
                    "total_output_tokens": run["total_output_tokens"],
                }
            )

    header = (
        "| Model | End-to-end score (95% bootstrap CI) | Success | ≤1% | ≤5% | ≤10% | "
        "Median latency | Median output tokens |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|\n"
    )
    table = "".join(
        f"| {run['label']} | {run['mean_score']:.3f} "
        f"({run['score_ci_low']:.3f}–{run['score_ci_high']:.3f}) | "
        f"{run['success_rate']:.1%} | "
        f"{run['threshold_accuracy']['1pct']:.0%} | "
        f"{run['threshold_accuracy']['5pct']:.0%} | "
        f"{run['threshold_accuracy']['10pct']:.0%} | "
        f"{run['median_latency_seconds']:.2f} s | "
        f"{run['median_output_tokens']:.0f}"
        f" |\n"
        if run["median_output_tokens"] is not None
        else f"| {run['label']} | {run['mean_score']:.3f} "
        f"({run['score_ci_low']:.3f}–{run['score_ci_high']:.3f}) | "
        f"{run['success_rate']:.1%} | "
        f"{run['threshold_accuracy']['1pct']:.0%} | "
        f"{run['threshold_accuracy']['5pct']:.0%} | "
        f"{run['threshold_accuracy']['10pct']:.0%} | "
        f"{run['median_latency_seconds']:.2f} s | n/a |\n"
        for run in runs
    )
    (output / "REPORT.md").write_text(
        "# Optoelectronic-materials 120 model comparison\n\n"
        "All runs contain the same 120 frozen numeric questions; the agent has one recorded timeout and the baselines have 120 successful "
        "responses. Failed or timed-out questions receive score 0. Continuous "
        "score is `max(0, 1-relative_error)`; confidence "
        "intervals are question-level nonparametric bootstrap intervals "
        "(10,000 resamples, seed 42).\n\n"
        + header
        + table
        + "\n## Figures\n\n"
        "- `threshold_accuracy`: accuracy under three numerical tolerances.\n"
        "- `score_latency_tradeoff`: quality–latency trade-off; vertical bars are "
        "95% bootstrap confidence intervals.\n"
        "- `relative_error_ecdf`: complete error distribution, capped at 100% for "
        "display.\n"
        "- `difficulty_accuracy`: ≤5% accuracy split by the frozen difficulty tags.\n\n"
        "Token counts are unavailable for GlassSimAgent because its adapter did "
        "not return usage metadata. Therefore token-efficiency comparisons should "
        "not be made for that run.\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("benchmark_results/optical-120-four-model-comparison"),
    )
    args = parser.parse_args()
    runs = [load_run(label, path) for label, path in DEFAULT_RUNS.items()]
    expected_ids = set(runs[0]["ids"])
    for run in runs[1:]:
        if set(run["ids"]) != expected_ids:
            raise ValueError(f"{run['label']}: question set differs from reference")
    write_outputs(runs, args.output)
    plot_threshold_accuracy(runs, args.output)
    plot_score_latency(runs, args.output)
    plot_error_ecdf(runs, args.output)
    plot_difficulty_accuracy(runs, args.output)


if __name__ == "__main__":
    main()
