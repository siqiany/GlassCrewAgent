"""Create publication-grade figures for the current hierarchical compound CVAE.

The script is intentionally analysis-free: it reads the source tables produced
by ``evaluate_hierarchical_cvae.py`` and only performs display transformations.
All figures are drawn with matplotlib and exported with editable vector text.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# Mandatory editable-text and font settings.
plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "DejaVu Sans", "Liberation Sans"],
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
})


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "output/hierarchical_cvae_evaluation"
DEFAULT_OUTPUT = ROOT / "figures/hierarchical_cvae"
MM = 1 / 25.4
fig_width_mm = 183
raster_dpi = 600
MODEL_ORDER = ("unified", "oxide", "halide", "oxide_halide_mixed", "other")
MODEL_LABELS = {
    "unified": "Unified",
    "oxide": "Oxide expert",
    "halide": "Halide expert",
    "oxide_halide_mixed": "Oxide–halide expert",
    "other": "Other-chemistry expert",
}
COLORS = {
    "unified": "#0072B2",
    "oxide": "#009E73",
    "halide": "#CC79A7",
    "oxide_halide_mixed": "#E69F00",
    "other": "#4D4D4D",
}
SIGNAL = "#0F4D92"
ACCENT = "#B64342"
NEUTRAL = "#767676"
LIGHT = "#D9D9D9"
PROPERTY_COLUMNS = (
    ("target_refractive_index", "predicted_refractive_index", "Refractive index"),
    ("target_abbe_number", "predicted_abbe_number", "Abbe number"),
    ("target_mean_dispersion", "predicted_mean_dispersion", "Mean dispersion"),
)


def apply_style() -> None:
    mpl.rcParams.update({
        "font.size": 7,
        "axes.labelsize": 7,
        "axes.titlesize": 7,
        "xtick.labelsize": 6.5,
        "ytick.labelsize": 6.5,
        "legend.fontsize": 6.3,
        "axes.spines.right": False,
        "axes.spines.top": False,
        "axes.linewidth": 0.7,
        "xtick.major.width": 0.7,
        "ytick.major.width": 0.7,
        "xtick.major.size": 3,
        "ytick.major.size": 3,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
    })


def panel_label(ax, label: str, x: float = -0.16, y: float = 1.04) -> None:
    ax.text(
        x, y, label, transform=ax.transAxes, fontsize=8, fontweight="bold",
        ha="left", va="bottom", clip_on=False,
    )


def ordered_models(values) -> list[str]:
    present = set(values)
    return [name for name in MODEL_ORDER if name in present] + sorted(present - set(MODEL_ORDER))


def ecdf(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    values = np.sort(values[np.isfinite(values)])
    return values, np.arange(1, len(values) + 1) / max(len(values), 1)


def save_figure(fig, base: Path, formats: list[str], dpi: int) -> list[Path]:
    base.parent.mkdir(parents=True, exist_ok=True)
    saved = []
    suffixes = {"svg": ".svg", "pdf": ".pdf", "tiff": ".tiff", "png": ".png"}
    for fmt in formats:
        path = base.with_suffix(suffixes[fmt])
        kwargs = {"bbox_inches": "tight", "pad_inches": 0.03}
        if fmt in {"tif", "tiff", "png"}:
            kwargs["dpi"] = dpi
        if fmt in {"tif", "tiff"}:
            kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
        fig.savefig(path, **kwargs)
        saved.append(path)
    plt.close(fig)
    return saved


def read_sources(input_dir: Path) -> dict[str, pd.DataFrame]:
    names = {
        "reconstruction": "source_reconstruction_samples.csv",
        "reconstruction_summary": "source_reconstruction_summary.csv",
        "subgroups": "source_unified_chemistry_subgroups.csv",
        "conditional": "source_conditional_generation_samples.csv",
        "conditional_targets": "source_conditional_targets.csv",
        "conditional_summary": "source_conditional_summary.csv",
        "interpolation": "source_latent_interpolation.csv",
        "history": "source_training_history.csv",
    }
    missing = [filename for filename in names.values() if not (input_dir / filename).exists()]
    if missing:
        raise FileNotFoundError(
            "run evaluate_hierarchical_cvae.py first; missing: " + ", ".join(missing)
        )
    return {key: pd.read_csv(input_dir / filename) for key, filename in names.items()}


def figure_reconstruction(data: dict[str, pd.DataFrame], output: Path, formats, dpi):
    history = data["history"]
    samples = data["reconstruction"]
    summary = data["reconstruction_summary"]
    subgroups = data["subgroups"]
    if np.any(history[["train_total", "val_total"]].to_numpy() <= 0):
        raise ValueError("log-scale training losses must be strictly positive")
    fig = plt.figure(figsize=(183 * MM, 153 * MM), constrained_layout=True)
    grid = fig.add_gridspec(2, 3, height_ratios=(1.05, 1.0))
    ax_a = fig.add_subplot(grid[0, :2])
    ax_b = fig.add_subplot(grid[0, 2])
    ax_c = fig.add_subplot(grid[1, 0])
    ax_d = fig.add_subplot(grid[1, 1])
    ax_e = fig.add_subplot(grid[1, 2])

    # a: convergence is shown on a log scale; validation curves are solid.
    for model in ordered_models(history["model"]):
        group = history[history["model"] == model]
        color = COLORS.get(model, NEUTRAL)
        ax_a.plot(group["epoch"], group["train_total"], color=color, lw=0.8, alpha=0.35)
        ax_a.plot(group["epoch"], group["val_total"], color=color, lw=1.35,
                  label=MODEL_LABELS.get(model, model))
    ax_a.set_yscale("log")
    ax_a.set_xlabel("Epoch")
    ax_a.set_ylabel("CVAE objective")
    ax_a.set_title("Training convergence", loc="left", pad=4)
    ax_a.legend(ncol=3, handlelength=1.5, columnspacing=1.0)
    panel_label(ax_a, "a", x=-0.07)

    # b: bootstrap confidence intervals for support recovery.
    f1 = summary[summary["metric"] == "presence_f1"].copy()
    models = ordered_models(f1["model"])
    f1 = f1.set_index("model").loc[models].reset_index()
    y = np.arange(len(f1))[::-1]
    for yi, row in zip(y, f1.itertuples()):
        color = COLORS.get(row.model, NEUTRAL)
        ax_b.plot([row.ci_low, row.ci_high], [yi, yi], color=color, lw=1.2)
        ax_b.plot(row.estimate, yi, "o", color=color, ms=3.5)
    ax_b.set_yticks(y, [MODEL_LABELS.get(value, value) for value in f1["model"]])
    ax_b.set_xlabel("Component-presence F1")
    ax_b.set_xlim(left=max(0, f1["ci_low"].min() - 0.05), right=1.0)
    ax_b.set_title("Test-set support recovery", loc="left", pad=4)
    panel_label(ax_b, "b", x=-0.30)

    # c: full test-sample distributions, not summary-only bars.
    for model in ordered_models(samples["model"]):
        x, y_ecdf = ecdf(samples.loc[samples["model"] == model, "js_divergence"].to_numpy())
        ax_c.plot(x, y_ecdf, color=COLORS.get(model, NEUTRAL), lw=1.2,
                  label=MODEL_LABELS.get(model, model))
    ax_c.set_xlabel("Jensen–Shannon divergence")
    ax_c.set_ylabel("Cumulative fraction")
    ax_c.set_xlim(left=0)
    ax_c.set_title("Per-recipe reconstruction error", loc="left", pad=4)
    panel_label(ax_c, "c")

    # d: component-count calibration for the unified model.
    unified = samples[samples["model"] == "unified"]
    counts = unified.groupby(["true_component_count", "pred_component_count"]).size().reset_index(name="n")
    scatter = ax_d.scatter(
        counts["true_component_count"], counts["pred_component_count"],
        c=np.log10(counts["n"]), s=8 + 7 * np.sqrt(counts["n"]),
        cmap="Blues", alpha=0.78, edgecolor="none", rasterized=True,
    )
    max_count = int(max(counts["true_component_count"].max(), counts["pred_component_count"].max()))
    ax_d.plot([0, max_count], [0, max_count], ls="--", lw=0.8, color=NEUTRAL)
    ax_d.set(xlabel="True component count", ylabel="Reconstructed component count")
    ax_d.set_title("Unified-model recipe complexity", loc="left", pad=4)
    cbar = fig.colorbar(scatter, ax=ax_d, fraction=0.05, pad=0.02)
    cbar.set_label(r"$\log_{10}$(test samples)", fontsize=6.5)
    cbar.ax.tick_params(labelsize=6)
    panel_label(ax_d, "d")

    # e: chemistry-resolved unified performance. Point area indicates n.
    subgroup_f1 = subgroups[subgroups["metric"] == "presence_f1"].copy()
    subgroup_js = subgroups[subgroups["metric"] == "js_divergence"][["subgroup", "estimate"]].rename(
        columns={"estimate": "js"}
    )
    subgroup_f1 = subgroup_f1.merge(subgroup_js, on="subgroup").sort_values("estimate")
    y = np.arange(len(subgroup_f1))
    ax_e.scatter(
        subgroup_f1["estimate"], y,
        s=12 + 0.35 * np.sqrt(subgroup_f1["n"]), c=subgroup_f1["js"],
        cmap="viridis_r", edgecolor="black", linewidth=0.35,
    )
    ax_e.set_yticks(y, [value.replace("mixed: ", "") for value in subgroup_f1["subgroup"]])
    ax_e.set_xlabel("Component-presence F1")
    ax_e.set_xlim(0, 1)
    ax_e.set_title("Unified model by chemistry", loc="left", pad=4)
    ax_e.text(0.02, 0.02, "Colour: JSD; area: n", transform=ax_e.transAxes,
              fontsize=6, color="black")
    panel_label(ax_e, "e")
    return save_figure(fig, output / "Fig1_current_CVAE_reconstruction", formats, dpi)


def figure_conditional(data: dict[str, pd.DataFrame], audit: dict, output: Path, formats, dpi):
    samples = data["conditional"]
    targets = data["conditional_targets"]
    summary = data["conditional_summary"]
    valid = samples[samples["accepted_explicit_recipe"]].copy()
    backend = audit["forward_screening"]["forward_backend"]
    fig = plt.figure(figsize=(183 * MM, 150 * MM), constrained_layout=True)
    grid = fig.add_gridspec(2, 4, height_ratios=(1.02, 0.98))
    parity_axes = [fig.add_subplot(grid[0, index]) for index in range(3)]
    ax_d = fig.add_subplot(grid[0, 3])
    ax_e = fig.add_subplot(grid[1, :2])
    ax_f = fig.add_subplot(grid[1, 2:])

    for panel, (ax, (target_col, pred_col, label)) in enumerate(zip(parity_axes, PROPERTY_COLUMNS)):
        finite = valid[np.isfinite(valid[pred_col])]
        ax.scatter(
            finite[target_col], finite[pred_col], s=5, color=SIGNAL,
            alpha=0.24, edgecolor="none", rasterized=True,
        )
        low = min(finite[target_col].min(), finite[pred_col].min())
        high = max(finite[target_col].max(), finite[pred_col].max())
        ax.plot([low, high], [low, high], ls="--", color=NEUTRAL, lw=0.8)
        ax.set(xlabel=f"Target {label.lower()}", ylabel=f"Predicted {label.lower()}")
        ax.set_title(label, loc="left", pad=4)
        panel_label(ax, chr(ord("a") + panel))
    parity_axes[1].text(
        0.5, 1.14, f"Forward screening: {backend}", transform=parity_axes[1].transAxes,
        ha="center", va="bottom", fontsize=6.5, color="black",
    )

    for model in ordered_models(valid["model"]):
        x, y_ecdf = ecdf(valid.loc[valid["model"] == model, "standardized_property_error"].to_numpy())
        ax_d.plot(x, y_ecdf, color=COLORS.get(model, NEUTRAL), lw=1.2,
                  label=MODEL_LABELS.get(model, model))
    ax_d.axvline(1, color=NEUTRAL, ls="--", lw=0.75)
    ax_d.axvline(2, color=NEUTRAL, ls=":", lw=0.75)
    ax_d.set_xscale("symlog", linthresh=1.0, linscale=0.8)
    ax_d.set_xlim(left=0)
    ax_d.set(xlabel="Error (symlog)", ylabel="Cumulative fraction")
    ax_d.set_title("Conditional fidelity", loc="left", pad=4)
    panel_label(ax_d, "d")

    metrics = ["accepted_fraction", "unique_fraction", "novel_beyond_l1_0.10_fraction", "inside_domain_fraction"]
    metric_labels = ["Acceptance", "Within-target\nuniqueness", "Novelty\n(L1 > 0.10)", "Inside 95%\ndomain"]
    models = ordered_models(summary["model"])
    x = np.arange(len(metrics))
    width = 0.78 / len(models)
    for number, model in enumerate(models):
        subset = summary[(summary["model"] == model)].set_index("metric")
        values = subset.loc[metrics, "estimate"].to_numpy()
        low = values - subset.loc[metrics, "ci_low"].to_numpy()
        high = subset.loc[metrics, "ci_high"].to_numpy() - values
        offset = (number - (len(models) - 1) / 2) * width
        ax_e.bar(
            x + offset, values, width=width, color=COLORS.get(model, NEUTRAL),
            alpha=0.88, label=MODEL_LABELS.get(model, model), linewidth=0,
        )
        ax_e.errorbar(x + offset, values, yerr=[low, high], fmt="none", ecolor="#272727",
                      elinewidth=0.55, capsize=1.5, capthick=0.55)
    ax_e.set_xticks(x, metric_labels, fontsize=6)
    ax_e.set_ylim(0, 1.05)
    ax_e.set_ylabel("Fraction")
    ax_e.set_title("Validity, uniqueness and novelty", loc="left", pad=4)
    ax_e.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.22))
    panel_label(ax_e, "e", x=-0.08)

    for model in ordered_models(targets["model"]):
        group = targets[targets["model"] == model]
        ax_f.scatter(
            group["standardized_property_error_best"], group["mean_pairwise_recipe_l1"],
            s=12, alpha=0.6, color=COLORS.get(model, NEUTRAL), edgecolor="white",
            linewidth=0.25, label=MODEL_LABELS.get(model, model), rasterized=True,
        )
    ax_f.set(xlabel="Best standardized error per target", ylabel="Mean pairwise recipe L1")
    ax_f.set_title("Fidelity–diversity landscape", loc="left", pad=4)
    ax_f.axvline(1, color=LIGHT, lw=0.8, zorder=0)
    panel_label(ax_f, "f", x=-0.08)
    return save_figure(fig, output / "Fig2_current_CVAE_conditional_generation", formats, dpi)


def figure_latent(data: dict[str, pd.DataFrame], output: Path, formats, dpi):
    interpolation = data["interpolation"]
    conditional = data["conditional"]
    valid = conditional[conditional["accepted_explicit_recipe"] & np.isfinite(conditional["applicability_distance"])]
    fig, axes = plt.subplots(1, 3, figsize=(183 * MM, 62 * MM), constrained_layout=True)

    # a: normalized property deviations along interpolation paths.
    property_pairs = [
        ("predicted_refractive_index", "target_refractive_index", "Refractive index", SIGNAL),
        ("predicted_abbe_number", "target_abbe_number", "Abbe number", "#7C6CCF"),
        ("predicted_mean_dispersion", "target_mean_dispersion", "Mean dispersion", "#33B5A5"),
    ]
    for pred, target, label, color in property_pairs:
        table = interpolation.copy()
        table["deviation"] = table[pred] - table[target]
        scale = max(table["deviation"].std(), 1e-12)
        grouped = table.groupby("alpha")["deviation"]
        mean = grouped.mean() / scale
        low = grouped.quantile(0.25) / scale
        high = grouped.quantile(0.75) / scale
        axes[0].plot(mean.index, mean, color=color, lw=1.25, label=label)
        axes[0].fill_between(mean.index, low, high, color=color, alpha=0.14, linewidth=0)
    axes[0].axhline(0, color=NEUTRAL, ls="--", lw=0.7)
    axes[0].set(xlabel="Latent interpolation coordinate", ylabel="Standardized property deviation")
    axes[0].set_title("Conditional continuity", loc="left", pad=4)
    axes[0].legend(handlelength=1.2)
    panel_label(axes[0], "a")

    # b: distribution of local recipe changes and path tortuosity.
    paths = interpolation.groupby("path").agg(
        mean_step_l1=("step_recipe_l1", "mean"), tortuosity=("tortuosity", "first")
    )
    axes[1].scatter(paths["mean_step_l1"], paths["tortuosity"], s=18,
                    color=SIGNAL, alpha=0.72, edgecolor="white", linewidth=0.35)
    for row in paths.itertuples():
        axes[1].plot([row.mean_step_l1, row.mean_step_l1], [1, row.tortuosity],
                     color=LIGHT, lw=0.45, zorder=0)
    axes[1].axhline(1, color=NEUTRAL, ls="--", lw=0.7)
    axes[1].set(xlabel="Mean adjacent-step recipe L1", ylabel="Path tortuosity")
    axes[1].set_title("Latent-path smoothness", loc="left", pad=4)
    panel_label(axes[1], "b")

    # c: applicability-domain risk against conditional error.
    for model in ordered_models(valid["model"]):
        group = valid[valid["model"] == model]
        axes[2].scatter(
            group["applicability_distance"], group["standardized_property_error"],
            s=6, alpha=0.28, color=COLORS.get(model, NEUTRAL), edgecolor="none",
            label=MODEL_LABELS.get(model, model), rasterized=True,
        )
    axes[2].set(xlabel="Applicability distance", ylabel="Standardized property error")
    axes[2].set_xscale("symlog", linthresh=1.0, linscale=0.8)
    axes[2].set_yscale("symlog", linthresh=1.0, linscale=0.8)
    axes[2].set_xlabel("Applicability distance (symlog)")
    axes[2].set_ylabel("Standardized property error (symlog)")
    axes[2].set_title("Domain-aware screening", loc="left", pad=4)
    axes[2].legend(handlelength=1.0, markerscale=1.6)
    panel_label(axes[2], "c")
    return save_figure(fig, output / "Fig3_current_CVAE_latent_domain", formats, dpi)


def write_legends(output: Path, audit: dict, data: dict[str, pd.DataFrame]) -> None:
    n_test = data["reconstruction"].groupby("model").size().to_dict()
    n_targets = data["conditional_targets"].groupby("model").size().to_dict()
    backend = audit["forward_screening"]["forward_backend"]
    text = f"""# Figure legends

