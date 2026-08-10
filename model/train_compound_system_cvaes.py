"""Train one sparse compound-recipe CVAE for every eligible glass system."""

from __future__ import annotations

import argparse
import copy
import json
import random
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import GroupShuffleSplit
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset


DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "compound_system_caches"
DEFAULT_OUTPUT_DIR = Path("output/compound_system_cvaes")


class SparseCompoundCVAE(nn.Module):
    """CVAE with separate compound-presence and positive-amount heads."""

    def __init__(self, cond_dim: int, compound_dim: int, latent_dim: int = 8):
        super().__init__()
        self.cond_dim = cond_dim
        self.compound_dim = compound_dim
        self.latent_dim = latent_dim
        self.encoder = nn.Sequential(
            nn.Linear(cond_dim + compound_dim, 256),
            nn.LeakyReLU(0.1),
            nn.Dropout(0.15),
            nn.Linear(256, 128),
            nn.LeakyReLU(0.1),
            nn.Dropout(0.10),
            nn.Linear(128, 64),
            nn.LeakyReLU(0.1),
        )
        self.mu_head = nn.Linear(64, latent_dim)
        self.logvar_head = nn.Linear(64, latent_dim)
        self.decoder = nn.Sequential(
            nn.Linear(cond_dim + latent_dim, 64),
            nn.LeakyReLU(0.1),
            nn.Linear(64, 128),
            nn.LeakyReLU(0.1),
            nn.Dropout(0.10),
            nn.Linear(128, 256),
            nn.LeakyReLU(0.1),
        )
        self.presence_head = nn.Linear(256, compound_dim)
        self.amount_head = nn.Linear(256, compound_dim)

    def encode(self, x: torch.Tensor, c: torch.Tensor):
        h = self.encoder(torch.cat([x, c], dim=1))
        return self.mu_head(h), self.logvar_head(h).clamp(-12.0, 8.0)

    def decode(self, z: torch.Tensor, c: torch.Tensor):
        h = self.decoder(torch.cat([z, c], dim=1))
        presence_logits = self.presence_head(h)
        positive_amount = nn.functional.softplus(self.amount_head(h)) + 1e-8
        gated = torch.sigmoid(presence_logits) * positive_amount
        composition = gated / gated.sum(dim=1, keepdim=True).clamp_min(1e-8)
        return composition, presence_logits

    def forward(self, x: torch.Tensor, c: torch.Tensor):
        mu, logvar = self.encode(x, c)
        z = mu + torch.randn_like(mu) * torch.exp(0.5 * logvar)
        composition, presence_logits = self.decode(z, c)
        return composition, presence_logits, mu, logvar


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def split_indices(x: np.ndarray, seed: int):
    rounded = np.round(x, 5)
    _, groups = np.unique(rounded, axis=0, return_inverse=True)
    outer = GroupShuffleSplit(n_splits=1, test_size=0.15, random_state=seed)
    train_val, test = next(outer.split(x, groups=groups))
    inner = GroupShuffleSplit(
        n_splits=1, test_size=0.15 / 0.85, random_state=seed + 1
    )
    train_rel, val_rel = next(
        inner.split(x[train_val], groups=groups[train_val])
    )
    return train_val[train_rel], train_val[val_rel], test


def make_loader(c, x, indices, batch_size, shuffle, seed):
    generator = torch.Generator().manual_seed(seed)
    dataset = TensorDataset(
        torch.from_numpy(c[indices]).float(), torch.from_numpy(x[indices]).float()
    )
    return DataLoader(
        dataset, batch_size=min(batch_size, len(dataset)), shuffle=shuffle,
        generator=generator,
    )


def js_divergence(true: torch.Tensor, pred: torch.Tensor) -> torch.Tensor:
    eps = 1e-8
    true = true.clamp_min(eps)
    pred = pred.clamp_min(eps)
    midpoint = 0.5 * (true + pred)
    return 0.5 * (
        (true * (true.log() - midpoint.log())).sum(dim=1)
        + (pred * (pred.log() - midpoint.log())).sum(dim=1)
    ).mean()


