from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Iterable

from .schema import BenchmarkExample

MASCQA_EVAL_URL = (
    "https://raw.githubusercontent.com/M3RG-IITD/MaScQA/main/mascqa-eval.json"
)
MATTOOLS_PARQUET_API = (
    "https://datasets-server.huggingface.co/parquet?dataset=SiyuLiu%2FMatTools"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "GlassCrewAgent-benchmark/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        destination.write_bytes(response.read())
    return destination


def _split_choices(question: str) -> tuple[str, list[str]]:
    matches = list(re.finditer(r"(?:^|\s)\(([A-D])\)\s*", question))
    if len(matches) < 2:
        return question.strip(), []
    stem = question[: matches[0].start()].strip()
    choices = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(question)
        choices.append(question[match.end() : end].strip())
    return stem, choices


def load_mascqa(path: Path) -> list[BenchmarkExample]:
    """Load the official MaScQA evaluation questions.

    The public eval JSON does not contain answer keys. These examples are therefore
    marked ``requires_judge`` and are excluded from reference-answer accuracy unless
    the user supplies an answer-enriched JSONL file.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    examples: list[BenchmarkExample] = []
    for category, block in data.items():
        for qid, qtype, question in zip(
            block["qids"], block["qstr"], block["questions"], strict=True
        ):
            stem, choices = _split_choices(question)
            examples.append(
                BenchmarkExample(
                    id=qid,
                    benchmark="mascqa",
                    question=stem,
                    choices=choices,
                    category=category,
                    task_type="multiple_choice" if choices else "numeric",
                    metadata={"official_type": qtype, "requires_judge": True},
                )
            )
    return examples


def _pick(record: dict[str, Any], *names: str) -> Any:
    lowered = {str(k).lower(): v for k, v in record.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, ""):
            return value
    return None


def records_to_examples(records: Iterable[dict[str, Any]], benchmark: str) -> list[BenchmarkExample]:
    examples = []
    for index, record in enumerate(records):
        question = _pick(record, "question", "prompt", "query", "instruction")
        answer = _pick(record, "answer", "response", "reference", "output", "solution")
        if question is None:
            continue
        raw_choices = _pick(record, "choices", "options") or []
        if isinstance(raw_choices, str):
            try:
                raw_choices = json.loads(raw_choices)
            except json.JSONDecodeError:
                raw_choices = [item.strip() for item in raw_choices.split("|")]
        examples.append(
            BenchmarkExample(
                id=str(_pick(record, "id", "qid", "task_id") or f"{benchmark}-{index:06d}"),
                benchmark=benchmark,
                question=str(question),
                answer=None if answer is None else str(answer),
                choices=[str(x) for x in raw_choices],
                category=str(_pick(record, "category", "topic", "domain") or "unknown"),
                task_type=str(_pick(record, "task_type", "type") or "free_response"),
                metadata={"source_record": record},
            )
        )
    return examples


def load_json_or_jsonl(path: Path, benchmark: str | None = None) -> list[BenchmarkExample]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        value = json.loads(text)
        records = value if isinstance(value, list) else value.get("data", value.get("records", []))
    return records_to_examples(records, benchmark or path.stem)


def load_csv(path: Path, benchmark: str | None = None) -> list[BenchmarkExample]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return records_to_examples(csv.DictReader(handle), benchmark or path.stem)


def load_parquet(path: Path, benchmark: str | None = None) -> list[BenchmarkExample]:
    import pandas as pd

    records = pd.read_parquet(path).to_dict(orient="records")
    return records_to_examples(records, benchmark or path.stem)


def save_jsonl(examples: Iterable[BenchmarkExample], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for example in examples:
            handle.write(json.dumps(example.to_dict(), ensure_ascii=False) + "\n")


def deterministic_sample(
    examples: list[BenchmarkExample], limit: int | None, seed: int
) -> list[BenchmarkExample]:
    if limit is None or limit >= len(examples):
        return examples
    selected = list(examples)
    random.Random(seed).shuffle(selected)
    return selected[:limit]
