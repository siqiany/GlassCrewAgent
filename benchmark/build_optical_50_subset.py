"""Build the frozen 50-question optical-materials MatSciBench subset."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq


SELECTED_IDS = [
    # Easy (20)
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.2",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.6",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.18",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.1",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.3",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.6",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.7",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.8",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_PP 14.4",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.31",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.33",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.9",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.11",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.19",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.3",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.5",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 7.8",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 7.9",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 8.1",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 8.5",
    # Medium (18)
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.13",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.16",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 15.3",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_PP 13.6",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_PP 14.1",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.51",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.65",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.3",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.15",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 2.8",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 2.9",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.6",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.9",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.12",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 6.2",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 7.7",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 8.4",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 9.4",
    # Hard (12)
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 8.6",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.14",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.15",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.19",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.23",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_PP 13.21",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_11.19",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.73",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_13.75",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 4.2",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 4.5",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 5.2",
]

EXPECTED_DIFFICULTY = {"easy": 20, "medium": 18, "hard": 12}


def numeric_answer(value: object) -> str:
    """Convert MatSciBench scalar/LaTeX scientific notation to scorer-safe text."""
    text = str(value).strip().replace("$", "")
    scientific = re.search(
        r"([-+]?\d+(?:\.\d+)?)\s*\\times\s*10\^\{?([-+]?\d+)\}?", text
    )
    if scientific:
        return f"{float(scientific.group(1)) * 10 ** int(scientific.group(2)):.15g}"
    direct = re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text)
    if not direct:
        raise ValueError(f"Non-scalar answer cannot be normalized: {value!r}")
    return text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("parquet", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("benchmark/data/optical_matscibench_50.jsonl")
    )
    args = parser.parse_args()
    rows = {row["qid"]: row for row in pq.read_table(args.parquet).to_pylist()}
    missing = [qid for qid in SELECTED_IDS if qid not in rows]
    if missing:
        raise SystemExit(f"Missing selected questions: {missing}")
    if len(SELECTED_IDS) != 50 or len(set(SELECTED_IDS)) != 50:
        raise SystemExit("Selection must contain exactly 50 unique questions")
    selected = [rows[qid] for qid in SELECTED_IDS]
    invalid = [
        row["qid"]
        for row in selected
        if row.get("number_of_answers") != "single" or row.get("image")
    ]
    if invalid:
        raise SystemExit(f"Questions must be text-only with one answer: {invalid}")
    distribution = Counter(row["difficulty_level"] for row in selected)
    if dict(distribution) != EXPECTED_DIFFICULTY:
        raise SystemExit(f"Unexpected difficulty distribution: {dict(distribution)}")

    source_hash = hashlib.sha256(args.parquet.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row in selected:
            unit = str(row.get("unit") or "").strip()
            answer = numeric_answer(row["answer"])
            output_unit = unit or "dimensionless decimal (not percent)"
            prompt = (
                row["question"].strip()
                + f"\n\nReport the result in {output_unit}. You may use any available tools when they add value, "
                "but do not use an expensive simulation when direct calculation is sufficient. "
                "End with exactly: FINAL: <number> <unit>."
            )
            record = {
                "id": row["qid"],
                "benchmark": "matscibench-optics-50",
                "question": prompt,
                "answer": answer,
                "choices": [],
                "category": f"optical-materials-{row['difficulty_level']}",
                "task_type": "numeric",
                "metadata": {
                    "unit": unit,
                    "difficulty": row["difficulty_level"],
                    "source": row["source"],
                    "original_qid": row.get("original_qid"),
                    "public_dataset": "yakovk1/MatSciBench",
                    "source_sha256": source_hash,
                    "selection_version": "optical-50-v1",
                    "raw_answer": str(row["answer"]),
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{args.output}: 50 questions, {dict(distribution)}")


if __name__ == "__main__":
    main()
