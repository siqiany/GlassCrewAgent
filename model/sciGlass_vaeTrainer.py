"""Train and evaluate the SciGlass CVAE with a leakage-free held-out test set."""

from __future__ import annotations

import argparse
import copy
import json
import random
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset

try:
    from model.dataprocess import DEFAULT_CACHE, load_cache
except ModuleNotFoundError:  # supports: python model/sciGlass_vaeTrainer.py
    from dataprocess import DEFAULT_CACHE, load_cache


class CVAE(nn.Module):
    def __init__(self, cond_dim: int, output_dim: int, latent_dim: int = 10):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Linear(output_dim + cond_dim, 128), nn.LeakyReLU(0.2), nn.Dropout(0.2),
            nn.Linear(128, 64), nn.LeakyReLU(0.2), nn.Dropout(0.2),
            nn.Linear(64, 32), nn.LeakyReLU(0.2),
        )
        self.fc_mu = nn.Linear(32, latent_dim)
        self.fc_logvar = nn.Linear(32, latent_dim)
        self.decoder_trunk = nn.Sequential(
            nn.Linear(latent_dim + cond_dim, 64), nn.LeakyReLU(0.2), nn.Dropout(0.2),
            nn.Linear(64, 128), nn.LeakyReLU(0.2), nn.Dropout(0.2),
            nn.Linear(128, 64), nn.LeakyReLU(0.2),
        )
        self.composition_head = nn.Linear(64, output_dim - 1)
        self.property_head = nn.Linear(64, 1)

    def encode(self, x: torch.Tensor, c: torch.Tensor):
        h = self.encoder(torch.cat([x, c], dim=1))
        return self.fc_mu(h), self.fc_logvar(h)

    def decode(self, z: torch.Tensor, c: torch.Tensor):
        h = self.decoder_trunk(torch.cat([z, c], dim=1))
        composition = torch.softmax(self.composition_head(h), dim=1)
        tg = self.property_head(h)
        return torch.cat([composition, tg], dim=1)

    def forward(self, x: torch.Tensor, c: torch.Tensor):
        mu, logvar = self.encode(x, c)
        std = torch.exp(0.5 * logvar)
        z = mu + torch.randn_like(std) * std
        return self.decode(z, c), mu, logvar


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def composition_groups(x_raw: np.ndarray, decimals: int = 5) -> np.ndarray:
    """Group identical elemental compositions so they cannot cross splits."""
    compositions = np.round(x_raw[:, :-1], decimals=decimals)
    _, groups = np.unique(compositions, axis=0, return_inverse=True)
    return groups


def split_indices(x_raw: np.ndarray, seed: int):
    groups = composition_groups(x_raw)
    outer = GroupShuffleSplit(n_splits=1, test_size=0.15, random_state=seed)
    train_val_idx, test_idx = next(outer.split(x_raw, groups=groups))
    # 15 / 85 of the remaining data gives approximately 15% validation overall.
    inner = GroupShuffleSplit(n_splits=1, test_size=0.15 / 0.85, random_state=seed + 1)
    train_rel, val_rel = next(
        inner.split(x_raw[train_val_idx], groups=groups[train_val_idx])
    )
    return train_val_idx[train_rel], train_val_idx[val_rel], test_idx


def make_loader(c, x, indices, batch_size, shuffle, seed):
    dataset = TensorDataset(
        torch.from_numpy(c[indices]).float(), torch.from_numpy(x[indices]).float()
    )
    generator = torch.Generator().manual_seed(seed)
    return DataLoader(dataset, batch_size=batch_size, shuffle=shuffle, generator=generator)


class CompositionTgScaler:
    """Leave fractions physical and standardize only the continuous Tg target."""

    def fit(self, x):
        self.tg_mean_ = float(np.mean(x[:, -1]))
        self.tg_scale_ = float(np.std(x[:, -1]))
        if self.tg_scale_ == 0:
            self.tg_scale_ = 1.0
        return self

    def transform(self, x):
        result = np.asarray(x, dtype=np.float32).copy()
        result[:, -1] = (result[:, -1] - self.tg_mean_) / self.tg_scale_
        return result

    def inverse_transform(self, x):
        result = np.asarray(x, dtype=np.float32).copy()
        result[:, -1] = result[:, -1] * self.tg_scale_ + self.tg_mean_
        return result


def loss_parts(recon, x, mu, logvar, beta, composition_weight):
    composition_loss = nn.functional.mse_loss(
        recon[:, :-1], x[:, :-1], reduction="sum"
    )
    property_loss = nn.functional.mse_loss(
        recon[:, -1], x[:, -1], reduction="sum"
    )
    recon_loss = composition_weight * composition_loss + property_loss
    kl_loss = -0.5 * torch.sum(1 + logvar - mu.square() - logvar.exp())
    return recon_loss + beta * kl_loss, recon_loss, kl_loss