def loss_parts(pred, logits, true, mu, logvar, beta, weights):
    presence_true = (true >= weights["presence_threshold"]).float()
    composition_mse = (pred - true).square().sum(dim=1).mean()
    composition_l1 = (pred - true).abs().sum(dim=1).mean()
    js = js_divergence(true, pred)
    presence = nn.functional.binary_cross_entropy_with_logits(logits, presence_true)
    kl = -0.5 * (1 + logvar - mu.square() - logvar.exp()).sum(dim=1).mean()
    total = (
        weights["mse"] * composition_mse
        + weights["l1"] * composition_l1
        + weights["js"] * js
        + weights["presence"] * presence
        + beta * kl
    )
    return total, composition_mse, composition_l1, js, presence, kl


def run_epoch(model, loader, device, beta, weights, optimizer=None):
    training = optimizer is not None
    model.train(training)
    totals = np.zeros(6, dtype=np.float64)
    n = 0
    with torch.enable_grad() if training else torch.no_grad():
        for c_batch, x_batch in loader:
            c_batch, x_batch = c_batch.to(device), x_batch.to(device)
            if training:
                optimizer.zero_grad(set_to_none=True)
            pred, logits, mu, logvar = model(x_batch, c_batch)
            values = loss_parts(pred, logits, x_batch, mu, logvar, beta, weights)
            if training:
                values[0].backward()
                nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                optimizer.step()
            totals += np.asarray([value.item() for value in values]) * len(x_batch)
            n += len(x_batch)
    return totals / max(n, 1)


def fit_model(model, train_loader, val_loader, args, device):
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-5)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, factor=0.5, patience=5
    )
    weights = {
        "mse": args.mse_weight, "l1": args.l1_weight, "js": args.js_weight,
        "presence": args.presence_weight,
        "presence_threshold": args.presence_threshold,
    }
    best_loss, best_state, stale, history = float("inf"), None, 0, []
    for epoch in range(1, args.epochs + 1):
        beta = args.beta_start + (args.beta_end - args.beta_start) * min(
            1.0, (epoch - 1) / max(1, args.kl_warmup_epochs - 1)
        )
        train_values = run_epoch(model, train_loader, device, beta, weights, optimizer)
        val_values = run_epoch(model, val_loader, device, beta, weights)
        scheduler.step(val_values[0])
        row = {"epoch": epoch, "beta": beta, "learning_rate": optimizer.param_groups[0]["lr"]}
        names = ["total", "mse", "l1", "js", "presence", "kl"]
        row.update({f"train_{k}": float(v) for k, v in zip(names, train_values)})
        row.update({f"val_{k}": float(v) for k, v in zip(names, val_values)})
        history.append(row)
        if val_values[0] < best_loss - 1e-6:
            best_loss, best_state, stale = val_values[0], copy.deepcopy(model.state_dict()), 0
        else:
            stale += 1
            if stale >= args.patience:
                break
    if best_state is None:
        raise RuntimeError("training produced no valid validation state")
    model.load_state_dict(best_state)
    return pd.DataFrame(history), float(best_loss)


def threshold_recipe(
    x: np.ndarray,
    threshold: float,
    presence_logits: np.ndarray | None = None,
    min_components: int = 2,
):
    result = np.zeros_like(x)
    for i, row in enumerate(x):
        keep = row >= threshold
        if presence_logits is not None:
            keep &= presence_logits[i] >= 0.0
        if keep.sum() < min_components:
            keep[np.argsort(row)[-min_components:]] = True
        result[i, keep] = row[keep]
        result[i] /= result[i].sum()
    return result


def predict_reconstruction(model, loader, device):
    targets, predictions, logits = [], [], []
    model.eval()
    with torch.no_grad():
        for c_batch, x_batch in loader:
            c_batch, x_batch = c_batch.to(device), x_batch.to(device)
            mu, _ = model.encode(x_batch, c_batch)
            pred, presence_logits = model.decode(mu, c_batch)
            targets.append(x_batch.cpu().numpy())
            predictions.append(pred.cpu().numpy())
            logits.append(presence_logits.cpu().numpy())
    return np.vstack(targets), np.vstack(predictions), np.vstack(logits)


