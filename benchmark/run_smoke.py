"""Offline end-to-end check for the benchmark pipeline (no API calls)."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.GlassCrewAgent.benchmarking.datasets import load_json_or_jsonl
from src.GlassCrewAgent.benchmarking.reporting import write_summary
from src.GlassCrewAgent.benchmarking.runner import run_benchmark
from src.GlassCrewAgent.benchmarking.schema import BenchmarkExample, ModelResponse


class OfflineBaseline:
    model_id = "offline-baseline"

    def generate(self, example: BenchmarkExample) -> ModelResponse:
        # Deliberately simple baseline used only to verify plumbing, never for publication.
        answer = "A" if example.choices else "0"
        return ModelResponse(self.model_id, example.id, answer, 0.0)


def main() -> None:
    root = ROOT
    examples = load_json_or_jsonl(root / "benchmark/data/smoke.jsonl", "smoke")
    run_dir = run_benchmark(examples, [OfflineBaseline()], root / "benchmark_results/smoke")
    write_summary(run_dir)
    print(run_dir)


if __name__ == "__main__":
    main()