def run_epoch(model, loader, device, beta, composition_weight, optimizer=None):
    training = optimizer is not None
    model.train(training)
    totals = np.zeros(3, dtype=np.float64)
    n = 0
    context = torch.enable_grad() if training else torch.no_grad()
    with context:
        for c_batch, x_batch in loader:
            c_batch, x_batch = c_batch.to(device), x_batch.to(device)
            if training:
                optimizer.zero_grad(set_to_none=True)
            recon, mu, logvar = model(x_batch, c_batch)
            values = loss_parts(recon, x_batch, mu, logvar, beta, composition_weight)
            if training:
                values[0].backward()
                optimizer.step()
            totals += [value.item() for value in values]
            n += len(x_batch)
    return totals / n


def train(model, train_loader, val_loader, device, epochs, lr, patience, beta_start, beta_end, composition_weight):
    optimizer = optim.Adam(model.parameters(), lr=lr)
    scheduler = optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", patience=5, factor=0.5)
    history = []
    best_loss, best_state, stale = float("inf"), None, 0
    for epoch in range(1, epochs + 1):
        beta = beta_start + (beta_end - beta_start) * min(1.0, (epoch - 1) / max(1, epochs - 1))
        train_values = run_epoch(model, train_loader, device, beta, composition_weight, optimizer)
        val_values = run_epoch(model, val_loader, device, beta, composition_weight)
        scheduler.step(val_values[0])
        history.append({
            "epoch": epoch, "beta": beta,
            "train_loss": train_values[0], "train_recon": train_values[1], "train_kl": train_values[2],
            "val_loss": val_values[0], "val_recon": val_values[1], "val_kl": val_values[2],
        })
        print(f"epoch={epoch:03d} train={train_values[0]:.5f} val={val_values[0]:.5f}")
        if val_values[0] < best_loss - 1e-8:
            best_loss, best_state, stale = val_values[0], copy.deepcopy(model.state_dict()), 0
        else:
            stale += 1
            if stale >= patience:
                print(f"Early stopping at epoch {epoch}; restoring best validation model")
                break
    model.load_state_dict(best_state)
    return pd.DataFrame(history), best_loss


def reconstruct(model, loader, device, scaler_x):
    predictions, targets = [], []
    model.eval()
    with torch.no_grad():
        for c_batch, x_batch in loader:
            c_batch, x_batch = c_batch.to(device), x_batch.to(device)
            mu, _ = model.encode(x_batch, c_batch)
            predictions.append(model.decode(mu, c_batch).cpu().numpy())
            targets.append(x_batch.cpu().numpy())
    pred = scaler_x.inverse_transform(np.vstack(predictions))
    true = scaler_x.inverse_transform(np.vstack(targets))
    return true, pred


def feature_metrics(true, pred, names):
    rows = []
    for i, name in enumerate(names):
        rows.append({
            "feature": name,
            "rmse": mean_squared_error(true[:, i], pred[:, i]) ** 0.5,
            "mae": mean_absolute_error(true[:, i], pred[:, i]),
            "r2": r2_score(true[:, i], pred[:, i]),
        })
    return pd.DataFrame(rows)


def scientific_summary(true, pred, baseline_pred):
    """Metrics that remain interpretable for sparse elemental compositions."""
    true_elements, pred_elements = true[:, :-1], pred[:, :-1]
    base_elements = baseline_pred[:, :-1]
    return {
        "test_tg_rmse": float(mean_squared_error(true[:, -1], pred[:, -1]) ** 0.5),
        "test_tg_mae": float(mean_absolute_error(true[:, -1], pred[:, -1])),
        "test_tg_r2": float(r2_score(true[:, -1], pred[:, -1])),
        "baseline_tg_rmse": float(mean_squared_error(true[:, -1], baseline_pred[:, -1]) ** 0.5),
        "test_composition_rmse": float(np.sqrt(np.mean((true_elements - pred_elements) ** 2))),
        "test_composition_mae": float(np.mean(np.abs(true_elements - pred_elements))),
        "baseline_composition_rmse": float(np.sqrt(np.mean((true_elements - base_elements) ** 2))),
        "test_composition_variance_weighted_r2": float(
            r2_score(true_elements, pred_elements, multioutput="variance_weighted")
        ),
        "test_negative_element_fraction": float(np.mean(pred_elements < 0)),
        "test_mean_absolute_sum_error": float(
            np.mean(np.abs(pred_elements.sum(axis=1) - true_elements.sum(axis=1)))
        ),
    }


