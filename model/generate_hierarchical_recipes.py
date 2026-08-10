"""Generate with the unified CVAE and all eligible overlapping experts."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import joblib
import numpy as np
import torch

try:
    from model.generate_compound_recipes import formula_string
    from model.train_compound_system_cvaes import SparseCompoundCVAE, threshold_recipe
except ModuleNotFoundError:
    from generate_compound_recipes import formula_string
    from train_compound_system_cvaes import SparseCompoundCVAE, threshold_recipe


DEFAULT_MODEL_DIR = Path("output/hierarchical_compound_cvaes")
DEFAULT_FORWARD_PYTHON = Path("/home/shiqiany/miniconda3/envs/GlassForward/bin/python")
DEFAULT_GLASSPY_DATA = Path("output/glasspy_runtime_data")
CHEMISTRY = {
    "oxide": [1, 0, 0, 0], "halide": [0, 1, 0, 0],
    "chalcogenide": [0, 0, 1, 0], "other": [0, 0, 0, 1],
    "oxide_halide_mixed": [0.5, 0.5, 0, 0],
    "oxide_chalcogenide_mixed": [0.5, 0, 0.5, 0],
    "halide_chalcogenide_mixed": [0, 0.5, 0.5, 0],
}
PROPERTY_NAMES = ["RefractiveIndex", "AbbeNum", "MeanDispersion"]


def load_model(model_dir, device):
    checkpoint = torch.load(model_dir / "model.pt", map_location=device, weights_only=False)
    model = SparseCompoundCVAE(
        checkpoint["cond_dim"], checkpoint["compound_dim"], checkpoint["latent_dim"]
    ).to(device)
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    scaler = joblib.load(model_dir / "condition_scaler.joblib")
    names = np.asarray(json.loads((model_dir / "compound_names.json").read_text(encoding="utf-8")))
    return model, scaler, names, checkpoint


def conditioning(scaler, target, draws, checkpoint, chemistry):
    optical = scaler.transform(target.reshape(1, -1)).astype(np.float32)
    optical = np.repeat(optical, draws, axis=0)
    if not checkpoint.get("unified", False):
        return optical
    if chemistry is None:
        weights, known = np.zeros(4, dtype=np.float32), 0.0
    else:
        weights, known = np.asarray(CHEMISTRY[chemistry], dtype=np.float32), 1.0
    extra = np.repeat(np.r_[weights, known].reshape(1, -1), draws, axis=0)
    return np.concatenate([optical, extra], axis=1)


def generate_one(model_dir, target, draws, threshold, seed, device, chemistry=None):
    model, scaler, names, checkpoint = load_model(model_dir, device)
    c = conditioning(scaler, target, draws, checkpoint, chemistry)
    generator = torch.Generator(device=device).manual_seed(seed)
    with torch.no_grad():
        z = torch.randn((draws, model.latent_dim), generator=generator, device=device)
        raw, logits = model.decode(z, torch.from_numpy(c).to(device))
    recipes = threshold_recipe(raw.cpu().numpy(), threshold, logits.cpu().numpy())
    rows = []
    for recipe in recipes:
        other = float(recipe[names == "Other"].sum())
        explicit = recipe.copy()
        explicit[names == "Other"] = 0
        if other > 0.10 or explicit.sum() <= 0:
            continue
        explicit /= explicit.sum()
        rows.append({
            "source_model": str(checkpoint["model_name"]),
            "unified_chemistry_condition": chemistry or "unspecified",
            "recipe_vector": explicit,
            "recipe": {name: 100.0 * float(value) for name, value in zip(names, explicit) if value > 0},
            "formula": formula_string(names, explicit),
            "other_fraction_before_renormalization": other,
            "scaler_scale": np.asarray(scaler.scale_, dtype=float),
        })
    return rows, names


def deduplicate(rows):
    unique = {}
    for row in rows:
        key = tuple(np.round(row["recipe_vector"] * 500).astype(int))
        previous = unique.get(key)
        if previous is None or row["other_fraction_before_renormalization"] < previous["other_fraction_before_renormalization"]:
            unique[key] = row
    return list(unique.values())


def glasspy_score(recipes, python_path: Path, data_home: Path):
    worker = Path(__file__).resolve().parent / "glasspy_forward_worker.py"
    if not python_path.exists():
        raise FileNotFoundError(f"GlassPy Python not found: {python_path}")
    with tempfile.TemporaryDirectory() as tmp:
        input_path, output_path = Path(tmp) / "input.json", Path(tmp) / "output.json"
        input_path.write_text(json.dumps({"recipes": recipes}), encoding="utf-8")
        environment = os.environ.copy()
        environment["XDG_DATA_HOME"] = str(data_home.resolve())
        completed = subprocess.run(
            [str(python_path), str(worker), "--input", str(input_path), "--output", str(output_path)],
            check=True, capture_output=True, text=True, env=environment,
        )
        return json.loads(output_path.read_text(encoding="utf-8")), completed.stderr


def local_score(vectors, evaluator_dir):
    forward = joblib.load(evaluator_dir / "local_forward.joblib")
    domain = joblib.load(evaluator_dir / "applicability_domain.joblib")
    predicted = forward.predict(vectors)
    z = domain["pca"].transform(domain["scale"].transform(vectors))
    distance = domain["neighbors"].kneighbors(z, n_neighbors=1, return_distance=True)[0][:, 0]
    return predicted, distance, domain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refractive-index", type=float, required=True)
    parser.add_argument("--abbe-number", type=float, required=True)
    parser.add_argument("--mean-dispersion", type=float, required=True)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--chemistry", choices=list(CHEMISTRY), default=None)
    parser.add_argument("--draws-per-model", type=int, default=1000)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--threshold", type=float, default=0.005)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--forward-python", type=Path, default=DEFAULT_FORWARD_PYTHON)
    parser.add_argument("--glasspy-data-home", type=Path, default=DEFAULT_GLASSPY_DATA)
    parser.add_argument("--allow-local-fallback", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    target = np.asarray([args.refractive_index, args.abbe_number, args.mean_dispersion])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    available = sorted(path.parent for path in args.model_dir.glob("*/model.pt"))
    if args.chemistry:
        allowed = {"unified", args.chemistry}
        available = [p for p in available if p.name in allowed]
    if not available:
        raise FileNotFoundError("no requested hierarchical CVAE models were found")
    rows, reference_names = [], None
    for offset, model_dir in enumerate(available):
        chemistry = args.chemistry if model_dir.name == "unified" else None
        generated, names = generate_one(
            model_dir, target, args.draws_per_model, args.threshold,
            args.seed + offset, device, chemistry,
        )
        if reference_names is not None and not np.array_equal(names, reference_names):
            raise ValueError("trained models do not share the global compound vocabulary")
        reference_names = names
        rows.extend(generated)
    rows = deduplicate(rows)
    if not rows:
        raise RuntimeError("all generated recipes were rejected by explicit-vocabulary coverage")

    recipes = [row["recipe"] for row in rows]
    backend_notice = None
    try:
        scored, stderr = glasspy_score(
            recipes, args.forward_python, args.glasspy_data_home
        )
        predicted = np.asarray([[r[name] for name in PROPERTY_NAMES] for r in scored["properties"]])
        probability = np.asarray(scored["glass_probability"])
        backend = scored["backend"]
        backend_notice = scored.get("vitrify_notice")
        _local_prediction, domain_distance, domain = local_score(
            np.vstack([r["recipe_vector"] for r in rows]),
            args.model_dir / "evaluators",
        )
    except (FileNotFoundError, subprocess.CalledProcessError, KeyError, ValueError) as error:
        detail = str(error)
        if isinstance(error, subprocess.CalledProcessError):
            detail = (error.stderr or error.stdout or detail).strip()
        if not args.allow_local_fallback:
            raise RuntimeError(
                "GlassNet/VITRIFY unavailable; rerun after preparing GlassForward "
                f"or explicitly use --allow-local-fallback. Detail: {detail}"
            ) from error
        evaluator_dir = args.model_dir / "evaluators"
        predicted, domain_distance, domain = local_score(
            np.vstack([r["recipe_vector"] for r in rows]), evaluator_dir
        )
        probability = np.full(len(rows), np.nan)
        backend = "leakage-controlled local ExtraTrees fallback"
        backend_notice = detail

    scales = np.maximum(np.asarray(rows[0]["scaler_scale"]), 1e-8)
    property_error = np.sqrt(np.sum(((predicted - target) / scales) ** 2, axis=1))
    complexity = np.asarray([len(row["recipe"]) for row in rows], dtype=float)
    glass_penalty = np.where(np.isfinite(probability), 2.0 * (1.0 - probability), 0.0)
    domain_penalty = np.where(np.isfinite(domain_distance), domain_distance, 0.0)
    total = property_error + glass_penalty + 0.02 * np.maximum(complexity - 6, 0) + domain_penalty
    order = np.argsort(total)[: args.top_k]
    candidates = []
    for rank, index in enumerate(order, 1):
        row = rows[index]
        candidates.append({
            "rank": rank, "source_model": row["source_model"],
            "unified_chemistry_condition": row["unified_chemistry_condition"],
            "formula": row["formula"], "recipe_mol_percent": row["recipe"],
            "forward_prediction": dict(zip(PROPERTY_NAMES, predicted[index].astype(float))),
            "glass_formation_probability": None if not np.isfinite(probability[index]) else float(probability[index]),
            "applicability_distance": None if not np.isfinite(domain_distance[index]) else float(domain_distance[index]),
            "property_error_standardized": float(property_error[index]),
            "total_ranking_score": float(total[index]),
        })
    payload = {
        "target": dict(zip(PROPERTY_NAMES, target.astype(float))),
        "models_queried": [p.name for p in available],
        "candidates_after_deduplication": len(rows),
        "forward_backend": backend, "backend_notice": backend_notice,
        "scientific_notice": "GlassNet is pretrained on SciGlass and is a screening model, not independent experimental validation.",
        "candidates": candidates,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
