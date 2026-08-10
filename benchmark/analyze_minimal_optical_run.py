"""Unit-aware report for the frozen MatSciBench optical smoke subset."""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from statistics import mean, median


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


def final_value(text: str) -> tuple[float | None, str]:
    matches = re.findall(rf"FINAL\s*[:：]\s*({NUMBER})([^\n]*)", text, re.I)
    if not matches:
        return None, ""
    value, unit = matches[-1]
    return float(value), unit.strip().lower()


def normalize_to_reference(value: float, unit: str, reference: float, reference_unit: str):
    ref_unit = reference_unit.lower()
    if "%" in unit and reference < 1 and "%" not in ref_unit:
        value /= 100
    if ("μs" in ref_unit or "\\mu s" in ref_unit) and re.search(r"(^|\s)s($|\s)", unit):
        value *= 1e6
    if "mm^{-1}" in ref_unit and ("cm" in unit and ("⁻¹" in unit or "-1" in unit)):
        value /= 10
    return value


def load_run(run_dir: Path):
    examples = {
        row["id"]: row
        for row in map(json.loads, (run_dir / "examples.jsonl").open(encoding="utf-8"))
    }
    return [
        (row, examples[row["example_id"]])
        for row in map(json.loads, (run_dir / "results.jsonl").open(encoding="utf-8"))
    ]


def example_metadata(example):
    metadata = example.get("metadata", {})
    return metadata.get("source_record", {}).get("metadata", metadata)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("agent_run", type=Path)
    parser.add_argument("baseline_run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    evaluated = []
    selected_runs = [
        (args.agent_run, "glasscrewagent-full"),
        (args.baseline_run, "same-base-llm-no-tools"),
    ]
    for run_dir, selected_model in selected_runs:
        for row, example in load_run(run_dir):
            if row["model_id"] != selected_model:
                continue
            metadata = example_metadata(example)
            predicted, predicted_unit = final_value(row["text"])
            reference = float(example["answer"])
            if predicted is not None:
                predicted = normalize_to_reference(
                    predicted, predicted_unit, reference, metadata.get("unit", "")
                )
                # Difference questions commonly report "x% smaller" as either
                # -x% or a positive magnitude. Treat those equivalent.
                if "%" in metadata.get("unit", "") and "difference" in example["question"].lower():
                    predicted = abs(predicted)
                    reference = abs(reference)
                relative_error = abs(predicted - reference) / max(abs(reference), 1e-12)
            else:
                relative_error = None
            evaluated.append(
                {
                    "model_id": row["model_id"],
                    "example_id": row["example_id"],
                    "success": row["success"],
                    "reference": reference,
                    "reference_unit": metadata.get("unit", ""),
                    "prediction_normalized": predicted,
                    "relative_error": relative_error,
                    "correct_at_5pct": bool(
                        row["success"] and relative_error is not None and relative_error <= 0.05
                    ),
                    "latency_seconds": row["latency_seconds"],
                }
            )
    with (args.output / "unit_aware_results.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(evaluated[0]))
        writer.writeheader()
        writer.writerows(evaluated)
    summaries = []
    for model in sorted({row["model_id"] for row in evaluated}):
        rows = [row for row in evaluated if row["model_id"] == model]
        summaries.append(
            {
                "model_id": model,
                "attempted": len(rows),
                "correct": sum(row["correct_at_5pct"] for row in rows),
                "accuracy": mean(row["correct_at_5pct"] for row in rows),
                "success_rate": mean(row["success"] for row in rows),
                "mean_latency_seconds": mean(row["latency_seconds"] for row in rows),
                "median_latency_seconds": median(row["latency_seconds"] for row in rows),
                "total_latency_seconds": sum(row["latency_seconds"] for row in rows),
            }
        )
    (args.output / "unit_aware_summary.json").write_text(
        json.dumps(summaries, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    lines = [
        "# Optical Materials Agent Benchmark",
        "",
        "## Protocol",
        "",
        "- Public source: MatSciBench test split",
        f"- Frozen subset: {len({row['example_id'] for row in evaluated})} text-only, single-numeric optical-material questions",
        "- Correctness: unit-normalized relative error <= 5%",
        "- Agent: full GlassCrewAgent with normal tool access",
        "- Reference baseline: the same base LLM without tools, up to 8192 output tokens",
        "- Repetitions: 1 (smoke benchmark, not a statistically conclusive leaderboard)",
        "",
        "## Results",
        "",
        "| System | Correct | Accuracy | Success | Mean latency/question | Median latency/question |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for item in summaries:
        lines.append(
            f"| {item['model_id']} | {item['correct']}/{item['attempted']} | "
            f"{item['accuracy']:.1%} | {item['success_rate']:.1%} | "
            f"{item['mean_latency_seconds']:.2f}s | {item['median_latency_seconds']:.2f}s |"
        )
    agent_summary = next(x for x in summaries if x["model_id"] == "glasscrewagent-full")
    baseline_summary = next(x for x in summaries if x["model_id"] == "same-base-llm-no-tools")
    missing_final = sum(
        row["model_id"] == "same-base-llm-no-tools"
        and row["success"]
        and row["prediction_normalized"] is None
        for row in evaluated
    )
    lines += [
        "",
        "## Interpretation",
        "",
        f"Under the strict required-answer protocol, the full agent scored {agent_summary['correct']}/{agent_summary['attempted']} and the no-tools baseline scored {baseline_summary['correct']}/{baseline_summary['attempted']}. The baseline had {missing_final} successful API responses that exhausted the output budget without emitting the required `FINAL` line; these count as failures, although intermediate reasoning may contain a useful value. Therefore this result measures end-to-end answer completion and format adherence as well as numerical reasoning.",
        "",
        "This second-stage subset is a compact functional benchmark, not a statistically conclusive leaderboard. It uses one run per question, and the questions are self-contained numeric problems; it does not yet isolate the value of retrieval, Materials Project access, FDTD, or VASP tools. Latency includes full routing and tool overhead.",
        "",
        "The initially generated scalar score is not used as the headline result because it did not normalize equivalent units such as s/us, fraction/percent, and cm^-1/mm^-1.",
    ]
    (args.output / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    import matplotlib.pyplot as plt

    labels = [x["model_id"] for x in summaries]
    accuracies = [100 * x["accuracy"] for x in summaries]
    latencies = [x["mean_latency_seconds"] for x in summaries]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.4))
    axes[0].bar(labels, accuracies)
    axes[0].set_ylim(0, 105)
    axes[0].set_ylabel("Accuracy (%)")
    axes[0].set_title("Unit-normalized correctness")
    axes[1].bar(labels, latencies)
    axes[1].set_ylabel("Seconds per question")
    axes[1].set_title("Mean latency")
    for axis in axes:
        axis.tick_params(axis="x", labelrotation=15)
        axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(args.output / "minimal_benchmark_comparison.png", dpi=180)


if __name__ == "__main__":
    main()
