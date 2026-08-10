"""Freeze the medium/hard text-only optical subset used by benchmark v2."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

SELECTED_IDS = [
    # Medium
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.3",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.15",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 3.12",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 7.7",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 9.4",
    "Fundamentals_of_Materials_Instructors_Example 19.18",
    # Hard
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 8.6",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 13.15",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_11.19",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 4.2",
    "Electronic_Magnetic_and_Optical_Materials_Fulay_Example 4.5",
    "Fundamentals_of_Materials_Instructors_Example 12.33",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("parquet", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("benchmark/data/optical_matscibench_v2.jsonl")
    )
    args = parser.parse_args()
    rows = {row["qid"]: row for row in pq.read_table(args.parquet).to_pylist()}
    missing = [qid for qid in SELECTED_IDS if qid not in rows]
    if missing:
        raise SystemExit(f"Missing selected questions: {missing}")
    source_hash = hashlib.sha256(args.parquet.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for qid in SELECTED_IDS:
            row = rows[qid]
            unit = str(row.get("unit") or "").strip()
            output_unit = unit if unit else "dimensionless decimal (not percent)"
            prompt = (
                row["question"].strip()
                + f"\n\nReport the result in {output_unit}. You may use any available tools when they add value, "
                "but do not use an expensive simulation when direct calculation is sufficient. "
                "End with exactly: FINAL: <number> <unit>."
            )
            record = {
                "id": qid,
                "benchmark": "matscibench-optics-v2",
                "question": prompt,
                "answer": str(row["answer"]),
                "choices": [],
                "category": f"optical-materials-{row['difficulty_level']}",
                "task_type": "numeric",
                "metadata": {
                    "unit": unit,
                    "difficulty": row.get("difficulty_level"),
                    "source": row.get("source"),
                    "original_qid": row.get("original_qid"),
                    "public_dataset": "yakovk1/MatSciBench",
                    "source_sha256": source_hash,
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(args.output)


if __name__ == "__main__":
    main()
