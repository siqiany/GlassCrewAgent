from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Protocol

from .schema import BenchmarkExample, ModelResponse


class ModelAdapter(Protocol):
    model_id: str

    def generate(self, example: BenchmarkExample) -> ModelResponse: ...


@dataclass
class OpenAICompatibleAdapter:
    model_id: str
    model: str
    base_url: str
    api_key_env: str
    temperature: float = 0.0
    max_tokens: int = 1024
    system_prompt: str = (
        "You are being evaluated on materials science. Answer accurately and do not "
        "claim to have used tools or sources that were not provided."
    )

    def generate(self, example: BenchmarkExample) -> ModelResponse:
        from openai import OpenAI

        started = time.perf_counter()
        try:
            client = OpenAI(api_key=os.environ[self.api_key_env], base_url=self.base_url)
            response = client.chat.completions.create(
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": example.prompt()},
                ],
            )
            usage = response.usage
            message = response.choices[0].message
            text = message.content or getattr(message, "reasoning_content", None) or ""
            return ModelResponse(
                model_id=self.model_id,
                example_id=example.id,
                text=text,
                latency_seconds=time.perf_counter() - started,
                input_tokens=getattr(usage, "prompt_tokens", None),
                output_tokens=getattr(usage, "completion_tokens", None),
            )
        except Exception as error:
            return ModelResponse(
                model_id=self.model_id,
                example_id=example.id,
                text="",
                latency_seconds=time.perf_counter() - started,
                success=False,
                error=f"{type(error).__name__}: {error}",
            )


@dataclass
class GlassCrewAdapter:
    model_id: str = "glasscrewagent"

    def generate(self, example: BenchmarkExample) -> ModelResponse:
        started = time.perf_counter()
        try:
            from src.GlassCrewAgent.crew import handle_user_goal

            result = handle_user_goal(example.prompt())
            success = bool(result.get("success"))
            return ModelResponse(
                model_id=self.model_id,
                example_id=example.id,
                text=str(result.get("result", "")),
                latency_seconds=time.perf_counter() - started,
                success=success,
                error=None if success else str(result.get("error", "unknown error")),
            )
        except Exception as error:
            return ModelResponse(
                model_id=self.model_id,
                example_id=example.id,
                text="",
                latency_seconds=time.perf_counter() - started,
                success=False,
                error=f"{type(error).__name__}: {error}",
            )


def adapters_from_config(config: dict) -> list[ModelAdapter]:
    adapters: list[ModelAdapter] = []
    for item in config.get("models", []):
        if not item.get("enabled", True):
            continue
        kind = item.get("kind", "openai_compatible")
        if kind == "glasscrew":
            adapters.append(GlassCrewAdapter(model_id=item.get("id", "glasscrewagent")))
        elif kind == "openai_compatible":
            adapters.append(
                OpenAICompatibleAdapter(
                    model_id=item["id"],
                    model=os.path.expandvars(item["model"]),
                    base_url=os.path.expandvars(item["base_url"]),
                    api_key_env=item["api_key_env"],
                    temperature=float(item.get("temperature", 0)),
                    max_tokens=int(item.get("max_tokens", 1024)),
                    system_prompt=item.get(
                        "system_prompt", OpenAICompatibleAdapter.system_prompt
                    ),
                )
            )
        else:
            raise ValueError(f"Unsupported model adapter kind: {kind}")
    return adapters
