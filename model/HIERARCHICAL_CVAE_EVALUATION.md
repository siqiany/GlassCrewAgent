# Hierarchical compound CVAE: evaluation and paper figures

This workflow evaluates only the current hierarchical compound CVAE. It does
not load or compare against the historical elemental/Tg CVAE.

## Recommended paper run

Run from the repository root in WSL:

```bash
MPLCONFIGDIR=/tmp/mplconfig conda run -n GlassCrewAgent \
  python model/evaluate_hierarchical_cvae.py \
  --forward-backend glassnet \
  --targets-per-model 64 \
  --draws-per-target 8 \
  --bootstrap 1000

MPLCONFIGDIR=/tmp/mplconfig conda run -n GlassCrewAgent \
  python model/plot_hierarchical_cvae_evaluation.py
```

GlassNet is executed through the dependency-isolated `GlassForward`
environment. Its predictions are public-model screening estimates, not
experimental validation. VITRIFY probabilities are retained when the optional
VITRIFY asset is available.

## Development smoke run

The local forward model uses only the shared training partition and is suitable
for testing the pipeline. Do not describe it as independent validation.

```bash
MPLCONFIGDIR=/tmp/mplconfig conda run -n GlassCrewAgent \
  python model/evaluate_hierarchical_cvae.py \
  --forward-backend local \
  --targets-per-model 16 \
  --draws-per-target 4 \
  --interpolation-targets 8 \
  --interpolation-steps 11 \
  --bootstrap 200
```

## Statistical design

- The train/validation/test partition is the existing shared
  composition-group split. Identical composition groups cannot cross from the
  training partition into the test partition.
- Reconstruction confidence intervals use sample-level non-parametric
  bootstrap resampling.
- Conditional-generation confidence intervals resample complete target
  clusters so that multiple latent draws for one target are not treated as
  independent test cases.
- The component-presence threshold is 0.5 mol% by default.
- Exact novelty is tested against the training partition at a numerical
  resolution of `1e-4` mole fraction. The main figure uses a stricter criterion:
  exact Manhattan nearest-neighbour search in the full 112-component simplex
  and a novelty threshold of L1 > 0.10. Display-level uniqueness uses 0.2 mol%
  quantisation, matching the deployed generator's deduplication rule.
- Applicability distance is computed in the training-fitted standardized PCA
  space. The 95th percentile of training nearest-neighbour distance defines the
  in-domain screen.
- The current checkpoints contain one training seed. Bootstrap intervals
  quantify finite-test-set uncertainty; they do not replace multi-seed
  retraining. A paper claiming optimisation stability should train at least
  five complete seeds with the same fixed split.

## Five-seed reproducibility run

The reproducibility runner keeps the global composition-group split fixed and
stores every complete training seed in an isolated, resumable directory:

```bash
conda run -n GlassCrewAgent \
  python model/run_hierarchical_cvae_multiseed.py \
  --seeds 11 22 33 44 55
```

Use `--dry-run` for configuration validation or a short smoke run such as
`--models unified --seeds 11 --epochs 2`. Completed seeds are reused unless
`--force` is supplied. Individual completed models are also reused, and
transient child-process failures are retried twice by default. The output directory contains one folder per seed,
`source_multiseed_runs.csv`, `source_multiseed_summary.csv`, `run_status.csv`
and `multiseed_audit.json`. The 95% intervals in the summary are Student-t
intervals across independent complete training runs, not across individual
test recipes. Full conditional evaluation with GlassNet should be run after
these checkpoints pass reconstruction stability screening.

## Source Data outputs

`output/hierarchical_cvae_evaluation/` contains:

- `source_reconstruction_samples.csv`: one row per held-out recipe;
- `source_reconstruction_summary.csv`: estimates and 95% bootstrap intervals;
- `source_unified_chemistry_subgroups.csv`: chemistry-resolved unified-model metrics;
- `source_conditional_generation_samples.csv`: one row per target and latent draw;
- `source_conditional_targets.csv`: target-cluster metrics;
- `source_conditional_summary.csv`: target-bootstrap summaries;
- `source_latent_interpolation.csv`: fixed-condition latent paths;
- `source_training_history.csv`: tidy training and validation curves;
- `evaluation_audit.json`: split, backend, seed, thresholds and limitations.

## Figure bundle

`figures/hierarchical_cvae/` contains editable SVG and PDF, 600 dpi TIFF, PNG
previews, figure legends and a machine-readable QA report.

- Figure 1: convergence, held-out reconstruction and chemistry subgroups;
- Figure 2: three-property conditional fidelity, validity, uniqueness, novelty,
  applicability-domain coverage and the fidelity-diversity landscape;
- Figure 3: latent continuity, path smoothness and domain-aware screening.

The figures are fixed at 183 mm double-column width, use 5–7 pt body text and
8 pt lowercase panel labels, retain editable text in SVG/PDF, and use a
colour-blind-accessible palette.

## Regression tests

```bash
conda run -n GlassCrewAgent \
  python -m pytest tests/test_hierarchical_cvae_evaluation.py -v
```

The tests verify metric identities, mixed-chemistry labelling, common
vocabulary, normalized recipes, held-out sample identity and zero overlap
between training and test composition groups.
