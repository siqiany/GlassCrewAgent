"""Analyze latent-space structure and posterior activity of the constrained CVAE."""

from __future__ import annotations

from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.decomposition import PCA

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
TEAL = "#42949E"
RED = "#B64342"
LIGHT_GREY = "#CFCECE"

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "output" / "cvae_final_evaluation"
OUT_DIR = ROOT / "output" / "cvae_latent_analysis"
FIG_DIR = ROOT / "figures" / "cvae"
SOURCE_DIR = FIG_DIR / "source_data"
ACTIVE_KL_THRESHOLD = 0.01


def panel_label(ax, label):
    ax.text(-0.14, 1.05, label, transform=ax.transAxes, fontsize=10,
            fontweight="bold", ha="left", va="bottom")


def save_figure(fig, stem):
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / f"{stem}.svg", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.pdf", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.tiff", dpi=600, bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}_preview.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def encode_run(run_dir, c_raw, x_raw, indices):
    checkpoint = torch.load(run_dir / "model.pt", map_location="cpu", weights_only=True)
    condition_scaler = joblib.load(run_dir / "condition_scaler.joblib")
    output_scaler = joblib.load(run_dir / "output_scaler.joblib")
    c = condition_scaler.transform(c_raw[indices]).astype(np.float32)
    x = x_raw[indices].astype(np.float32).copy()
    x[:, -1] = (x[:, -1] - output_scaler["tg_mean"]) / output_scaler["tg_scale"]
    model = CVAE(checkpoint["cond_dim"], checkpoint["output_dim"], checkpoint["latent_dim"])
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    with torch.no_grad():
        mu, logvar = model.encode(torch.from_numpy(x), torch.from_numpy(c))
    mu, logvar = mu.numpy(), logvar.numpy()
    kl = -0.5 * (1 + logvar - mu ** 2 - np.exp(logvar))
    return mu, logvar, kl


def latent_map_figure(frame, explained, representative_seed):
    color_specs = [
        ("refractive_index", "Refractive index"),
        ("abbe_number", "Abbe number"),
        ("mean_dispersion", "Mean dispersion"),
        ("tg", "Tg (K)"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4), sharex=True, sharey=True)
    for ax, (column, title), label in zip(axes.flat, color_specs, "abcd"):
        scatter = ax.scatter(
            frame["pc1"], frame["pc2"], c=frame[column], cmap="viridis",
            s=7, alpha=0.72, linewidths=0, rasterized=True,
        )
        fig.colorbar(scatter, ax=ax, label=title)
        ax.set(
            xlabel=f"PC1 ({100 * explained[0]:.1f}%)",
            ylabel=f"PC2 ({100 * explained[1]:.1f}%)",
            title=title,
        )
        panel_label(ax, label)
    fig.suptitle(
        f"Test-set latent organization of the constrained CVAE (seed {representative_seed})",
        fontsize=10, y=0.995,
    )
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_latent_maps")


