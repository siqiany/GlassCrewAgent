"""Build the frozen 120-question optoelectronic-materials MatSciBench subset."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
TARGET = {"easy": 48, "medium": 42, "hard": 30}
OPTICAL_PROPERTIES = {"Optical", "Electrical", "Magnetic"}
OPTICAL_MATERIALS = {"Semiconductors", "Glasses"}
FULAY = "Electronic_Magnetic_and_Optical_Materials_Fulay"


def load_optical_50_builder():
    path = ROOT / "benchmark/build_optical_50_subset.py"
    spec = importlib.util.spec_from_file_location("optical_50_builder", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def relevance_score(row: dict) -> int:
    """Rank eligible additions without using answers or solution text."""
    score = 0
    if row.get("Properties") == "Optical":
        score += 6
    elif row.get("Properties") == "Electrical":
        score += 4
    elif row.get("Properties") == "Magnetic":
        score += 3
    if row.get("Materials") == "Glasses":
        score += 4
    elif row.get("Materials") == "Semiconductors":
        score += 3
    if row.get("source") == FULAY:
        score += 3
    question = str(row.get("question") or "").lower()
    keywords = (
        "optic", "photon", "refractive", "dielectric", "polariz",
        "band gap", "semiconductor", "conductiv", "resistiv", "magnet",
    )
    score += sum(keyword in question for keyword in keywords)
    return score


def relevant(row: dict) -> bool:
    return (
        row.get("Properties") in OPTICAL_PROPERTIES
        or row.get("Materials") in OPTICAL_MATERIALS
        or row.get("source") == FULAY
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("parquet", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("benchmark/data/optical_matscibench_120.jsonl"),
    )
    args = parser.parse_args()
    old = load_optical_50_builder()
    rows = pq.read_table(args.parquet).to_pylist()
    by_id = {row["qid"]: row for row in rows}
    missing = set(old.SELECTED_IDS) - set(by_id)
    if missing:
        raise SystemExit(f"The source changed; old frozen IDs are missing: {missing}")

    def eligible(row: dict) -> bool:
        if (
            row.get("type") != "NUM"
            or row.get("number_of_answers") != "single"
            or row.get("image")
        ):
            return False
        try:
            old.numeric_answer(row["answer"])
        except (TypeError, ValueError):
            return False
        return True

    selected = [by_id[qid] for qid in old.SELECTED_IDS]
    selected_ids = set(old.SELECTED_IDS)
    for difficulty, target in TARGET.items():
        need = target - sum(
            row["difficulty_level"] == difficulty for row in selected
        )
        candidates = [
            row
            for row in rows
            if row["qid"] not in selected_ids
            and row.get("difficulty_level") == difficulty
            and eligible(row)
            and relevant(row)
        ]
        candidates.sort(
            key=lambda row: (-relevance_score(row), row["source"], row["qid"])
        )
        if len(candidates) < need:
            raise SystemExit(f"Only {len(candidates)} {difficulty} additions for {need}")
        additions = candidates[:need]
        selected.extend(additions)
        selected_ids.update(row["qid"] for row in additions)

    selected.sort(
        key=lambda row: (
            ("easy", "medium", "hard").index(row["difficulty_level"]),
            row["source"],
            row["qid"],
        )
    )
    distribution = Counter(row["difficulty_level"] for row in selected)
    if len(selected) != 120 or len(selected_ids) != 120 or dict(distribution) != TARGET:
        raise SystemExit(f"Invalid frozen selection: {len(selected)}, {distribution}")

    source_hash = hashlib.sha256(args.parquet.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row in selected:
            unit = str(row.get("unit") or "").strip()
            answer = old.numeric_answer(row["answer"])
            output_unit = unit or "dimensionless decimal (not percent)"
            prompt = (
                row["question"].strip()
                + f"\n\nReport the result in {output_unit}. You may use any available "
                "tools when they add value, but do not use an expensive simulation when "
                "direct calculation is sufficient. End with exactly: FINAL: <number> <unit>."
            )
            record = {
                "id": row["qid"],
                "benchmark": "matscibench-optoelectronics-120",
                "question": prompt,
                "answer": answer,
                "choices": [],
                "category": f"optoelectronic-materials-{row['difficulty_level']}",
                "task_type": "numeric",
                "metadata": {
                    "unit": unit,
                    "difficulty": row["difficulty_level"],
                    "source": row["source"],
                    "original_qid": row.get("original_qid"),
                    "primary_category": row.get("primary_category"),
                    "properties": row.get("Properties"),
                    "materials": row.get("Materials"),
                    "public_dataset": "MatSciBench/MatSciBench",
                    "source_sha256": source_hash,
                    "selection_version": "optoelectronics-120-v1",
                    "raw_answer": str(row["answer"]),
                    "in_optical_50_core": row["qid"] in old.SELECTED_IDS,
                    "relevance_score": relevance_score(row),
                },
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{args.output}: 120 questions, {dict(distribution)}, sha256={source_hash}")


if __name__ == "__main__":
    main()
