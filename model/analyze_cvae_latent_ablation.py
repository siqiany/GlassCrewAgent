"""Complete and plot the constrained-CVAE latent-dimension ablation."""

from __future__ import annotations

from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.metrics import r2_score

try:
    from model.dataprocess import load_cache
    from model.sciGlass_vaeTrainer import CVAE
except ModuleNotFoundError:
    from dataprocess import load_cache
    from sciGlass_vaeTrainer import CVAE


plt.rcParams['font.family'] = 'sans-serif'
plt.rcParams['font.sans-serif'] = ['Arial', 'DejaVu Sans', 'Liberation Sans']
plt.rcParams['svg.fonttype'] = 'none'
plt.rcParams['pdf.fonttype'] = 42
plt.rcParams.update({'svg.fonttype': 'none', 'pdf.fonttype': 42})
plt.rcParams["font.size"] = 8
plt.rcParams["axes.linewidth"] = 0.8
plt.rcParams["axes.spines.top"] = False
plt.rcParams["axes.spines.right"] = False
plt.rcParams["legend.frameon"] = False

BLUE = "#0F4D92"
RED = "#B64342"
TEAL = "#42949E"
VIOLET = "#9A4D8E"
GREY = "#767676"
LIGHT_GREY = "#CFCECE"

ROOT = Path(__file__).resolve().parents[1]
ABLATION_DIR = ROOT / "output" / "cvae_latent_ablation"
FORWARD_DIR = ROOT / "output" / "cvae_conditional_generation"
FIG_DIR = ROOT / "figures" / "cvae"
SOURCE_DIR = FIG_DIR / "source_data"
LATENT_DIMS = [2, 4, 6, 10]
N_DRAWS = 5
ACTIVE_THRESHOLD = 0.01


def panel_label(ax, label):
    ax.text(-0.14, 1.05, label, transform=ax.transAxes, fontsize=10,
            fontweight="bold", ha="left", va="bottom")


def save_figure(fig, stem):
    fig.savefig(FIG_DIR / f"{stem}.svg", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.pdf", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.tiff", dpi=600, bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}_preview.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def errorbar_panel(ax, summary, mean_col, sd_col, ylabel, title, label):
    x = summary["latent_dim"].to_numpy()
    y = summary[mean_col].to_numpy()
    sd = summary[sd_col].to_numpy()
    ax.errorbar(x, y, yerr=sd, color=BLUE, marker="o", ms=5, lw=1.5, capsize=3)
    best = np.argmin(y)
    ax.scatter(x[best], y[best], s=55, facecolor="none", edgecolor=RED, lw=1.4, zorder=4)
    ax.set_xticks(x)
    ax.set(xlabel="Latent dimensions", ylabel=ylabel, title=title)
    ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    panel_label(ax, label)


def evaluate_generation_and_activity(c_raw, x_raw):
    surrogate = joblib.load(FORWARD_DIR / "forward_surrogate.joblib")
    rows = []
    for latent_dim in LATENT_DIMS:
        for run_dir in sorted((ABLATION_DIR / f"latent_{latent_dim}").glob("seed_*")):
            seed = int(run_dir.name.split("_")[-1])
            checkpoint = torch.load(run_dir / "model.pt", map_location="cpu", weights_only=True)
            split = np.load(run_dir / "split_indices.npz")
            idx = split["test"]
            c_scaler = joblib.load(run_dir / "condition_scaler.joblib")
            x_scaler = joblib.load(run_dir / "output_scaler.joblib")
            c = c_scaler.transform(c_raw[idx]).astype(np.float32)
            x = x_raw[idx].astype(np.float32).copy()
            x[:, -1] = (x[:, -1] - x_scaler["tg_mean"]) / x_scaler["tg_scale"]
            model = CVAE(checkpoint["cond_dim"], checkpoint["output_dim"], checkpoint["latent_dim"])
            model.load_state_dict(checkpoint["state_dict"])
            model.eval()
            with torch.no_grad():
                xt, ct = torch.from_numpy(x), torch.from_numpy(c)
                mu, logvar = model.encode(xt, ct)
                kl = -0.5 * (1 + logvar - mu.square() - logvar.exp())
                active = int((kl.mean(dim=0) > ACTIVE_THRESHOLD).sum().item())
                generator = torch.Generator().manual_seed(20000 + seed + latent_dim)
                z = torch.randn(len(c) * N_DRAWS, latent_dim, generator=generator)
                generated = model.decode(z, torch.from_numpy(np.repeat(c, N_DRAWS, axis=0)))[:, :-1].numpy()
            achieved = surrogate.predict(generated).reshape(len(c), N_DRAWS, 3).mean(axis=1)
            r2_values = [r2_score(c_raw[idx, i], achieved[:, i]) for i in range(3)]
            rows.append({
                "latent_dim": latent_dim, "seed": seed, "active_dimensions": active,
                "active_fraction": active / latent_dim,
                "ri_r2": r2_values[0], "abbe_r2": r2_values[1], "dispersion_r2": r2_values[2],
                "mean_condition_r2": float(np.mean(r2_values)),
                "negative_fraction": float(np.mean(generated < 0)),
                "mean_sum_error": float(np.mean(np.abs(generated.sum(axis=1) - 1))),
                "within_target_diversity": float(
                    generated.reshape(len(c), N_DRAWS, -1).std(axis=1).mean()
                ),
            })
    return pd.DataFrame(rows)