def diagnostic_figure(kl_table, pca, correlations):
    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    seeds = kl_table.index.to_numpy()
    dims = np.arange(1, kl_table.shape[1] + 1)

    ax = axes[0, 0]
    im = ax.imshow(kl_table.to_numpy(), aspect="auto", cmap="Blues")
    ax.set_xticks(np.arange(len(dims)), dims)
    ax.set_yticks(np.arange(len(seeds)), seeds)
    ax.set(xlabel="Latent dimension", ylabel="Random seed", title="Mean KL contribution")
    fig.colorbar(im, ax=ax, label="KL per sample")
    panel_label(ax, "a")

    ax = axes[0, 1]
    active = (kl_table.to_numpy() > ACTIVE_KL_THRESHOLD).sum(axis=1)
    ax.bar(np.arange(len(seeds)), active, color=TEAL, width=0.65)
    ax.set_xticks(np.arange(len(seeds)), seeds)
    ax.axhline(kl_table.shape[1], color=LIGHT_GREY, lw=1, ls="--")
    ax.set(xlabel="Random seed", ylabel="Active latent dimensions",
           title=f"Posterior activity (KL > {ACTIVE_KL_THRESHOLD})")
    ax.set_ylim(0, kl_table.shape[1] + 0.7)
    panel_label(ax, "b")

    ax = axes[1, 0]
    explained = pca.explained_variance_ratio_
    ax.bar(dims, 100 * explained, color=BLUE, width=0.7, label="Individual")
    ax.plot(dims, 100 * np.cumsum(explained), color=RED, marker="o", ms=3,
            lw=1.3, label="Cumulative")
    ax.set_xticks(dims)
    ax.set(xlabel="Principal component", ylabel="Explained variance (%)",
           title="Latent variance spectrum")
    ax.legend(loc="center right")
    panel_label(ax, "c")

    ax = axes[1, 1]
    im = ax.imshow(correlations, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
    n_components_shown = correlations.shape[1]
    ax.set_xticks(np.arange(n_components_shown), [f"PC{i}" for i in range(1, n_components_shown + 1)])
    ax.set_yticks(np.arange(4), ["Refractive index", "Abbe number", "Mean dispersion", "Tg"])
    ax.set(title="Property–latent correlation")
    for row in range(correlations.shape[0]):
        for col in range(correlations.shape[1]):
            ax.text(col, row, f"{correlations[row, col]:.2f}", ha="center", va="center",
                    fontsize=6, color="white" if abs(correlations[row, col]) > 0.55 else "black")
    fig.colorbar(im, ax=ax, label="Pearson r")
    panel_label(ax, "d")

    fig.suptitle("Latent-space capacity and posterior activity", fontsize=10, y=0.995)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_latent_diagnostics")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    c_raw, x_raw, _, _ = load_cache()
    summaries = pd.read_csv(RUN_DIR / "run_summary.csv")
    representative_seed = int(summaries.loc[summaries.best_validation_loss.idxmin(), "seed"])
    representative_mu = None
    kl_rows = []
    test_indices = None
    for run_dir in sorted(RUN_DIR.glob("seed_*")):
        seed = int(run_dir.name.split("_")[-1])
        split = np.load(run_dir / "split_indices.npz")
        indices = split["test"]
        if test_indices is None:
            test_indices = indices
        elif not np.array_equal(test_indices, indices):
            raise ValueError("All runs must use the same test split")
        mu, _, kl = encode_run(run_dir, c_raw, x_raw, indices)
        if seed == representative_seed:
            representative_mu = mu
        kl_rows.append(pd.Series(kl.mean(axis=0), name=seed))

    kl_table = pd.DataFrame(kl_rows)
    kl_table.columns = [f"z{i}" for i in range(1, kl_table.shape[1] + 1)]
    kl_table.index.name = "seed"
    kl_table.to_csv(OUT_DIR / "kl_by_seed_and_dimension.csv")
    kl_table.to_csv(SOURCE_DIR / "latent_kl_by_seed.csv")

    pca = PCA(n_components=representative_mu.shape[1]).fit(representative_mu)
    scores = pca.transform(representative_mu)
    frame = pd.DataFrame({
        "sample": np.arange(len(test_indices)), "pc1": scores[:, 0], "pc2": scores[:, 1],
        "refractive_index": c_raw[test_indices, 0], "abbe_number": c_raw[test_indices, 1],
        "mean_dispersion": c_raw[test_indices, 2], "tg": x_raw[test_indices, -1],
    })
    for i in range(representative_mu.shape[1]):
        frame[f"z{i + 1}"] = representative_mu[:, i]
    frame.to_csv(OUT_DIR / "test_latent_coordinates.csv", index=False)
    frame.to_csv(SOURCE_DIR / "test_latent_pca.csv", index=False)

    properties = np.column_stack([c_raw[test_indices], x_raw[test_indices, -1]])
    n_components_shown = min(5, scores.shape[1])
    correlations = np.empty((4, n_components_shown))
    for i in range(4):
        for j in range(n_components_shown):
            correlations[i, j] = np.corrcoef(properties[:, i], scores[:, j])[0, 1]
    pd.DataFrame(
        correlations,
        index=["refractive_index", "abbe_number", "mean_dispersion", "tg"],
        columns=[f"pc{i}" for i in range(1, n_components_shown + 1)],
    ).to_csv(OUT_DIR / "property_pc_correlations.csv")
    pd.DataFrame({
        "component": np.arange(1, len(pca.explained_variance_ratio_) + 1),
        "explained_variance_ratio": pca.explained_variance_ratio_,
        "cumulative_variance_ratio": np.cumsum(pca.explained_variance_ratio_),
    }).to_csv(OUT_DIR / "pca_explained_variance.csv", index=False)

    latent_map_figure(frame, pca.explained_variance_ratio_, representative_seed)
    diagnostic_figure(kl_table, pca, correlations)
    active = (kl_table.to_numpy() > ACTIVE_KL_THRESHOLD).sum(axis=1)
    print(f"Representative seed: {representative_seed}")
    print("Active dimensions by seed:", dict(zip(kl_table.index.astype(int), active.astype(int))))
    print("PCA explained variance:", np.round(pca.explained_variance_ratio_, 4).tolist())


if __name__ == "__main__":
    main()