def generate_prior(model, c: np.ndarray, device, draws: int, seed: int):
    generator = torch.Generator(device=device).manual_seed(seed)
    c_tensor = torch.from_numpy(c).float().to(device)
    generated, all_logits = [], []
    model.eval()
    with torch.no_grad():
        for _ in range(draws):
            z = torch.randn(
                (len(c), model.latent_dim), generator=generator, device=device
            )
            x, presence_logits = model.decode(z, c_tensor)
            generated.append(x.cpu().numpy())
            all_logits.append(presence_logits.cpu().numpy())
    return np.stack(generated, axis=1), np.stack(all_logits, axis=1)


def recipe_metrics(true: np.ndarray, pred: np.ndarray, threshold: float):
    true_present = true >= threshold
    pred_present = pred >= threshold
    tp = np.logical_and(true_present, pred_present).sum()
    fp = np.logical_and(~true_present, pred_present).sum()
    fn = np.logical_and(true_present, ~pred_present).sum()
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    midpoint = 0.5 * (true + pred)
    eps = 1e-8
    js = 0.5 * (
        np.sum(true * np.log((true + eps) / (midpoint + eps)), axis=1)
        + np.sum(pred * np.log((pred + eps) / (midpoint + eps)), axis=1)
    )
    return {
        "composition_rmse": float(np.sqrt(np.mean((true - pred) ** 2))),
        "composition_mae": float(np.mean(np.abs(true - pred))),
        "recipe_l1_mean": float(np.mean(np.abs(true - pred).sum(axis=1))),
        "js_divergence_mean": float(js.mean()),
        "presence_precision_micro": float(precision),
        "presence_recall_micro": float(recall),
        "presence_f1_micro": float(2 * precision * recall / max(precision + recall, 1e-12)),
        "true_component_count_mean": float(true_present.sum(axis=1).mean()),
        "pred_component_count_mean": float(pred_present.sum(axis=1).mean()),
        "sum_error_mean": float(np.abs(pred.sum(axis=1) - 1).mean()),
        "negative_fraction": float((pred < 0).mean()),
    }