**Fig. 1 | Reconstruction performance of the hierarchical compound CVAE.** a, Training and validation objectives for the unified model and eligible chemistry experts; solid lines denote validation data and faint lines denote training data. b, Component-presence F1 scores on the composition-group-held-out test sets; points are estimates and lines are 95% sample-bootstrap confidence intervals. c, Empirical cumulative distributions of per-recipe Jensen–Shannon divergence. d, True and reconstructed component counts for the unified model; point area and colour encode test-sample frequency. e, Chemistry-resolved component-presence F1 of the unified model; point area represents subgroup size and colour represents Jensen–Shannon divergence. Test-set sizes by model are {json.dumps(n_test, ensure_ascii=False)}. Confidence intervals used {audit['bootstrap_resamples']} bootstrap resamples. Source data are provided in the evaluation Source Data files.

**Fig. 2 | Conditional generation quality of the hierarchical compound CVAE.** a–c, Requested optical properties against forward-model predictions for accepted generated recipes. d, Cumulative standardized three-property error, with one- and two-standard-deviation screening thresholds indicated. e, Explicit-recipe acceptance, within-target uniqueness, nearest-training-recipe novelty (composition L1 distance > 0.10) and 95% applicability-domain coverage; bars are target-level means and error bars are 95% target-cluster-bootstrap confidence intervals. f, Best conditional fidelity against within-target recipe diversity. Forward screening used {backend}; these predictions are screening estimates rather than experimental measurements. Target counts by model are {json.dumps(n_targets, ensure_ascii=False)}, with {audit['draws_per_target']} latent draws per target. Source data are provided in the evaluation Source Data files.

