"""Publication-oriented evaluation of the hierarchical compound CVAE.

This script evaluates only the currently deployed hierarchical compound CVAE.
It never loads the historical elemental/Tg CVAE.  All tabular outputs are
written as source data so that the accompanying plotting script performs no
hidden metric computation.

The public GlassNet backend is preferred for conditional-fidelity screening.
The leakage-controlled local ExtraTrees model is available for development
checks, but its results must be described as a proxy rather than independent
experimental validation.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Iterable

import joblib
import numpy as np
import pandas as pd
import torch
from scipy.spatial.distance import pdist
from sklearn.neighbors import NearestNeighbors

try:
    from model.generate_hierarchical_recipes import glasspy_score, load_model
    from model.train_compound_system_cvaes import threshold_recipe
except ModuleNotFoundError:
    from generate_hierarchical_recipes import glasspy_score, load_model
    from train_compound_system_cvaes import threshold_recipe


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_DIR = ROOT / "output/hierarchical_compound_cvaes"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "hierarchical_compound_caches"
DEFAULT_OUTPUT_DIR = ROOT / "output/hierarchical_cvae_evaluation"
DEFAULT_FORWARD_PYTHON = Path("/home/shiqiany/miniconda3/envs/GlassForward/bin/python")
DEFAULT_GLASSPY_DATA = ROOT / "output/glasspy_runtime_data"
PROPERTY_NAMES = ("RefractiveIndex", "AbbeNum", "MeanDispersion")
PROPERTY_LABELS = {
    "RefractiveIndex": "Refractive index",
    "AbbeNum": "Abbe number",
    "MeanDispersion": "Mean dispersion",
}
METRIC_ORDER = (
    "composition_rmse",
    "composition_mae",
    "recipe_l1",
    "js_divergence",
    "presence_precision",
    "presence_recall",
    "presence_f1",
)


def load_npz(path: Path) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as data:
        return {key: data[key] for key in data.files}


def js_per_sample(true: np.ndarray, pred: np.ndarray) -> np.ndarray:
    eps = 1e-8
    midpoint = 0.5 * (true + pred)
    return 0.5 * (
        np.sum(true * np.log((true + eps) / (midpoint + eps)), axis=1)
        + np.sum(pred * np.log((pred + eps) / (midpoint + eps)), axis=1)
    )


def reconstruction_arrays(
    true: np.ndarray, pred: np.ndarray, threshold: float
) -> dict[str, np.ndarray]:
    true_present = true >= threshold
    pred_present = pred >= threshold
    tp = np.logical_and(true_present, pred_present).sum(axis=1)
    fp = np.logical_and(~true_present, pred_present).sum(axis=1)
    fn = np.logical_and(true_present, ~pred_present).sum(axis=1)
    return {
        "sample_mse": np.mean((true - pred) ** 2, axis=1),
        "composition_mae": np.mean(np.abs(true - pred), axis=1),
        "recipe_l1": np.abs(true - pred).sum(axis=1),
        "js_divergence": js_per_sample(true, pred),
        "tp": tp.astype(np.int64),
        "fp": fp.astype(np.int64),
        "fn": fn.astype(np.int64),
        "true_component_count": true_present.sum(axis=1),
        "pred_component_count": pred_present.sum(axis=1),
        "sum_error": np.abs(pred.sum(axis=1) - 1.0),
        "negative_fraction": (pred < 0).mean(axis=1),
    }


def aggregate_reconstruction(arrays: dict[str, np.ndarray], indices=None) -> dict[str, float]:
    if indices is None:
        indices = slice(None)
    tp = arrays["tp"][indices].sum()
    fp = arrays["fp"][indices].sum()
    fn = arrays["fn"][indices].sum()
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    return {
        "composition_rmse": float(np.sqrt(arrays["sample_mse"][indices].mean())),
        "composition_mae": float(arrays["composition_mae"][indices].mean()),
        "recipe_l1": float(arrays["recipe_l1"][indices].mean()),
        "js_divergence": float(arrays["js_divergence"][indices].mean()),
        "presence_precision": float(precision),
        "presence_recall": float(recall),
        "presence_f1": float(2 * precision * recall / max(precision + recall, 1e-12)),
    }


def bootstrap_reconstruction(
    arrays: dict[str, np.ndarray], rng: np.random.Generator, n_bootstrap: int
) -> dict[str, tuple[float, float, float]]:
    n = len(arrays["sample_mse"])
    point = aggregate_reconstruction(arrays)
    draws = {metric: np.empty(n_bootstrap, dtype=float) for metric in METRIC_ORDER}
    for iteration in range(n_bootstrap):
        sampled = rng.integers(0, n, size=n)
        values = aggregate_reconstruction(arrays, sampled)
        for metric in METRIC_ORDER:
            draws[metric][iteration] = values[metric]
    return {
        metric: (
            point[metric],
            float(np.quantile(draws[metric], 0.025)),
            float(np.quantile(draws[metric], 0.975)),
        )
        for metric in METRIC_ORDER
    }


def chemistry_labels(weights: np.ndarray, names: np.ndarray) -> np.ndarray:
    labels: list[str] = []
    for row in weights:
        active = np.flatnonzero(row >= 0.15)
        if len(active) >= 2:
            labels.append("mixed: " + "+".join(names[active].astype(str)))
        else:
            labels.append(str(names[int(np.argmax(row))]))
    return np.asarray(labels)


def reconstruction_evaluation(
    model_name: str,
    prediction_path: Path,
    cache: dict[str, np.ndarray],
    threshold: float,
    rng: np.random.Generator,
    n_bootstrap: int,
) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    pred_data = load_npz(prediction_path)
    true = pred_data["true"].astype(float)
    pred = pred_data["reconstruction"].astype(float)
    sample_ids = pred_data["sample_ids"].astype(np.int64)
    if true.shape != pred.shape or len(true) != len(sample_ids):
        raise ValueError(f"inconsistent test predictions for {model_name}")
    if not np.all(np.isfinite(true)) or not np.all(np.isfinite(pred)):
        raise ValueError(f"non-finite reconstruction values for {model_name}")

    lookup = {int(value): index for index, value in enumerate(cache["sample_ids"])}
    cache_indices = np.asarray([lookup[int(value)] for value in sample_ids])
    if not np.all(cache["split"][cache_indices] == 2):
        raise ValueError(f"{model_name} predictions are not exclusively test samples")
    if not np.allclose(cache["C"][cache_indices], pred_data["test_conditions"], atol=1e-6):
        raise ValueError(f"condition ordering mismatch for {model_name}")

    arrays = reconstruction_arrays(true, pred, threshold)
    sample_table = pd.DataFrame({
        "model": model_name,
        "sample_id": sample_ids,
        "chemistry_group": chemistry_labels(
            cache["chemistry_weights"][cache_indices], cache["chemistry_names"]
        ),
        "refractive_index": pred_data["test_conditions"][:, 0],
        "abbe_number": pred_data["test_conditions"][:, 1],
        "mean_dispersion": pred_data["test_conditions"][:, 2],
        "composition_rmse": np.sqrt(arrays["sample_mse"]),
        "composition_mae": arrays["composition_mae"],
        "recipe_l1": arrays["recipe_l1"],
        "js_divergence": arrays["js_divergence"],
        "tp": arrays["tp"], "fp": arrays["fp"], "fn": arrays["fn"],
        "true_component_count": arrays["true_component_count"],
        "pred_component_count": arrays["pred_component_count"],
        "sum_error": arrays["sum_error"],
        "negative_fraction": arrays["negative_fraction"],
    })

    summary_rows = []
    for metric, (estimate, low, high) in bootstrap_reconstruction(
        arrays, rng, n_bootstrap
    ).items():
        summary_rows.append({
            "model": model_name, "subgroup": "all", "n": len(true),
            "metric": metric, "estimate": estimate,
            "ci_low": low, "ci_high": high,
            "ci_method": f"sample bootstrap, {n_bootstrap} resamples",
        })

    subgroup_rows = []
    if model_name == "unified":
        groups = sample_table["chemistry_group"].to_numpy()
        for group in sorted(np.unique(groups)):
            selected = np.flatnonzero(groups == group)
            if len(selected) < 20:
                continue
            values = aggregate_reconstruction(arrays, selected)
            for metric, estimate in values.items():
                subgroup_rows.append({
                    "model": model_name, "subgroup": group, "n": len(selected),
                    "metric": metric, "estimate": estimate,
                })
    return sample_table, summary_rows, subgroup_rows


def prepare_conditions(
    scaler, cache: dict[str, np.ndarray], indices: np.ndarray, unified: bool
) -> np.ndarray:
    optical = scaler.transform(cache["C"][indices]).astype(np.float32)
    if not unified:
        return optical
    weights = cache["chemistry_weights"][indices].astype(np.float32)
    known = np.ones((len(indices), 1), dtype=np.float32)
    return np.concatenate([optical, weights, known], axis=1)


def exact_recipe_keys(x: np.ndarray, resolution: int = 10000) -> set[bytes]:
    quantized = np.round(x * resolution).astype(np.int32)
    return {row.tobytes() for row in quantized}


def generate_for_model(
    model_name: str,
    model_dir: Path,
    cache: dict[str, np.ndarray],
    n_targets: int,
    draws: int,
    threshold: float,
    seed: int,
    device: torch.device,
) -> tuple[list[dict], np.ndarray]:
    model, scaler, names, checkpoint = load_model(model_dir, device)
    test_indices = np.flatnonzero(cache["split"] == 2)
    rng = np.random.default_rng(seed)
    chosen = np.sort(rng.choice(test_indices, size=min(n_targets, len(test_indices)), replace=False))
    base_conditions = prepare_conditions(scaler, cache, chosen, bool(checkpoint.get("unified")))
    repeated_conditions = np.repeat(base_conditions, draws, axis=0)
    generator = torch.Generator(device=device).manual_seed(seed + 100_000)
    with torch.no_grad():
        z = torch.randn(
            (len(repeated_conditions), model.latent_dim), generator=generator, device=device
        )
        raw, logits = model.decode(
            z, torch.from_numpy(repeated_conditions).float().to(device)
        )
    recipes = threshold_recipe(
        raw.cpu().numpy(), threshold, logits.cpu().numpy(), min_components=2
    )
    other_index = np.flatnonzero(names == "Other")
    train_keys = exact_recipe_keys(cache["X"][cache["split"] == 0])
    rows: list[dict] = []
    explicit_vectors = []
    for flat_index, recipe in enumerate(recipes):
        target_position, draw = divmod(flat_index, draws)
        cache_index = int(chosen[target_position])
        other_fraction = float(recipe[other_index].sum()) if len(other_index) else 0.0
        explicit = recipe.copy()
        if len(other_index):
            explicit[other_index] = 0.0
        accepted = bool(other_fraction <= 0.10 and explicit.sum() > 0)
        if explicit.sum() > 0:
            explicit /= explicit.sum()
        quantized_key = np.round(explicit * 10000).astype(np.int32).tobytes()
        record = {
            "model": model_name,
            "target_id": f"{model_name}-{int(cache['sample_ids'][cache_index])}",
            "sample_id": int(cache["sample_ids"][cache_index]),
            "draw": draw,
            "generation_seed": seed,
            "chemistry_group": chemistry_labels(
                cache["chemistry_weights"][cache_index:cache_index + 1],
                cache["chemistry_names"],
            )[0],
            "target_refractive_index": float(cache["C"][cache_index, 0]),
            "target_abbe_number": float(cache["C"][cache_index, 1]),
            "target_mean_dispersion": float(cache["C"][cache_index, 2]),
            "accepted_explicit_recipe": accepted,
            "other_fraction": other_fraction,
            "component_count": int((explicit >= threshold).sum()),
            "sum_error": float(abs(explicit.sum() - 1.0)) if explicit.sum() else 1.0,
            "negative_fraction": float((explicit < 0).mean()),
            "exact_training_duplicate": quantized_key in train_keys,
            "unique_key": np.round(explicit * 500).astype(np.int16).tobytes().hex(),
            "recipe_json": json.dumps(
                {str(name): 100.0 * float(value) for name, value in zip(names, explicit) if value > 0},
                ensure_ascii=False,
                sort_keys=True,
            ),
            "vector_index": len(explicit_vectors),
        }
        rows.append(record)
        explicit_vectors.append(explicit)
    return rows, np.vstack(explicit_vectors)


def attach_forward_scores(
    rows: list[dict],
    vectors: np.ndarray,
    model_dir: Path,
    backend: str,
    forward_python: Path,
    glasspy_data_home: Path,
    unified_cache: dict[str, np.ndarray],
) -> dict:
    valid = np.asarray([row["accepted_explicit_recipe"] for row in rows], dtype=bool)
    valid_indices = np.flatnonzero(valid)
    predicted = np.full((len(rows), 3), np.nan)
    probability = np.full(len(rows), np.nan)
    backend_notice = None

    domain = joblib.load(model_dir / "evaluators/applicability_domain.joblib")
    z = domain["pca"].transform(domain["scale"].transform(vectors[valid]))
    distances = domain["neighbors"].kneighbors(
        z, n_neighbors=1, return_distance=True
    )[0][:, 0]
    all_distances = np.full(len(rows), np.nan)
    all_distances[valid] = distances
    # Exact nearest-neighbour distance in the original composition simplex.
    # This is stricter and more interpretable than exact floating-point novelty.
    training_recipes = unified_cache["X"][unified_cache["split"] == 0]
    nearest_l1_valid = NearestNeighbors(
        n_neighbors=1, metric="manhattan", algorithm="brute", n_jobs=-1
    ).fit(training_recipes).kneighbors(
        vectors[valid], return_distance=True
    )[0][:, 0]
    nearest_training_l1 = np.full(len(rows), np.nan)
    nearest_training_l1[valid] = nearest_l1_valid
    property_scales = {
        model: np.maximum(
            joblib.load(model_dir / model / "condition_scaler.joblib").scale_, 1e-12
        )
        for model in {row["model"] for row in rows}
    }

    if backend == "local":
        forward = joblib.load(model_dir / "evaluators/local_forward.joblib")
        predicted[valid] = forward.predict(vectors[valid])
        backend_label = "training-partition ExtraTrees proxy"
        backend_notice = (
            "Development proxy trained on the shared training partition; not independent validation."
        )
    elif backend == "glassnet":
        recipes = [json.loads(rows[index]["recipe_json"]) for index in valid_indices]
        result, stderr = glasspy_score(recipes, forward_python, glasspy_data_home)
        predicted[valid] = np.asarray([
            [item[name] for name in PROPERTY_NAMES] for item in result["properties"]
        ])
        probability[valid] = np.asarray(result["glass_probability"], dtype=float)
        backend_label = result["backend"]
        backend_notice = result.get("vitrify_notice") or stderr.strip() or None
    elif backend == "none":
        backend_label = "none"
        backend_notice = "Conditional property fidelity was not scored."
    else:
        raise ValueError(f"unsupported forward backend: {backend}")

    for index, row in enumerate(rows):
        target = np.asarray([
            row["target_refractive_index"], row["target_abbe_number"],
            row["target_mean_dispersion"],
        ])
        row["predicted_refractive_index"] = predicted[index, 0]
        row["predicted_abbe_number"] = predicted[index, 1]
        row["predicted_mean_dispersion"] = predicted[index, 2]
        row["glass_probability"] = probability[index]
        row["applicability_distance"] = all_distances[index]
        row["nearest_training_recipe_l1"] = nearest_training_l1[index]
        row["novel_beyond_l1_0.10"] = bool(
            np.isfinite(nearest_training_l1[index])
            and nearest_training_l1[index] > 0.10
        )
        row["inside_training_p95_domain"] = bool(
            np.isfinite(all_distances[index])
            and all_distances[index] <= domain["distance_p95"]
        )
        if np.all(np.isfinite(predicted[index])):
            # Standardize by training-only property scales saved with each model.
            errors = predicted[index] - target
            row["refractive_index_error"] = errors[0]
            row["abbe_number_error"] = errors[1]
            row["mean_dispersion_error"] = errors[2]
            row["standardized_property_error"] = float(
                np.sqrt(np.sum((errors / property_scales[row["model"]]) ** 2))
            )
        else:
            for key in (
                "refractive_index_error", "abbe_number_error",
                "mean_dispersion_error", "standardized_property_error",
            ):
                row[key] = np.nan
        row.pop("vector_index", None)
    return {
        "forward_backend": backend_label,
        "forward_backend_notice": backend_notice,
        "domain_p95": float(domain["distance_p95"]),
        "domain_p99": float(domain["distance_p99"]),
    }


def conditional_target_table(frame: pd.DataFrame) -> pd.DataFrame:
    records = []
    for (model, target_id), group in frame.groupby(["model", "target_id"], sort=False):
        accepted = group[group["accepted_explicit_recipe"]]
        unique_fraction = accepted["unique_key"].nunique() / max(len(accepted), 1)
        vectors = [json.loads(value) for value in accepted["recipe_json"]]
        # Dictionaries have unequal support; align their union for pairwise L1.
        compounds = sorted({name for recipe in vectors for name in recipe})
        matrix = np.asarray([[recipe.get(name, 0.0) / 100.0 for name in compounds] for recipe in vectors])
        diversity = float(pdist(matrix, metric="cityblock").mean()) if len(matrix) > 1 else 0.0
        records.append({
            "model": model, "target_id": target_id, "draws": len(group),
            "accepted_fraction": float(group["accepted_explicit_recipe"].mean()),
            "unique_fraction": float(unique_fraction),
            "novel_fraction": float(1.0 - accepted["exact_training_duplicate"].mean()) if len(accepted) else np.nan,
            "novel_beyond_l1_0.10_fraction": float(accepted["novel_beyond_l1_0.10"].mean()) if len(accepted) else np.nan,
            "nearest_training_recipe_l1_mean": float(accepted["nearest_training_recipe_l1"].mean()) if len(accepted) else np.nan,
            "inside_domain_fraction": float(accepted["inside_training_p95_domain"].mean()) if len(accepted) else np.nan,
            "mean_pairwise_recipe_l1": diversity,
            "standardized_property_error_mean": float(accepted["standardized_property_error"].mean()),
            "standardized_property_error_best": float(accepted["standardized_property_error"].min()),
            "hit_rate_1sigma": float((accepted["standardized_property_error"] <= 1.0).mean()),
            "hit_rate_2sigma": float((accepted["standardized_property_error"] <= 2.0).mean()),
            "glass_probability_mean": float(accepted["glass_probability"].mean()),
        })
    return pd.DataFrame(records)


def bootstrap_mean(
    values: np.ndarray, rng: np.random.Generator, n_bootstrap: int
) -> tuple[float, float, float]:
    values = values[np.isfinite(values)]
    if len(values) == 0:
        return np.nan, np.nan, np.nan
    samples = rng.choice(values, size=(n_bootstrap, len(values)), replace=True).mean(axis=1)
    return float(values.mean()), float(np.quantile(samples, 0.025)), float(np.quantile(samples, 0.975))


def conditional_summary(
    targets: pd.DataFrame, rng: np.random.Generator, n_bootstrap: int
) -> pd.DataFrame:
    metrics = [
        "accepted_fraction", "unique_fraction", "novel_fraction",
        "novel_beyond_l1_0.10_fraction", "nearest_training_recipe_l1_mean",
        "inside_domain_fraction", "mean_pairwise_recipe_l1",
        "standardized_property_error_mean", "standardized_property_error_best",
        "hit_rate_1sigma", "hit_rate_2sigma", "glass_probability_mean",
    ]
    rows = []
    for model, group in targets.groupby("model", sort=False):
        for metric in metrics:
            estimate, low, high = bootstrap_mean(
                group[metric].to_numpy(float), rng, n_bootstrap
            )
            rows.append({
                "model": model, "n_targets": len(group), "metric": metric,
                "estimate": estimate, "ci_low": low, "ci_high": high,
                "ci_method": f"target-cluster bootstrap, {n_bootstrap} resamples",
            })
    return pd.DataFrame(rows)


def latent_interpolation(
    model_dir: Path,
    cache: dict[str, np.ndarray],
    n_targets: int,
    steps: int,
    seed: int,
    threshold: float,
    device: torch.device,
) -> pd.DataFrame:
    model, scaler, _names, checkpoint = load_model(model_dir / "unified", device)
    test_indices = np.flatnonzero(cache["split"] == 2)
    rng = np.random.default_rng(seed + 77)
    chosen = rng.choice(test_indices, size=min(n_targets, len(test_indices)), replace=False)
    conditions = prepare_conditions(scaler, cache, chosen, bool(checkpoint.get("unified")))
    forward = joblib.load(model_dir / "evaluators/local_forward.joblib")
    records = []
    alphas = np.linspace(0.0, 1.0, steps)
    generator = torch.Generator(device=device).manual_seed(seed + 900_000)
    with torch.no_grad():
        for target_number, (cache_index, condition) in enumerate(zip(chosen, conditions)):
            endpoints = torch.randn((2, model.latent_dim), generator=generator, device=device)
            z = torch.stack([(1 - a) * endpoints[0] + a * endpoints[1] for a in alphas])
            c = torch.from_numpy(np.repeat(condition[None, :], steps, axis=0)).float().to(device)
            raw, logits = model.decode(z, c)
            recipes = threshold_recipe(raw.cpu().numpy(), threshold, logits.cpu().numpy())
            properties = forward.predict(recipes)
            endpoint_l1 = float(np.abs(recipes[-1] - recipes[0]).sum())
            path_l1 = float(np.abs(np.diff(recipes, axis=0)).sum())
            for step, alpha in enumerate(alphas):
                target = cache["C"][cache_index]
                records.append({
                    "path": target_number, "step": step, "alpha": alpha,
                    "sample_id": int(cache["sample_ids"][cache_index]),
                    "step_recipe_l1": 0.0 if step == 0 else float(np.abs(recipes[step] - recipes[step - 1]).sum()),
                    "path_length_l1": path_l1,
                    "endpoint_l1": endpoint_l1,
                    "tortuosity": path_l1 / max(endpoint_l1, 1e-12),
                    "predicted_refractive_index": properties[step, 0],
                    "predicted_abbe_number": properties[step, 1],
                    "predicted_mean_dispersion": properties[step, 2],
                    "target_refractive_index": target[0],
                    "target_abbe_number": target[1],
                    "target_mean_dispersion": target[2],
                })
    return pd.DataFrame(records)


def training_history(model_dir: Path, models: Iterable[str]) -> pd.DataFrame:
    frames = []
    for model in models:
        frame = pd.read_csv(model_dir / model / "history.csv")
        frame.insert(0, "model", model)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--models", nargs="*", default=None)
    parser.add_argument("--forward-backend", choices=("glassnet", "local", "none"), default="glassnet")
    parser.add_argument("--forward-python", type=Path, default=DEFAULT_FORWARD_PYTHON)
    parser.add_argument("--glasspy-data-home", type=Path, default=DEFAULT_GLASSPY_DATA)
    parser.add_argument("--targets-per-model", type=int, default=64)
    parser.add_argument("--draws-per-target", type=int, default=8)
    parser.add_argument("--interpolation-targets", type=int, default=24)
    parser.add_argument("--interpolation-steps", type=int, default=21)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--threshold", type=float, default=0.005)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.bootstrap < 100:
        raise ValueError("--bootstrap must be at least 100")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    available = sorted(path.parent.name for path in args.model_dir.glob("*/model.pt"))
    models = args.models or available
    missing = sorted(set(models) - set(available))
    if missing:
        raise FileNotFoundError(f"missing trained hierarchical models: {missing}")
    if "unified" not in models:
        raise ValueError("the publication evaluation requires the unified model")
    if args.device == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)
    rng = np.random.default_rng(args.seed)

    reconstruction_frames, reconstruction_summary_rows, subgroup_rows = [], [], []
    caches = {}
    for model in models:
        cache = load_npz(args.cache_dir / f"{model}.npz")
        caches[model] = cache
        samples, summary, subgroups = reconstruction_evaluation(
            model, args.model_dir / model / "test_predictions.npz", cache,
            args.threshold, rng, args.bootstrap,
        )
        reconstruction_frames.append(samples)
        reconstruction_summary_rows.extend(summary)
        subgroup_rows.extend(subgroups)

    reconstruction = pd.concat(reconstruction_frames, ignore_index=True)
    reconstruction.to_csv(args.output_dir / "source_reconstruction_samples.csv", index=False)
    pd.DataFrame(reconstruction_summary_rows).to_csv(
        args.output_dir / "source_reconstruction_summary.csv", index=False
    )
    pd.DataFrame(subgroup_rows).to_csv(
        args.output_dir / "source_unified_chemistry_subgroups.csv", index=False
    )

    generated_rows, vector_blocks = [], []
    for offset, model in enumerate(models):
        rows, vectors = generate_for_model(
            model, args.model_dir / model, caches[model], args.targets_per_model,
            args.draws_per_target, args.threshold, args.seed + offset * 1009, device,
        )
        generated_rows.extend(rows)
        vector_blocks.append(vectors)
    generated_vectors = np.vstack(vector_blocks)
    backend_report = attach_forward_scores(
        generated_rows, generated_vectors, args.model_dir, args.forward_backend,
        args.forward_python, args.glasspy_data_home, caches["unified"],
    )
    generated = pd.DataFrame(generated_rows)
    generated.to_csv(args.output_dir / "source_conditional_generation_samples.csv", index=False)
    target_summary = conditional_target_table(generated)
    target_summary.to_csv(args.output_dir / "source_conditional_targets.csv", index=False)
    conditional_summary(target_summary, rng, args.bootstrap).to_csv(
        args.output_dir / "source_conditional_summary.csv", index=False
    )

    interpolation = latent_interpolation(
        args.model_dir, caches["unified"], args.interpolation_targets,
        args.interpolation_steps, args.seed, args.threshold, device,
    )
    interpolation.to_csv(args.output_dir / "source_latent_interpolation.csv", index=False)
    training_history(args.model_dir, models).to_csv(
        args.output_dir / "source_training_history.csv", index=False
    )

    audit = {
        "scope": "current hierarchical compound CVAE only",
        "models": models,
        "device": str(device),
        "random_seed": args.seed,
        "bootstrap_resamples": args.bootstrap,
        "presence_and_output_threshold_fraction": args.threshold,
        "targets_per_model_requested": args.targets_per_model,
        "draws_per_target": args.draws_per_target,
        "train_validation_test_split": "shared composition-group split stored in caches; test=2",
        "vocabulary_source": "training partition only",
        "forward_screening": backend_report,
        "limitations": [
            "The available checkpoints represent one training seed; bootstrap intervals quantify test-sample uncertainty, not retraining variability.",
            "GlassNet and the local proxy are screening models, not experimental measurements.",
            "The local forward proxy is used only for latent-path diagnostics and must not be described as independent validation.",
            "Chalcogenide-specific performance cannot be claimed until an eligible chalcogenide expert and sufficient test data exist.",
        ],
        "source_data_files": sorted(path.name for path in args.output_dir.glob("source_*.csv")),
    }
    (args.output_dir / "evaluation_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
