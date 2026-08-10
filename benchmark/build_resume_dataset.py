"""Create a benchmark subset containing IDs not completed in a saved run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--last",
        action="append",
        default=[],
        help="Incomplete example ID to move to the end; may be repeated.",
    )
    args = parser.parse_args()
    completed = {
        (row["example_id"], row.get("repeat", 0)) for row in read_jsonl(args.results)
    }
    if any(repeat != 0 for _, repeat in completed):
        raise SystemExit("This utility currently supports repeats=1 only")
    rows = [row for row in read_jsonl(args.dataset) if (row["id"], 0) not in completed]
    by_id = {row["id"]: row for row in rows}
    unknown = set(args.last) - set(by_id)
    if unknown:
        raise SystemExit(f"--last IDs are not incomplete: {sorted(unknown)}")
    rows = [row for row in rows if row["id"] not in args.last]
    rows.extend(by_id[qid] for qid in args.last)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    print(f"{args.output}: {len(rows)} incomplete questions")


if __name__ == "__main__":
    main()