def main():
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    c_raw, x_raw, _, _ = load_cache()
    results = pd.read_csv(ABLATION_DIR / "ablation_results.csv")
    summary = pd.read_csv(ABLATION_DIR / "ablation_mean_sd.csv")
    diagnostics = evaluate_generation_and_activity(c_raw, x_raw)
    diagnostics.to_csv(ABLATION_DIR / "generation_and_activity.csv", index=False)
    diagnostics.to_csv(SOURCE_DIR / "latent_ablation_generation_activity.csv", index=False)
    results.to_csv(SOURCE_DIR / "latent_ablation_test_metrics.csv", index=False)

    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    errorbar_panel(axes[0, 0], summary, "validation_loss_mean", "validation_loss_sd",
                   "Best validation loss", "Model selection", "a")
    errorbar_panel(axes[0, 1], summary, "tg_rmse_mean", "tg_rmse_sd",
                   "Tg RMSE (K)", "Held-out Tg prediction", "b")
    errorbar_panel(axes[1, 0], summary, "composition_mae_mean", "composition_mae_sd",
                   "Composition MAE", "Held-out composition error", "c")

    ax = axes[1, 1]
    colors = [BLUE, TEAL, VIOLET]
    for metric, display, color in zip(
        ["ri_r2", "abbe_r2", "dispersion_r2"],
        ["Refractive index", "Abbe number", "Mean dispersion"], colors,
    ):
        grouped = diagnostics.groupby("latent_dim")[metric].agg(["mean", "std"]).reindex(LATENT_DIMS)
        ax.errorbar(LATENT_DIMS, grouped["mean"], yerr=grouped["std"], marker="o",
                    ms=4, lw=1.3, capsize=2.5, color=color, label=display)
    ax.set_xticks(LATENT_DIMS)
    ax.set(xlabel="Latent dimensions", ylabel=r"Conditional fidelity $R^2$",
           title="Generated-condition fidelity")
    ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    ax.legend(fontsize=6.5)
    panel_label(ax, "d")
    fig.suptitle("Latent-dimension ablation of the physics-constrained CVAE", fontsize=10, y=0.995)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_latent_dimension_ablation")

    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.0))
    ax = axes[0]
    for latent_dim in LATENT_DIMS:
        vals = diagnostics.loc[diagnostics.latent_dim == latent_dim, "active_dimensions"]
        ax.scatter(np.full(len(vals), latent_dim), vals, color=TEAL, s=20, alpha=0.8)
    grouped = diagnostics.groupby("latent_dim")["active_dimensions"].agg(["mean", "std"])
    ax.errorbar(LATENT_DIMS, grouped["mean"], yerr=grouped["std"], color=BLUE,
                marker="o", lw=1.3, capsize=3)
    ax.plot(LATENT_DIMS, LATENT_DIMS, color=LIGHT_GREY, ls="--", lw=1, label="All dimensions active")
    ax.set_xticks(LATENT_DIMS)
    ax.set(xlabel="Configured latent dimensions", ylabel="Active dimensions",
           title="Posterior activity")
    ax.legend(fontsize=6.5)
    panel_label(ax, "a")

    ax = axes[1]
    diversity = diagnostics.groupby("latent_dim")["within_target_diversity"].agg(["mean", "std"])
    ax.errorbar(LATENT_DIMS, diversity["mean"], yerr=diversity["std"], color=VIOLET,
                marker="o", lw=1.4, capsize=3)
    ax.set_xticks(LATENT_DIMS)
    ax.set(xlabel="Latent dimensions", ylabel="Mean within-target composition SD",
           title="Generated diversity")
    ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    panel_label(ax, "b")
    fig.suptitle("Latent capacity and generated diversity", fontsize=10, y=0.99)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_latent_capacity_diversity")

    print("\nGeneration and activity summary:\n", diagnostics.groupby("latent_dim").agg(
        active_dimensions=("active_dimensions", "mean"),
        condition_r2=("mean_condition_r2", "mean"),
        condition_r2_sd=("mean_condition_r2", "std"),
        diversity=("within_target_diversity", "mean"),
    ).to_string())


if __name__ == "__main__":
    main()
