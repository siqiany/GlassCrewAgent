# Optical Materials 50-Question Benchmark

This is a frozen, text-only subset of the public MatSciBench test split for
evaluating the GlassCrewAgent optical-materials workflow.

## Composition

- 50 unique, single-numeric-answer questions
- Difficulty: 20 easy, 18 medium, 12 hard
- Sources: 32 Shackelford questions and 18 Fulay questions
- Coverage: photons and wavelength, refraction and reflection, optical fibres,
  absorption/transmission, dielectric response, semiconductor carriers and band
  gaps, LEDs/photodiodes, and supporting electrical properties
- Agent tools remain enabled; prompts ask the agent to avoid expensive simulation
  when a direct calculation is sufficient

## Files

- Dataset: `benchmark/data/optical_matscibench_50.jsonl`
- Reproducible builder: `benchmark/build_optical_50_subset.py`
- Public source: `yakovk1/MatSciBench`

Each row contains the question, normalized numeric reference answer, reference
unit, difficulty, original source ID, public-dataset name, source-file SHA-256,
and the unmodified reference answer in `metadata.raw_answer`.

## Run

```bash
conda run -n GlassCrewAgent python -m src.GlassCrewAgent.benchmarking.cli run \
  --dataset benchmark/data/optical_matscibench_50.jsonl \
  --benchmark matscibench-optics-50 \
  --models benchmark/config/glasscrew_only.yaml \
  --output benchmark_results/optical-50-agent
```

This is a focused functional benchmark, not an official MatSciBench leaderboard.
For a defensible comparison, use the same frozen JSONL, prompt, scoring tolerance,
and repetition count for every system.

## Reusable no-tools LLM baseline

The baseline script accepts any provider exposing an OpenAI-compatible
chat-completions API. For direct execution, open
`benchmark/run_llm_baseline.py`, fill in the `BASELINE_CONFIG` block at the top,
and run:

```bash
conda run -n GlassCrewAgent python benchmark/run_llm_baseline.py
```

Do not commit the script after inserting a real API key. Command-line arguments
remain available and override the non-secret configuration fields:

```bash
conda run -n GlassCrewAgent python benchmark/run_llm_baseline.py \
  --model YOUR_MODEL_ID \
  --base-url https://YOUR_PROVIDER/v1 \
  --api-key-env YOUR_API_KEY_ENV \
  --model-id YOUR_LABEL \
  --max-tokens 8192
```

Keep `--temperature`, `--max-tokens`, the dataset, and the number of repeats
fixed when comparing models. The baseline deliberately has no GlassCrewAgent
tools.
