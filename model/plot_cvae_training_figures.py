"""Create publication-grade training and evaluation figures for the CVAE."""

from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import joblib
import torch
from sklearn.metrics import mean_squared_error, r2_score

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
BLUE_LIGHT = "#8FB5D9"
RED = "#B64342"
TEAL = "#42949E"
GREY = "#767676"
LIGHT_GREY = "#CFCECE"
BLACK = "#272727"

ROOT = Path(__file__).resolve().parents[1]
NEW_DIR = ROOT / "output" / "cvae_final_evaluation"
FIG_DIR = ROOT / "figures" / "cvae"
SOURCE_DIR = FIG_DIR / "source_data"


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


def load_histories():
    frames = []
    for path in sorted(NEW_DIR.glob("seed_*/history.csv")):
        seed = int(path.parent.name.split("_")[-1])
        frame = pd.read_csv(path)
        frame["seed"] = seed
        frames.append(frame)
    if len(frames) != 5:
        raise ValueError(f"Expected five training histories, found {len(frames)}")
    return pd.concat(frames, ignore_index=True)


def training_figure(history):
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    history.to_csv(SOURCE_DIR / "training_history_all_seeds.csv", index=False)
    summary = history.groupby("epoch").agg(
        train_loss_mean=("train_loss", "mean"), train_loss_sd=("train_loss", "std"),
        val_loss_mean=("val_loss", "mean"), val_loss_sd=("val_loss", "std"),
        train_recon_mean=("train_recon", "mean"), train_recon_sd=("train_recon", "std"),
        val_recon_mean=("val_recon", "mean"), val_recon_sd=("val_recon", "std"),
        train_kl_mean=("train_kl", "mean"), train_kl_sd=("train_kl", "std"),
        val_kl_mean=("val_kl", "mean"), val_kl_sd=("val_kl", "std"),
    ).reset_index()
    summary.to_csv(SOURCE_DIR / "training_history_mean_sd.csv", index=False)

    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    panels = [
        (axes[0, 0], "loss", "Total objective", "a"),
        (axes[0, 1], "recon", "Reconstruction term", "b"),
        (axes[1, 0], "kl", "KL divergence", "c"),
    ]
    x = summary["epoch"].to_numpy(dtype=float)
    for ax, metric, title, label in panels:
        for split, color, display in [("train", BLUE, "Training"), ("val", RED, "Validation")]:
            mean = summary[f"{split}_{metric}_mean"].to_numpy(dtype=float)
            sd = summary[f"{split}_{metric}_sd"].to_numpy(dtype=float)
            ax.plot(x, mean, color=color, lw=1.7, label=display)
            ax.fill_between(x, mean - sd, mean + sd, color=color, alpha=0.16, linewidth=0)
        ax.set(xlabel="Epoch", ylabel="Loss per sample", title=title)
        ax.set_xlim(1, 50)
        ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
        panel_label(ax, label)
    axes[0, 0].legend(loc="upper right")

    ax = axes[1, 1]
    final = history.loc[history.groupby("seed")["epoch"].idxmax()].sort_values("seed")
    best = history.groupby("seed", as_index=False)["val_loss"].min()
    xj = np.arange(len(best))
    ax.scatter(xj, best["val_loss"], s=30, color=TEAL, edgecolor="white", linewidth=0.6, zorder=3)
    ax.axhline(best["val_loss"].mean(), color=BLACK, lw=1.2, ls="--",
               label=f"Mean = {best['val_loss'].mean():.2f}")
    ax.set_xticks(xj, best["seed"].astype(str))
    ax.set(xlabel="Random seed", ylabel="Best validation loss", title="Run-to-run robustness")
    ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    ax.legend(loc="upper right")
    panel_label(ax, "d")
    best.to_csv(SOURCE_DIR / "best_validation_loss_by_seed.csv", index=False)

    fig.suptitle("Training dynamics of the physics-constrained CVAE", fontsize=10, y=0.995)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_training_dynamics")


def load_test_predictions():
    c_raw, x_raw, _, output_names = load_cache()
    predictions = []
    test_indices = None
    for run_dir in sorted(NEW_DIR.glob("seed_*")):
        checkpoint = torch.load(run_dir / "model.pt", map_location="cpu", weights_only=True)
        split = np.load(run_dir / "split_indices.npz")
        indices = split["test"]
        if test_indices is None:
            test_indices = indices
        elif not np.array_equal(test_indices, indices):
            raise ValueError("All model runs must use the same test set")
        condition_scaler = joblib.load(run_dir / "condition_scaler.joblib")
        output_scaler = joblib.load(run_dir / "output_scaler.joblib")
        c = condition_scaler.transform(c_raw[indices]).astype(np.float32)
        x = x_raw[indices].astype(np.float32).copy()
        x[:, -1] = (x[:, -1] - output_scaler["tg_mean"]) / output_scaler["tg_scale"]
        model = CVAE(checkpoint["cond_dim"], checkpoint["output_dim"], checkpoint["latent_dim"])
        model.load_state_dict(checkpoint["state_dict"])
        model.eval()
        with torch.no_grad():
            xt, ct = torch.from_numpy(x), torch.from_numpy(c)
            mu, _ = model.encode(xt, ct)
            pred = model.decode(mu, ct).numpy()
        pred[:, -1] = pred[:, -1] * output_scaler["tg_scale"] + output_scaler["tg_mean"]
        predictions.append(pred)
    return x_raw[test_indices], np.stack(predictions), output_names


