import json
from collections import Counter
from pathlib import Path

import pytest

from src.GlassCrewAgent.benchmarking.datasets import (
    deterministic_sample,
    load_json_or_jsonl,
)
from src.GlassCrewAgent.benchmarking.reporting import summarize
from src.GlassCrewAgent.benchmarking.schema import BenchmarkExample, ModelResponse
from src.GlassCrewAgent.benchmarking.scoring import (
    extract_choice,
    numeric_value,
    score_response,
)


def test_numeric_value_accepts_latex_and_unicode_scientific_notation():
    assert numeric_value(r"FINAL: \(1.034 \times 10^{29}\) m\(^{-3}\)") == pytest.approx(
        1.034e29
    )
    assert numeric_value("FINAL: 1.04×10⁻⁵ at%") == pytest.approx(1.04e-5)


def test_choice_scoring():
    example = BenchmarkExample(
        id="q1",
        benchmark="test",
        question="question",
        answer="B",
        choices=["one", "two", "three", "four"],
        task_type="multiple_choice",
    )
    response = ModelResponse("model", "q1", "Answer: B. explanation", 0.1)
    row = score_response(example, response)
    assert extract_choice(response.text) == "B"
    assert row["score"] == 1.0


def test_numeric_scoring():
    example = BenchmarkExample("q2", "test", "value", "2.0", task_type="numeric")
    row = score_response(example, ModelResponse("model", "q2", "2.1", 0.1))
    assert abs(row["numeric_relative_error"] - 0.05) < 1e-9
    assert abs(row["score"] - 0.95) < 1e-9


def test_reference_free_examples_are_not_scored():
    example = BenchmarkExample("q3", "mascqa", "question")
    row = score_response(example, ModelResponse("model", "q3", "answer", 0.1))
    assert row["score"] is None
    assert row["has_reference"] is False


def test_jsonl_loading_and_sampling(tmp_path: Path):
    path = tmp_path / "data.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"id": str(i), "question": f"q{i}", "answer": "a"})
            for i in range(10)
        ),
        encoding="utf-8",
    )
    examples = load_json_or_jsonl(path, "unit")
    first = deterministic_sample(examples, 3, 7)
    second = deterministic_sample(examples, 3, 7)
    assert [x.id for x in first] == [x.id for x in second]


def test_summary_separates_coverage_from_accuracy():
    rows = [
        {
            "model_id": "m",
            "benchmark": "b",
            "success": True,
            "score": 1.0,
            "exact_match": 1.0,
            "token_f1": 1.0,
            "choice_correct": 1.0,
            "latency_seconds": 1.0,
            "input_tokens": 10,
            "output_tokens": 5,
        },
        {
            "model_id": "m",
            "benchmark": "b",
            "success": True,
            "score": None,
            "exact_match": None,
            "token_f1": None,
            "choice_correct": None,
            "latency_seconds": 2.0,
            "input_tokens": None,
            "output_tokens": None,
        },
    ]
    result = summarize(rows)[0]
    assert result["score"] == 1.0
    assert result["coverage"] == 0.5


def test_frozen_optical_120_dataset_is_complete_and_parseable():
    path = Path("benchmark/data/optical_matscibench_120.jsonl")
    if not path.exists():
        pytest.skip("Generate the frozen 120-question dataset first")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 120
    assert len({row["id"] for row in rows}) == 120
    assert sum(row["metadata"]["in_optical_50_core"] for row in rows) == 50
    assert {row["benchmark"] for row in rows} == {
        "matscibench-optoelectronics-120"
    }
    assert all(numeric_value(row["answer"]) is not None for row in rows)
    difficulties = Counter(row["metadata"]["difficulty"] for row in rows)
    assert difficulties == {"easy": 48, "medium": 42, "hard": 30}