def plot_history(history: pd.DataFrame, path: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for ax, metric, title in zip(axes, ["loss", "recon", "kl"], ["Total loss", "Reconstruction", "KL divergence"]):
        ax.plot(history["epoch"], history[f"train_{metric}"], label="train")
        ax.plot(history["epoch"], history[f"val_{metric}"], label="validation")
        ax.set(xlabel="Epoch", ylabel="Loss", title=title)
        ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def run_experiment(args, seed, c_raw, x_raw, condition_names, output_names, device):
    set_seed(seed)
    train_idx, val_idx, test_idx = split_indices(x_raw, args.split_seed)
    scaler_c, scaler_x = StandardScaler(), CompositionTgScaler()
    scaler_c.fit(c_raw[train_idx])
    scaler_x.fit(x_raw[train_idx])
    c = scaler_c.transform(c_raw).astype(np.float32)
    x = scaler_x.transform(x_raw).astype(np.float32)

    train_loader = make_loader(c, x, train_idx, args.batch_size, True, seed)
    val_loader = make_loader(c, x, val_idx, args.batch_size, False, seed)
    test_loader = make_loader(c, x, test_idx, args.batch_size, False, seed)
    model = CVAE(c.shape[1], x.shape[1], args.latent_dim).to(device)
    history, best_val = train(
        model, train_loader, val_loader, device, args.epochs, args.lr,
        args.patience, args.beta_start, args.beta_end, args.composition_weight,
    )
    true, pred = reconstruct(model, test_loader, device, scaler_x)
    metrics = feature_metrics(true, pred, output_names)
    baseline_pred = np.broadcast_to(x_raw[train_idx].mean(axis=0), true.shape)

    run_dir = args.output_dir / f"seed_{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "cond_dim": c.shape[1], "output_dim": x.shape[1], "latent_dim": args.latent_dim}, run_dir / "model.pt")
    joblib.dump(scaler_c, run_dir / "condition_scaler.joblib")
    joblib.dump(
        {"type": "composition_tg", "tg_mean": scaler_x.tg_mean_, "tg_scale": scaler_x.tg_scale_},
        run_dir / "output_scaler.joblib",
    )
    np.savez(run_dir / "split_indices.npz", train=train_idx, validation=val_idx, test=test_idx)
    history.to_csv(run_dir / "history.csv", index=False)
    metrics.to_csv(run_dir / "test_metrics_by_feature.csv", index=False)
    plot_history(history, run_dir / "training_history.png")
    summary = {
        "seed": seed, "split_seed": args.split_seed,
        "n_train": len(train_idx), "n_validation": len(val_idx), "n_test": len(test_idx),
        "best_validation_loss": best_val,
        "beta_start": args.beta_start, "beta_end": args.beta_end,
        "composition_weight": args.composition_weight,
        "test_macro_rmse": float(metrics.rmse.mean()),
        "test_macro_mae": float(metrics.mae.mean()),
        "test_macro_r2": float(metrics.r2.mean()),
        "condition_names": condition_names.tolist(),
    }
    summary.update(scientific_summary(true, pred, baseline_pred))
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary, metrics.assign(seed=seed)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output-dir", type=Path, default=Path("output/cvae_final_evaluation"))
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--latent-dim", type=int, default=2)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--beta-start", type=float, default=0.01)
    parser.add_argument("--beta-end", type=float, default=0.10)
    parser.add_argument("--composition-weight", type=float, default=50.0)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--split-seed", type=int, default=2026)
    parser.add_argument("--seeds", type=int, nargs="+", default=[11, 22, 33, 44, 55])
    return parser.parse_args()


def main():
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    c_raw, x_raw, condition_names, output_names = load_cache(args.cache)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"device={device}, samples={len(c_raw)}, conditions={c_raw.shape[1]}, outputs={x_raw.shape[1]}")
    summaries, all_metrics = [], []
    for seed in args.seeds:
        summary, metrics = run_experiment(args, seed, c_raw, x_raw, condition_names, output_names, device)
        summaries.append(summary)
        all_metrics.append(metrics)
    pd.DataFrame(summaries).to_csv(args.output_dir / "run_summary.csv", index=False)
    combined = pd.concat(all_metrics, ignore_index=True)
    combined.to_csv(args.output_dir / "all_test_metrics.csv", index=False)
    aggregate = combined.groupby("feature")[["rmse", "mae", "r2"]].agg(["mean", "std"])
    aggregate.to_csv(args.output_dir / "paper_metrics_mean_std.csv")
    print(pd.DataFrame(summaries).to_string(index=False))


if __name__ == "__main__":
    main()
