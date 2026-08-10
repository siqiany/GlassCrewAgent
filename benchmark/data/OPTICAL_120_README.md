# Frozen optoelectronic-materials benchmark (120 questions)

This is a text-only, single-numeric-answer subset of the public
`MatSciBench/MatSciBench` test split.

- Dataset: `optical_matscibench_120.jsonl`
- Benchmark ID: `matscibench-optoelectronics-120`
- Size: 120 (`easy=48`, `medium=42`, `hard=30`)
- Core continuity: all 50 questions from `optical_matscibench_50.jsonl`
- Added scope: optical, electrical and magnetic properties; semiconductor and
  glass materials; and eligible questions from *Electronic, Magnetic and
  Optical Materials* (Fulay).
- Exclusions: image-dependent questions, multiple-answer questions, formulas,
  and answers that cannot be normalized to one numeric scalar.

Rebuild from the frozen source parquet:

```bash
conda run -n GlassCrewAgent python benchmark/build_optical_120_subset.py \
  benchmark/data/raw/matscibench/test-0000.parquet
```

Every row preserves the public source, original answer, source SHA-256,
difficulty, category fields, selection version, and whether it belongs to the
original 50-question core.
