"""Run a reproducible latent-dimension ablation for the constrained CVAE."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import torch

try:
    from model.dataprocess import DEFAULT_CACHE, load_cache
    from model.sciGlass_vaeTrainer import run_experiment
except ModuleNotFoundError:
    from dataprocess import DEFAULT_CACHE, load_cache
    from sciGlass_vaeTrainer import run_experiment


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "output" / "cvae_latent_ablation"
LATENT_DIMS = [2, 4, 6, 10]
SEEDS = [11, 22, 33, 44, 55]


def main():
    c_raw, x_raw, condition_names, output_names = load_cache(DEFAULT_CACHE)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    all_rows = []
    for latent_dim in LATENT_DIMS:
        config_dir = OUTPUT_ROOT / f"latent_{latent_dim}"
        config_dir.mkdir(parents=True, exist_ok=True)
        for seed in SEEDS:
            summary_path = config_dir / f"seed_{seed}" / "summary.json"
            if summary_path.exists():
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
                print(f"Skipping completed latent_dim={latent_dim}, seed={seed}")
            else:
                args = SimpleNamespace(
                    cache=DEFAULT_CACHE, output_dir=config_dir, epochs=50,
                    batch_size=32, latent_dim=latent_dim, lr=1e-4, patience=10,
                    split_seed=2026, beta_start=0.01, beta_end=0.10,
                    composition_weight=50.0,
                )
                print(f"Starting latent_dim={latent_dim}, seed={seed}")
                summary, _ = run_experiment(
                    args, seed, c_raw, x_raw, condition_names, output_names, device
                )
            summary["latent_dim"] = latent_dim
            all_rows.append(summary)
            pd.DataFrame(all_rows).to_csv(OUTPUT_ROOT / "ablation_progress.csv", index=False)
    results = pd.DataFrame(all_rows).sort_values(["latent_dim", "seed"])
    results.to_csv(OUTPUT_ROOT / "ablation_results.csv", index=False)
    aggregate = results.groupby("latent_dim").agg(
        n_seeds=("seed", "count"),
        validation_loss_mean=("best_validation_loss", "mean"),
        validation_loss_sd=("best_validation_loss", "std"),
        tg_rmse_mean=("test_tg_rmse", "mean"), tg_rmse_sd=("test_tg_rmse", "std"),
        tg_r2_mean=("test_tg_r2", "mean"), tg_r2_sd=("test_tg_r2", "std"),
        composition_mae_mean=("test_composition_mae", "mean"),
        composition_mae_sd=("test_composition_mae", "std"),
        composition_r2_mean=("test_composition_variance_weighted_r2", "mean"),
        composition_r2_sd=("test_composition_variance_weighted_r2", "std"),
    ).reset_index()
    aggregate.to_csv(OUTPUT_ROOT / "ablation_mean_sd.csv", index=False)
    print("\nAblation summary:\n", aggregate.to_string(index=False))


if __name__ == "__main__":
    main()
