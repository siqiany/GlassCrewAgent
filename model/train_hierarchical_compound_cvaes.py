"""Train a unified chemistry-conditioned CVAE and overlapping broad experts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset

try:
    from model.train_compound_system_cvaes import (
        SparseCompoundCVAE,
        fit_model,
        predict_reconstruction,
        recipe_metrics,
        set_seed,
        threshold_recipe,
    )
except ModuleNotFoundError:
    from train_compound_system_cvaes import (
        SparseCompoundCVAE,
        fit_model,
        predict_reconstruction,
        recipe_metrics,
        set_seed,
        threshold_recipe,
    )


DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "hierarchical_compound_caches"
DEFAULT_OUTPUT_DIR = Path("output/hierarchical_compound_cvaes")


def loader(c, x, batch_size, shuffle, seed):
    generator = torch.Generator().manual_seed(seed)
    return DataLoader(
        TensorDataset(torch.from_numpy(c).float(), torch.from_numpy(x).float()),
        batch_size=min(batch_size, len(x)), shuffle=shuffle, generator=generator,
    )


def load_cache(path: Path):
    with np.load(path, allow_pickle=False) as data:
        return {name: data[name] for name in data.files}


def model_conditions(cache, scaler, indices, unified, unknown=False):
    optical = scaler.transform(cache["C"][indices]).astype(np.float32)
    if not unified:
        return optical
    weights = cache["chemistry_weights"][indices].astype(np.float32)
    known = np.ones((len(indices), 1), dtype=np.float32)
    if unknown:
        weights = np.zeros_like(weights)
        known.fill(0.0)
    return np.concatenate([optical, weights, known], axis=1)


def train_one(cache_path: Path, args, device):
    cache = load_cache(cache_path)
    name = str(cache["model_name"])
    unified = name == "unified"
    split = cache["split"]
    train_idx, val_idx, test_idx = (
        np.flatnonzero(split == value) for value in (0, 1, 2)
    )
    if min(len(train_idx), len(val_idx), len(test_idx)) == 0:
        raise ValueError(f"{name} has an empty global split")
    set_seed(args.seed)
    scaler = StandardScaler().fit(cache["C"][train_idx])

    c_train_known = model_conditions(cache, scaler, train_idx, unified)
    x_train = cache["X"][train_idx].astype(np.float32)
    if unified:
        # Half of unified training observations carry no chemistry label.  This
        # explicitly teaches the decoder to work when a user supplies only the
        # three target properties.
        c_train_unknown = model_conditions(
            cache, scaler, train_idx, unified=True, unknown=True
        )
        c_train = np.concatenate([c_train_known, c_train_unknown], axis=0)
        x_train = np.concatenate([x_train, x_train], axis=0)
    else:
        c_train = c_train_known
    c_val = model_conditions(cache, scaler, val_idx, unified)
    c_test = model_conditions(cache, scaler, test_idx, unified)

    train_loader = loader(c_train, x_train, args.batch_size, True, args.seed)
    val_loader = loader(c_val, cache["X"][val_idx], args.batch_size, False, args.seed)
    test_loader = loader(c_test, cache["X"][test_idx], args.batch_size, False, args.seed)
    model = SparseCompoundCVAE(
        c_train.shape[1], cache["X"].shape[1], args.latent_dim
    ).to(device)
    history, best_val = fit_model(model, train_loader, val_loader, args, device)
    true, pred, logits = predict_reconstruction(model, test_loader, device)
    pred = threshold_recipe(pred, args.output_threshold, logits)
    metrics = recipe_metrics(true, pred, args.output_threshold)

    # Report category-free reconstruction separately for the unified model.
    if unified:
        unknown_loader = loader(
            model_conditions(cache, scaler, test_idx, True, unknown=True),
            cache["X"][test_idx], args.batch_size, False, args.seed,
        )
        u_true, u_pred, u_logits = predict_reconstruction(model, unknown_loader, device)
        u_pred = threshold_recipe(u_pred, args.output_threshold, u_logits)
        metrics.update({
            f"unknown_chemistry_{key}": value
            for key, value in recipe_metrics(
                u_true, u_pred, args.output_threshold
            ).items()
        })

    run_dir = args.output_dir / name
    run_dir.mkdir(parents=True, exist_ok=True)
    torch.save({
        "state_dict": model.state_dict(), "cond_dim": c_train.shape[1],
        "compound_dim": cache["X"].shape[1], "latent_dim": args.latent_dim,
        "model_name": name, "unified": unified,
        "condition_layout": (
            ["scaled_RefractiveIndex", "scaled_AbbeNum", "scaled_MeanDispersion"]
            + (["oxide_weight", "halide_weight", "chalcogenide_weight", "other_weight", "chemistry_known"] if unified else [])
        ),
    }, run_dir / "model.pt")
    joblib.dump(scaler, run_dir / "condition_scaler.joblib")
    np.savez_compressed(
        run_dir / "test_predictions.npz", true=true, reconstruction=pred,
        test_conditions=cache["C"][test_idx], sample_ids=cache["sample_ids"][test_idx],
    )
    history.to_csv(run_dir / "history.csv", index=False)
    names = cache["compound_names"].astype(str).tolist()
    (run_dir / "compound_names.json").write_text(
        json.dumps(names, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "model": name, "samples": int(len(cache["X"])),
        "n_train_unique": int(len(train_idx)),
        "n_train_effective": int(len(x_train)),
        "n_validation": int(len(val_idx)), "n_test": int(len(test_idx)),
        "compound_outputs": len(names), "best_validation_loss": best_val,
        "epochs_trained": len(history), "seed": args.seed,
        "split_source": "shared_global_composition_group_split", **metrics,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--models", nargs="*", default=None)
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--latent-dim", type=int, default=12)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--patience", type=int, default=15)
    parser.add_argument("--beta-start", type=float, default=1e-4)
    parser.add_argument("--beta-end", type=float, default=1e-2)
    parser.add_argument("--kl-warmup-epochs", type=int, default=50)
    parser.add_argument("--mse-weight", type=float, default=20.0)
    parser.add_argument("--l1-weight", type=float, default=2.0)
    parser.add_argument("--js-weight", type=float, default=2.0)
    parser.add_argument("--presence-weight", type=float, default=0.5)
    parser.add_argument("--presence-threshold", type=float, default=0.005)
    parser.add_argument("--output-threshold", type=float, default=0.005)
    parser.add_argument("--seed", type=int, default=11)
    return parser.parse_args()


def main():
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audit = json.loads((args.cache_dir / "dataset_audit.json").read_text(encoding="utf-8"))
    eligible = audit["eligible_models"]
    selected = args.models or eligible
    invalid = sorted(set(selected) - set(eligible))
    if invalid:
        raise ValueError(f"models do not have eligible caches: {invalid}")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"device={device}; models={selected}")
    summaries = []
    for name in selected:
        print(f"\n=== Training {name} ===", flush=True)
        summary = train_one(args.cache_dir / f"{name}.npz", args, device)
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    pd.DataFrame(summaries).to_csv(args.output_dir / "all_model_summary.csv", index=False)


if __name__ == "__main__":
    main()
