"""Run the frozen benchmark against any OpenAI-compatible chat-completions API.

For the simplest workflow, edit ``BASELINE_CONFIG`` below and then run:

    conda run -n GlassCrewAgent python benchmark/run_llm_baseline.py

Do not commit this file after inserting a real API key.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.GlassCrewAgent.benchmarking.cli import load_examples
from src.GlassCrewAgent.benchmarking.datasets import deterministic_sample
from src.GlassCrewAgent.benchmarking.models import OpenAICompatibleAdapter
from src.GlassCrewAgent.benchmarking.reporting import plot_summary, write_summary
from src.GlassCrewAgent.benchmarking.runner import run_benchmark


# ============================================================================
# 用户配置区：填写以下内容后，可直接运行本脚本
# ============================================================================
BASELINE_CONFIG = {
    # API 所使用的模型名称，例如 deepseek-chat、qwen-plus、gpt-4.1-mini。
    "model": "chatgpt-5-4",

    # OpenAI 兼容接口地址，通常以 /v1 结尾。
    "base_url": "https://ai-pixel.online/v1",

    # 在这里填入 API 密钥。请勿把含有真实密钥的脚本提交到 Git。
    # 如果保持占位符不变，脚本会改为读取下面 api_key_env 指定的环境变量。
    "api_key": "PASTE_YOUR_API_KEY_HERE",
    "api_key_env": "OPENAI_API_KEY",

    # 结果表中显示的名称，可以自由填写。
    "model_id": "chatgpt-5-4",

    # 测试数据及输出目录。
    "dataset": "benchmark/data/optical_matscibench_50.jsonl",
    "benchmark": "matscibench-optics-50",
    "output": "benchmark_results/optical-50-chatgpt-5-4",

    # 为公平比较，建议不同模型保持以下参数一致。
    "temperature": 0.0,
    "max_tokens": 8192,
    "seed": 42,
    "repeats": 1,

    # None 表示运行全部题目；可改成 1 或 5 进行快速预检。
    "limit": None,

    "system_prompt": (
        "You are being evaluated on materials science. Solve the problem "
        "accurately. You have no external tools, so do not claim to use any. "
        "Follow the requested FINAL answer format exactly."
    ),
}


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(
        description="Run a configurable no-tools LLM baseline."
    )
    command.add_argument(
        "--dataset",
        type=Path,
        default=Path(BASELINE_CONFIG["dataset"]),
    )
    command.add_argument("--benchmark", default=BASELINE_CONFIG["benchmark"])
    command.add_argument(
        "--model", default=BASELINE_CONFIG["model"], help="Provider model name or ID"
    )
    command.add_argument(
        "--base-url",
        default=BASELINE_CONFIG["base_url"],
        help="OpenAI-compatible API root",
    )
    command.add_argument("--api-key-env", default=BASELINE_CONFIG["api_key_env"])
    command.add_argument("--model-id", default=BASELINE_CONFIG["model_id"])
    command.add_argument(
        "--temperature", type=float, default=BASELINE_CONFIG["temperature"]
    )
    command.add_argument("--max-tokens", type=int, default=BASELINE_CONFIG["max_tokens"])
    command.add_argument(
        "--system-prompt",
        default=BASELINE_CONFIG["system_prompt"],
    )
    command.add_argument(
        "--output", type=Path, default=Path(BASELINE_CONFIG["output"])
    )
    command.add_argument("--limit", type=int, default=BASELINE_CONFIG["limit"])
    command.add_argument("--seed", type=int, default=BASELINE_CONFIG["seed"])
    command.add_argument("--repeats", type=int, default=BASELINE_CONFIG["repeats"])
    return command


def main() -> None:
    load_dotenv()
    args = parser().parse_args()
    inline_key = str(BASELINE_CONFIG.get("api_key", "")).strip()
    if inline_key and inline_key != "PASTE_YOUR_API_KEY_HERE":
        os.environ[args.api_key_env] = inline_key
    if not os.getenv(args.api_key_env):
        raise SystemExit(
            "Missing API credential: fill BASELINE_CONFIG['api_key'] in this "
            f"script or set environment variable {args.api_key_env}."
        )

    examples = deterministic_sample(
        load_examples(args.dataset, args.benchmark), args.limit, args.seed
    )
    adapter = OpenAICompatibleAdapter(
        model_id=args.model_id or f"{args.model}-no-tools",
        model=args.model,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        system_prompt=args.system_prompt,
    )
    run_dir = run_benchmark(
        examples,
        [adapter],
        args.output,
        seed=args.seed,
        repeats=args.repeats,
    )
    write_summary(run_dir)
    plot_summary(run_dir)
    print(run_dir)


if __name__ == "__main__":
    main()