def train_one(cache_path: Path, args, device):
    with np.load(cache_path, allow_pickle=False) as data:
        c_raw, x_raw = data["C"].astype(np.float32), data["X"].astype(np.float32)
        condition_names = data["condition_names"].astype(str)
        compound_names = data["compound_names"].astype(str)
        system = str(data["system"])
    set_seed(args.seed)
    train_idx, val_idx, test_idx = split_indices(x_raw, args.split_seed)
    scaler = StandardScaler().fit(c_raw[train_idx])
    c_scaled = scaler.transform(c_raw).astype(np.float32)
    train_loader = make_loader(c_scaled, x_raw, train_idx, args.batch_size, True, args.seed)
    val_loader = make_loader(c_scaled, x_raw, val_idx, args.batch_size, False, args.seed)
    test_loader = make_loader(c_scaled, x_raw, test_idx, args.batch_size, False, args.seed)
    model = SparseCompoundCVAE(c_raw.shape[1], x_raw.shape[1], args.latent_dim).to(device)
    history, best_val = fit_model(model, train_loader, val_loader, args, device)

    true, reconstructed, reconstruction_logits = predict_reconstruction(model, test_loader, device)
    reconstructed = threshold_recipe(
        reconstructed, args.output_threshold, reconstruction_logits
    )
    metrics = recipe_metrics(true, reconstructed, args.output_threshold)

    # Independent forward surrogate: recipe -> optical properties. Its error on
    # generated recipes is a proxy for condition fidelity, not experimental proof.
    surrogate = ExtraTreesRegressor(
        n_estimators=300, min_samples_leaf=2, random_state=args.seed, n_jobs=-1
    ).fit(x_raw[train_idx], c_raw[train_idx])
    surrogate_test = surrogate.predict(x_raw[test_idx])
    generated, generated_logits = generate_prior(
        model, c_scaled[test_idx], device, args.prior_draws, args.seed + 1000
    )
    generated = np.stack(
        [
            threshold_recipe(
                generated[:, draw], args.output_threshold, generated_logits[:, draw]
            )
            for draw in range(args.prior_draws)
        ],
        axis=1,
    )
    generated_flat = generated.reshape(-1, x_raw.shape[1])
    target_repeated = np.repeat(c_raw[test_idx], args.prior_draws, axis=0)
    generated_properties = surrogate.predict(generated_flat)
    for i, name in enumerate(condition_names):
        metrics[f"surrogate_test_{name}_rmse"] = float(
            mean_squared_error(c_raw[test_idx, i], surrogate_test[:, i]) ** 0.5
        )
        metrics[f"generated_{name}_rmse_proxy"] = float(
            mean_squared_error(target_repeated[:, i], generated_properties[:, i]) ** 0.5
        )
        metrics[f"generated_{name}_mae_proxy"] = float(
            mean_absolute_error(target_repeated[:, i], generated_properties[:, i])
        )
    if args.prior_draws > 1:
        centroid = generated.mean(axis=1, keepdims=True)
        metrics["generated_within_condition_l1_diversity"] = float(
            np.abs(generated - centroid).sum(axis=2).mean()
        )

    run_dir = args.output_dir / system
    run_dir.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(), "cond_dim": c_raw.shape[1],
            "compound_dim": x_raw.shape[1], "latent_dim": args.latent_dim,
            "system": system,
        },
        run_dir / "model.pt",
    )
    joblib.dump(scaler, run_dir / "condition_scaler.joblib")
    joblib.dump(surrogate, run_dir / "forward_surrogate.joblib")
    np.savez(
        run_dir / "split_indices.npz", train=train_idx, validation=val_idx, test=test_idx
    )
    np.savez_compressed(
        run_dir / "test_predictions.npz", true=true, reconstruction=reconstructed,
        generated=generated, test_conditions=c_raw[test_idx],
    )
    history.to_csv(run_dir / "history.csv", index=False)
    (run_dir / "compound_names.json").write_text(
        json.dumps(compound_names.tolist(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "system": system, "confidence": "exploratory_low_sample" if len(x_raw) < 300 else "standard",
        "samples": len(x_raw), "n_train": len(train_idx), "n_validation": len(val_idx),
        "n_test": len(test_idx), "compound_outputs": len(compound_names),
        "best_validation_loss": best_val, "epochs_trained": len(history),
        "seed": args.seed, "split_seed": args.split_seed,
        **metrics,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--systems", nargs="*", default=None)
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--latent-dim", type=int, default=8)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--patience", type=int, default=12)
    parser.add_argument("--beta-start", type=float, default=1e-4)
    parser.add_argument("--beta-end", type=float, default=1e-2)
    parser.add_argument("--kl-warmup-epochs", type=int, default=40)
    parser.add_argument("--mse-weight", type=float, default=20.0)
    parser.add_argument("--l1-weight", type=float, default=2.0)
    parser.add_argument("--js-weight", type=float, default=2.0)
    parser.add_argument("--presence-weight", type=float, default=0.5)
    parser.add_argument("--presence-threshold", type=float, default=0.005)
    parser.add_argument("--output-threshold", type=float, default=0.005)
    parser.add_argument("--prior-draws", type=int, default=5)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--split-seed", type=int, default=2026)
    return parser.parse_args()


def main():
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audit = json.loads((args.cache_dir / "dataset_audit.json").read_text(encoding="utf-8"))
    candidates = audit["trained_system_candidates"]
    systems = args.systems if args.systems else candidates
    invalid = sorted(set(systems) - set(candidates))
    if invalid:
        raise ValueError(f"systems do not have eligible caches: {invalid}")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"device={device}; systems={systems}")
    summaries = []
    for system in systems:
        print(f"\n=== Training {system} ===")
        summary = train_one(args.cache_dir / f"{system}.npz", args, device)
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    pd.DataFrame(summaries).to_csv(args.output_dir / "all_system_summary.csv", index=False)


if __name__ == "__main__":
    main()
