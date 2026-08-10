from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .schema import BenchmarkExample, ModelResponse


def normalize(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w.\-+%]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def extract_choice(text: str) -> str | None:
    stripped = text.strip().upper()
    if stripped in {"A", "B", "C", "D"}:
        return stripped
    patterns = [
        r"(?:final answer|answer|choice|option|答案|选项)\s*[:：]?\s*\(?([A-D])\)?",
        r"^\s*\(?([A-D])\)?(?:[.、:]|\s)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1).upper()
    return None


def token_f1(prediction: str, reference: str) -> float:
    pred = normalize(prediction).split()
    gold = normalize(reference).split()
    if not pred or not gold:
        return float(pred == gold)
    overlap = sum((Counter(pred) & Counter(gold)).values())
    if overlap == 0:
        return 0.0
    precision = overlap / len(pred)
    recall = overlap / len(gold)
    return 2 * precision * recall / (precision + recall)


def numeric_value(text: str) -> float | None:
    superscripts = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")

    def parse(fragment: str) -> float | None:
        # Accept common model output such as ``\(1.03 \times 10^{29}\)`` and
        # ``1.04×10⁻⁵`` in addition to ordinary E notation.
        scientific = re.search(
            r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))\s*"
            r"(?:\\times|\\cdot|×)\s*10\s*(?:\^\s*)?"
            r"(?:\{\s*([-+]?\d+)\s*\}|([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)|([-+]?\d+))",
            fragment,
        )
        if scientific:
            exponent = next(
                value for value in scientific.groups()[1:] if value is not None
            ).translate(superscripts)
            return float(scientific.group(1)) * 10 ** int(exponent)
        ordinary = re.search(
            r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", fragment
        )
        return float(ordinary.group()) if ordinary else None

    final = re.findall(r"FINAL\s*[:：]\s*(.+)", text, flags=re.IGNORECASE)
    if final:
        return parse(final[-1])
    return parse(text)


def score_response(example: BenchmarkExample, response: ModelResponse) -> dict[str, Any]:
    row: dict[str, Any] = {
        **response.to_dict(),
        "benchmark": example.benchmark,
        "category": example.category,
        "task_type": example.task_type,
        "has_reference": example.answer is not None,
        "exact_match": None,
        "token_f1": None,
        "choice_correct": None,
        "numeric_relative_error": None,
        "score": None,
    }
    if not response.success or example.answer is None:
        return row
    prediction, reference = response.text, example.answer
    row["exact_match"] = float(normalize(prediction) == normalize(reference))
    row["token_f1"] = token_f1(prediction, reference)
    if example.choices or example.task_type == "multiple_choice":
        gold = extract_choice(reference) or normalize(reference)[:1].upper()
        pred = extract_choice(prediction)
        row["choice_correct"] = float(pred == gold)
        row["score"] = row["choice_correct"]
    elif example.task_type == "numeric":
        pred_value, gold_value = numeric_value(prediction), numeric_value(reference)
        if pred_value is not None and gold_value is not None:
            denominator = max(abs(gold_value), 1e-12)
            error = abs(pred_value - gold_value) / denominator
            row["numeric_relative_error"] = error
            row["score"] = max(0.0, 1.0 - min(error, 1.0))
        else:
            row["score"] = 0.0
    else:
        row["score"] = row["token_f1"]
    return row
