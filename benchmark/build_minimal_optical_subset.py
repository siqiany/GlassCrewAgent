"""Freeze a 10-question optical subset from the public MatSciBench test split."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

SELECTED_IDS = [
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.3",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.7",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_Example 14.8",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.19",
    "Fundamentals_of_Materials_Instructors_Example 19.13",
    "Fundamentals_of_Materials_Instructors_Example 19.16",
    "Materials_Science_and_Engineering_An_Introduction_Callister_Example 21.1",
    "The_Science_And_Engineering_of_Materials_Askeland_Problem 21-18",
    "The_Science_And_Engineering_of_Materials_Askeland_Example 21-4",
    "Introduction_to_Materials_Science_for_Engineers_Shackelford_14.9",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("parquet", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("benchmark/data/minimal_optical_matscibench.jsonl")
    )
    args = parser.parse_args()
    rows = {row["qid"]: row for row in pq.read_table(args.parquet).to_pylist()}
    missing = [qid for qid in SELECTED_IDS if qid not in rows]
    if missing:
        raise SystemExit(f"Missing selected questions: {missing}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for qid in SELECTED_IDS:
            row = rows[qid]
            prompt = (
                row["question"].strip()
                + "\n\nGive a concise calculation. End with exactly: FINAL: <number> <unit>."
            )
            record = {
                "id": qid,
                "benchmark": "matscibench-optics-minimal-v1",
                "question": prompt,
                "answer": str(row["answer"]),
                "choices": [],
                "category": "optical-materials",
                "task_type": "numeric",
                "metadata": {
                    "unit": row.get("unit") or "",
                    "difficulty": row.get("difficulty_level"),
                    "source": row.get("source"),
                    "original_qid": row.get("original_qid"),
                    "public_dataset": "yakovk1/MatSciBench",
                    "source_sha256": hashlib.sha256(args.parquet.read_bytes()).hexdigest(),
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(args.output)


if __name__ == "__main__":
    main()