**Fig. 3 | Latent-space continuity and applicability-domain diagnostics.** a, Forward-proxy property deviations along linear latent interpolations at fixed target conditions; lines denote path means and bands denote interquartile ranges. b, Mean adjacent-step recipe change against latent-path tortuosity for unified-model interpolation paths. c, Applicability distance against conditional property error for accepted generated recipes. The training-partition forward proxy in panels a and b diagnoses continuity and is not independent validation. Source data are provided in the evaluation Source Data files.
"""
    (output / "figure_legends.md").write_text(text, encoding="utf-8")


def write_qa(output: Path, audit: dict, saved: list[Path]) -> None:
    report = {
        "core_conclusion": "The current hierarchical compound CVAE is evaluated for held-out reconstruction, conditional fidelity, chemical validity, diversity, novelty and domain awareness.",
        "figure_archetype": "quantitative grid",
        "backend": "Python/matplotlib only",
        "final_width_mm": 183,
        "font": "Arial-compatible sans-serif; SVG text retained as editable text",
        "statistics": f"95% bootstrap confidence intervals with {audit['bootstrap_resamples']} resamples",
        "split": audit["train_validation_test_split"],
        "forward_screening": audit["forward_screening"],
        "exported_files": [path.name for path in saved],
        "integrity": "No observations are removed for display; dense scatter marks are rasterized only inside vector containers.",
        "reviewer_risks": audit["limitations"],
    }
    (output / "figure_qa.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--formats", nargs="+", choices=("svg", "pdf", "tiff", "png"),
                        default=("svg", "pdf", "tiff", "png"))
    parser.add_argument("--dpi", type=int, default=600)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    apply_style()
    data = read_sources(args.input_dir)
    audit_path = args.input_dir / "evaluation_audit.json"
    if not audit_path.exists():
        raise FileNotFoundError(f"missing evaluation audit: {audit_path}")
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    saved += figure_reconstruction(data, args.output_dir, args.formats, args.dpi)
    saved += figure_conditional(data, audit, args.output_dir, args.formats, args.dpi)
    saved += figure_latent(data, args.output_dir, args.formats, args.dpi)
    write_legends(args.output_dir, audit, data)
    write_qa(args.output_dir, audit, saved)
    print("\n".join(str(path) for path in saved))


if __name__ == "__main__":
    main()
