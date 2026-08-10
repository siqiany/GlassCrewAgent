"""Evaluate whether generated compositions satisfy requested optical conditions."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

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
LIGHT_GREY = "#CFCECE"

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "output" / "cvae_final_evaluation"
OUT_DIR = ROOT / "output" / "cvae_conditional_generation"
FIG_DIR = ROOT / "figures" / "cvae"
SOURCE_DIR = FIG_DIR / "source_data"
N_SAMPLES_PER_CONDITION = 10


def panel_label(ax, label):
    ax.text(-0.14, 1.05, label, transform=ax.transAxes, fontsize=10,
            fontweight="bold", ha="left", va="bottom")


def train_forward_surrogate(compositions, conditions, train_idx, test_idx, names):
    model = ExtraTreesRegressor(
        n_estimators=500, min_samples_leaf=2, max_features=(4 / 5),
        n_jobs=-1, random_state=2026,
    )
    model.fit(compositions[train_idx], conditions[train_idx])
    predicted = model.predict(compositions[test_idx])
    rows = []
    for i, name in enumerate(names):
        rows.append({
            "condition": name,
            "r2": r2_score(conditions[test_idx, i], predicted[:, i]),
            "rmse": mean_squared_error(conditions[test_idx, i], predicted[:, i]) ** 0.5,
            "mae": mean_absolute_error(conditions[test_idx, i], predicted[:, i]),
        })
    return model, pd.DataFrame(rows)


def generate_all(conditions, test_idx, condition_names):
    records = []
    target_raw = conditions[test_idx].astype(np.float32)
    for run_dir in sorted(RUN_DIR.glob("seed_*")):
        seed = int(run_dir.name.split("_")[-1])
        checkpoint = torch.load(run_dir / "model.pt", map_location="cpu", weights_only=True)
        condition_scaler = joblib.load(run_dir / "condition_scaler.joblib")
        target_scaled = condition_scaler.transform(target_raw).astype(np.float32)
        repeated_c = np.repeat(target_scaled, N_SAMPLES_PER_CONDITION, axis=0)
        repeated_target = np.repeat(target_raw, N_SAMPLES_PER_CONDITION, axis=0)
        generator = torch.Generator().manual_seed(10000 + seed)
        z = torch.randn(
            len(repeated_c), checkpoint["latent_dim"], generator=generator,
            dtype=torch.float32,
        )
        model = CVAE(checkpoint["cond_dim"], checkpoint["output_dim"], checkpoint["latent_dim"])
        model.load_state_dict(checkpoint["state_dict"])
        model.eval()
        with torch.no_grad():
            decoded = model.decode(z, torch.from_numpy(repeated_c)).numpy()
        frame = pd.DataFrame(decoded[:, :-1], columns=[f"element_{i}" for i in range(decoded.shape[1] - 1)])
        frame.insert(0, "sample", np.repeat(np.arange(len(test_idx)), N_SAMPLES_PER_CONDITION))
        frame.insert(0, "draw", np.tile(np.arange(N_SAMPLES_PER_CONDITION), len(test_idx)))
        frame.insert(0, "seed", seed)
        for i, name in enumerate(condition_names):
            frame[f"target_{name}"] = repeated_target[:, i]
        records.append(frame)
    return pd.concat(records, ignore_index=True)


def save_figure(fig, stem):
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / f"{stem}.svg", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.pdf", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.tiff", dpi=600, bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}_preview.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_figure(aggregated, metrics, condition_names):
    labels = ["Refractive index", "Abbe number", "Mean dispersion"]
    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    for i, (ax, name, title, label) in enumerate(zip(axes.flat[:3], condition_names, labels, "abc")):
        x = aggregated[f"target_{name}"].to_numpy()
        y = aggregated[f"achieved_{name}"].to_numpy()
        hb = ax.hexbin(x, y, gridsize=31, mincnt=1, cmap="Blues", linewidths=0)
        limits = [min(x.min(), y.min()), max(x.max(), y.max())]
        ax.plot(limits, limits, color=RED, ls="--", lw=1.2)
        row = metrics.loc[metrics.condition == name].iloc[0]
        ax.text(0.05, 0.92, f"RMSE = {row.rmse:.4g}\n$R^2$ = {row.r2:.3f}",
                transform=ax.transAxes, ha="left", va="top", fontsize=7)
        ax.set(xlabel=f"Target {title.lower()}", ylabel=f"Achieved {title.lower()}", title=title)
        fig.colorbar(hb, ax=ax, label="Target conditions")
        panel_label(ax, label)

    ax = axes[1, 1]
    normalized = []
    for name, display in zip(condition_names, labels):
        error = aggregated[f"achieved_{name}"] - aggregated[f"target_{name}"]
        scale = aggregated[f"target_{name}"].std()
        normalized.append(error / scale)
    parts = ax.violinplot(normalized, positions=np.arange(3), showmedians=True,
                          showextrema=False, widths=0.72)
    for body in parts["bodies"]:
        body.set_facecolor(TEAL)
        body.set_edgecolor("none")
        body.set_alpha(0.75)
    parts["cmedians"].set_color("black")
    ax.axhline(0, color=RED, ls="--", lw=1.1)
    ax.set_xticks(np.arange(3), ["RI", "Abbe", "Dispersion"])
    ax.set(ylabel="Error / test-set SD", title="Normalized condition error")
    ax.grid(axis="y", color=LIGHT_GREY, linewidth=0.5, alpha=0.55)
    panel_label(ax, "d")

    fig.suptitle("Conditional fidelity of generated glass compositions", fontsize=10, y=0.995)
    fig.tight_layout(pad=1.2)
    save_figure(fig, "fig_cvae_conditional_fidelity")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    conditions, outputs, condition_names, _ = load_cache()
    split = np.load(RUN_DIR / "seed_11" / "split_indices.npz")
    surrogate, surrogate_metrics = train_forward_surrogate(
        outputs[:, :-1], conditions, split["train"], split["test"], condition_names
    )
    surrogate_metrics.to_csv(OUT_DIR / "forward_surrogate_test_metrics.csv", index=False)
    joblib.dump(surrogate, OUT_DIR / "forward_surrogate.joblib")

    generated = generate_all(conditions, split["test"], condition_names)
    element_columns = [c for c in generated.columns if c.startswith("element_")]
    achieved = surrogate.predict(generated[element_columns].to_numpy())
    for i, name in enumerate(condition_names):
        generated[f"achieved_{name}"] = achieved[:, i]
        generated[f"error_{name}"] = achieved[:, i] - generated[f"target_{name}"]
    generated.to_csv(OUT_DIR / "all_generated_samples.csv.gz", index=False, compression="gzip")

    aggregation = {
        **{f"target_{name}": (f"target_{name}", "first") for name in condition_names},
        **{f"achieved_{name}": (f"achieved_{name}", "mean") for name in condition_names},
    }
    aggregated = generated.groupby("sample", as_index=False).agg(**aggregation)
    aggregated.to_csv(SOURCE_DIR / "conditional_generation_by_target.csv", index=False)
    rows = []
    for name in condition_names:
        target, pred = aggregated[f"target_{name}"], aggregated[f"achieved_{name}"]
        rows.append({
            "condition": name, "n_targets": len(aggregated),
            "n_generations_per_target": N_SAMPLES_PER_CONDITION * 5,
            "rmse": mean_squared_error(target, pred) ** 0.5,
            "mae": mean_absolute_error(target, pred), "r2": r2_score(target, pred),
        })
    metrics = pd.DataFrame(rows)
    metrics.to_csv(OUT_DIR / "conditional_fidelity_metrics.csv", index=False)
    validity = {
        "n_generated": len(generated),
        "negative_fraction": float((generated[element_columns] < 0).to_numpy().mean()),
        "mean_composition_sum": float(generated[element_columns].sum(axis=1).mean()),
        "unique_fraction_rounded_1e-5": float(
            len(np.unique(np.round(generated[element_columns].to_numpy(), 5), axis=0)) / len(generated)
        ),
    }
    (OUT_DIR / "generation_validity.json").write_text(json.dumps(validity, indent=2), encoding="utf-8")
    make_figure(aggregated, metrics, condition_names)
    print("Forward surrogate test metrics:\n", surrogate_metrics.to_string(index=False))
    print("\nConditional generation metrics:\n", metrics.to_string(index=False))
    print("\nValidity:\n", json.dumps(validity, indent=2))


if __name__ == "__main__":
    main()
