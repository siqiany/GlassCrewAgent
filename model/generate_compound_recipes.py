"""Generate ranked SciGlass-style mol% recipes from trained system CVAEs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import torch

try:
    from model.train_compound_system_cvaes import SparseCompoundCVAE, threshold_recipe
except ModuleNotFoundError:
    from train_compound_system_cvaes import SparseCompoundCVAE, threshold_recipe


DEFAULT_MODEL_DIR = Path("output/compound_system_cvaes")


def formula_string(names: np.ndarray, recipe: np.ndarray) -> str:
    pairs = [
        (name, 100.0 * float(value))
        for name, value in zip(names, recipe)
        if name != "Other" and value > 0
    ]
    pairs.sort(key=lambda item: item[1], reverse=True)
    return "-".join(f"{value:.2f}{name}" for name, value in pairs) + " (mol%)"


def load_system(system_dir: Path, device):
    checkpoint = torch.load(system_dir / "model.pt", map_location=device, weights_only=False)
    model = SparseCompoundCVAE(
        checkpoint["cond_dim"], checkpoint["compound_dim"], checkpoint["latent_dim"]
    ).to(device)
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    scaler = joblib.load(system_dir / "condition_scaler.joblib")
    surrogate = joblib.load(system_dir / "forward_surrogate.joblib")
    names = np.asarray(json.loads((system_dir / "compound_names.json").read_text(encoding="utf-8")))
    return model, scaler, surrogate, names, checkpoint["system"]


def generate_for_system(system_dir, condition, draws, top_k, threshold, seed, device):
    model, scaler, surrogate, names, system = load_system(system_dir, device)
    c_scaled = scaler.transform(condition.reshape(1, -1)).astype(np.float32)
    c_tensor = torch.from_numpy(np.repeat(c_scaled, draws, axis=0)).to(device)
    generator = torch.Generator(device=device).manual_seed(seed)
    with torch.no_grad():
        z = torch.randn((draws, model.latent_dim), generator=generator, device=device)
        raw, logits = model.decode(z, c_tensor)
    recipes = threshold_recipe(
        raw.cpu().numpy(), threshold, logits.cpu().numpy(), min_components=2
    )
    predicted = surrogate.predict(recipes)
    scale = np.maximum(np.asarray(scaler.scale_), 1e-8)
    scores = np.sqrt(np.sum(((predicted - condition) / scale) ** 2, axis=1))
    order = np.argsort(scores)
    selected, seen = [], set()
    for index in order:
        key = tuple(np.round(recipes[index], 3))
        if key in seen:
            continue
        seen.add(key)
        recipe_dict = {
            name: round(100.0 * float(value), 4)
            for name, value in zip(names, recipes[index]) if value > 0
        }
        selected.append({
            "system": system,
            "condition_score_standardized": float(scores[index]),
            "target": {
                "RefractiveIndex": float(condition[0]), "AbbeNum": float(condition[1]),
                "MeanDispersion": float(condition[2]),
            },
            "forward_proxy": {
                "RefractiveIndex": float(predicted[index, 0]),
                "AbbeNum": float(predicted[index, 1]),
                "MeanDispersion": float(predicted[index, 2]),
            },
            "recipe_mol_percent": recipe_dict,
            "formula": formula_string(names, recipes[index]),
        })
        if len(selected) >= top_k:
            break
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refractive-index", type=float, required=True)
    parser.add_argument("--abbe-number", type=float, required=True)
    parser.add_argument("--mean-dispersion", type=float, required=True)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--system", default="all", help="system name or 'all'")
    parser.add_argument("--draws", type=int, default=1000)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=0.005)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    condition = np.asarray(
        [args.refractive_index, args.abbe_number, args.mean_dispersion], dtype=np.float64
    )
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if args.system == "all":
        system_dirs = sorted(path.parent for path in args.model_dir.glob("*/model.pt"))
    else:
        system_dirs = [args.model_dir / args.system]
    if not system_dirs or any(not path.exists() for path in system_dirs):
        raise FileNotFoundError("requested trained system model was not found")
    results = []
    for offset, system_dir in enumerate(system_dirs):
        results.extend(
            generate_for_system(
                system_dir, condition, args.draws, args.top_k, args.threshold,
                args.seed + offset, device,
            )
        )
    results.sort(key=lambda row: row["condition_score_standardized"])
    payload = {"notice": "Forward-model scores are computational proxies, not experimental validation.", "candidates": results}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