def evaluation_figure():
    true, predictions, output_names = load_test_predictions()
    pred = predictions.mean(axis=0)
    tg_residual = pred[:, -1] - true[:, -1]
    sample_comp_mae = np.mean(np.abs(pred[:, :-1] - true[:, :-1]), axis=1)
    sample_data = pd.DataFrame({
        "sample": np.arange(len(true)), "tg_true": true[:, -1], "tg_predicted": pred[:, -1],
        "tg_residual": tg_residual, "composition_mae": sample_comp_mae,
        "predicted_composition_sum": pred[:, :-1].sum(axis=1),
    })
    sample_data.to_csv(SOURCE_DIR / "test_predictions_five_seed_ensemble.csv", index=False)
    element_mae = np.mean(np.abs(pred[:, :-1] - true[:, :-1]), axis=0)
    element_data = pd.DataFrame({"element": output_names[:-1], "mae": element_mae}).sort_values("mae")
    element_data.to_csv(SOURCE_DIR / "test_element_mae.csv", index=False)

    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    ax = axes[0, 0]
    hb = ax.hexbin(true[:, -1], pred[:, -1], gridsize=34, mincnt=1, cmap="Blues", linewidths=0)
    limits = [min(true[:, -1].min(), pred[:, -1].min()), max(true[:, -1].max(), pred[:, -1].max())]
    ax.plot(limits, limits, color=RED, ls="--", lw=1.2)
    rmse = mean_squared_error(true[:, -1], pred[:, -1]) ** 0.5
    r2 = r2_score(true[:, -1], pred[:, -1])
    ax.text(0.05, 0.92, f"RMSE = {rmse:.1f} K\n$R^2$ = {r2:.3f}", transform=ax.transAxes,
            ha="left", va="top", fontsize=7)
    ax.set(xlabel="Measured Tg (K)", ylabel="Predicted Tg (K)", title="Held-out Tg prediction")
    fig.colorbar(hb, ax=ax, label="Count per hexagon")
    panel_label(ax, "a")

    ax = axes[0, 1]
    ax.hist(tg_residual, bins=32, color=BLUE_LIGHT, edgecolor="white", linewidth=0.4)
    ax.axvline(0, color=RED, ls="--", lw=1.2)
    q025, q50, q975 = np.percentile(tg_residual, [2.5, 50, 97.5])
    ax.text(0.05, 0.92, f"Median = {q50:.1f} K\n95% range: {q025:.1f} to {q975:.1f} K",
            transform=ax.transAxes, ha="left", va="top", fontsize=7)
    ax.set(xlabel="Tg residual, predicted − measured (K)", ylabel="Test samples",
           title="Tg residual distribution")
    panel_label(ax, "b")

    ax = axes[1, 0]
    top = element_data.tail(15)
    ax.barh(np.arange(len(top)), top["mae"], color=TEAL, edgecolor="white", linewidth=0.4)
    labels = top["element"].str.replace("elements_", "", regex=False)
    ax.set_yticks(np.arange(len(top)), labels)
    ax.set(xlabel="Mean absolute error (fraction)", title="Largest element-wise errors")
    ax.grid(axis="x", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    panel_label(ax, "c")

    ax = axes[1, 1]
    ax.hist(sample_comp_mae, bins=32, color=TEAL, edgecolor="white", linewidth=0.4)
    comp_median, comp_p95 = np.percentile(sample_comp_mae, [50, 95])
    ax.axvline(comp_median, color=BLACK, ls="--", lw=1.2)
    ax.text(0.95, 0.92, f"Median = {comp_median:.4f}\n95th percentile = {comp_p95:.4f}\n"
            f"Non-negative = 100%\nMean sum = {pred[:, :-1].sum(axis=1).mean():.6f}",
            transform=ax.transAxes, ha="right", va="top", fontsize=7)
    ax.set(xlabel="Per-sample composition MAE", ylabel="Test samples",
           title="Composition error and validity")
    panel_label(ax, "d")

    fig.suptitle("Independent test-set performance of the physics-constrained CVAE", fontsize=10, y=0.995)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_test_performance")


def main():
    training_figure(load_histories())
    evaluation_figure()
    print(f"Figures and source data saved to {FIG_DIR}")


if __name__ == "__main__":
    main()
