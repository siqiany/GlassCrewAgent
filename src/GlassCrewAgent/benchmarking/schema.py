from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class BenchmarkExample:
    id: str
    benchmark: str
    question: str
    answer: str | None = None
    choices: list[str] = field(default_factory=list)
    category: str = "unknown"
    task_type: str = "free_response"
    metadata: dict[str, Any] = field(default_factory=dict)

    def prompt(self) -> str:
        if self.choices:
            labels = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            rendered = "\n".join(
                f"{labels[i]}. {choice}" for i, choice in enumerate(self.choices)
            )
            return (
                f"{self.question}\n\nOptions:\n{rendered}\n\n"
                "Return the final choice letter and then a concise explanation."
            )
        return self.question

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ModelResponse:
    model_id: str
    example_id: str
    text: str
    latency_seconds: float
    success: bool = True
    error: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
