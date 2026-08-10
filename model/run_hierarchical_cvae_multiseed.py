"""Run reproducibility training for the current hierarchical compound CVAE.

Every training seed is written to an isolated directory while the cached global
composition-group split remains fixed.  Completed seeds are resumable, and the
aggregate tables report between-training-run variability rather than treating
test samples as independent retraining experiments.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import t


ROOT = Path(__file__).resolve().parents[1]
TRAIN_SCRIPT = Path(__file__).with_name("train_hierarchical_compound_cvaes.py")
DEFAULT_CACHE_DIR = Path(__file__).with_name("hierarchical_compound_caches")
DEFAULT_OUTPUT_DIR = ROOT / "output/hierarchical_compound_cvae_multiseed"
DEFAULT_SEEDS = (11, 22, 33, 44, 55)
REQUIRED_ARTIFACTS = (
    "model.pt",
    "condition_scaler.joblib",
    "test_predictions.npz",
    "history.csv",
    "compound_names.json",
    "summary.json",
)


def seed_is_complete(seed_dir: Path, models: list[str]) -> bool:
    summary_path = seed_dir / "all_model_summary.csv"
    if not summary_path.exists():
        return False
    try:
        summary = pd.read_csv(summary_path)
    except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError):
        return False
    if set(summary.get("model", [])) != set(models):
        return False
    return all(
        model_is_complete(seed_dir, model)
        for model in models
    )


def model_is_complete(seed_dir: Path, model: str) -> bool:
    model_dir = seed_dir / model
    if not all((model_dir / artifact).exists() for artifact in REQUIRED_ARTIFACTS):
        return False
    try:
        summary = json.loads((model_dir / "summary.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return summary.get("model") == model


def rebuild_seed_summary(seed_dir: Path, models: list[str]) -> pd.DataFrame:
    rows = [
        json.loads((seed_dir / model / "summary.json").read_text(encoding="utf-8"))
        for model in models
    ]
    frame = pd.DataFrame(rows)
    frame.to_csv(seed_dir / "all_model_summary.csv", index=False)
    return frame


def aggregate_seed_summaries(frames: list[pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    if not frames:
        raise ValueError("no completed seed summaries were found")
    runs = pd.concat(frames, ignore_index=True)
    identifier_columns = {
        "model", "seed", "split_source", "samples", "n_train_unique",
        "n_train_effective", "n_validation", "n_test", "compound_outputs",
        "epochs_trained",
    }
    metric_columns = [
        column for column in runs.select_dtypes(include=[np.number]).columns
        if column not in identifier_columns
    ]
    rows: list[dict] = []
    for model, group in runs.groupby("model", sort=True):
        for metric in metric_columns:
            values = group[metric].dropna().astype(float).to_numpy()
            if not len(values):
                continue
            mean = float(values.mean())
            sd = float(values.std(ddof=1)) if len(values) > 1 else float("nan")
            if len(values) > 1:
                margin = float(t.ppf(0.975, len(values) - 1) * sd / np.sqrt(len(values)))
                ci_low, ci_high = mean - margin, mean + margin
            else:
                ci_low = ci_high = float("nan")
            rows.append({
                "model": model,
                "metric": metric,
                "n_seeds": int(len(values)),
                "mean": mean,
                "sd": sd,
                "ci_low": ci_low,
                "ci_high": ci_high,
                "ci_method": "two-sided 95% Student-t interval across training seeds",
            })
    return runs.sort_values(["model", "seed"]), pd.DataFrame(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--models", nargs="*", default=None)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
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
    parser.add_argument("--force", action="store_true", help="retrain completed seeds")
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-delay", type=float, default=10.0)
    parser.add_argument(
        "--dry-run", action="store_true", help="validate and print commands only"
    )
    return parser.parse_args()


def training_command(args: argparse.Namespace, seed: int, seed_dir: Path, models: list[str]) -> list[str]:
    command = [
        sys.executable, str(TRAIN_SCRIPT),
        "--cache-dir", str(args.cache_dir),
        "--output-dir", str(seed_dir),
        "--models", *models,
        "--epochs", str(args.epochs),
        "--batch-size", str(args.batch_size),
        "--latent-dim", str(args.latent_dim),
        "--lr", str(args.lr),
        "--patience", str(args.patience),
        "--beta-start", str(args.beta_start),
        "--beta-end", str(args.beta_end),
        "--kl-warmup-epochs", str(args.kl_warmup_epochs),
        "--mse-weight", str(args.mse_weight),
        "--l1-weight", str(args.l1_weight),
        "--js-weight", str(args.js_weight),
        "--presence-weight", str(args.presence_weight),
        "--presence-threshold", str(args.presence_threshold),
        "--output-threshold", str(args.output_threshold),
        "--seed", str(seed),
    ]
    return command


def main() -> None:
    args = parse_args()
    if len(set(args.seeds)) != len(args.seeds):
        raise ValueError("--seeds must not contain duplicates")
    audit_path = args.cache_dir / "dataset_audit.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    eligible = list(audit["eligible_models"])
    models = args.models or eligible
    invalid = sorted(set(models) - set(eligible))
    if invalid:
        raise ValueError(f"models do not have eligible caches: {invalid}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    completed_frames: list[pd.DataFrame] = []
    statuses: list[dict] = []
    for seed in args.seeds:
        seed_dir = args.output_dir / f"seed_{seed}"
        complete = seed_is_complete(seed_dir, models)
        if complete and not args.force:
            print(f"seed={seed}: complete; reusing artifacts", flush=True)
            status = "reused"
        elif args.dry_run:
            for model in models:
                print(" ".join(training_command(args, seed, seed_dir, [model])), flush=True)
            status = "dry_run"
        else:
            print(f"seed={seed}: starting isolated training", flush=True)
            seed_dir.mkdir(parents=True, exist_ok=True)
            for model in models:
                if model_is_complete(seed_dir, model) and not args.force:
                    print(f"seed={seed}; model={model}: complete; reusing", flush=True)
                    continue
                command = training_command(args, seed, seed_dir, [model])
                for attempt in range(args.retries + 1):
                    try:
                        subprocess.run(command, cwd=ROOT, check=True)
                        break
                    except subprocess.CalledProcessError:
                        if attempt >= args.retries:
                            raise
                        print(
                            f"seed={seed}; model={model}: process failed; "
                            f"retry {attempt + 1}/{args.retries} after {args.retry_delay:g}s",
                            flush=True,
                        )
                        time.sleep(args.retry_delay)
                if not model_is_complete(seed_dir, model):
                    raise RuntimeError(
                        f"seed={seed}; model={model} finished without required artifacts"
                    )
                # Give the Windows CUDA driver time to release the previous
                # process context before the next model starts.
                if args.retry_delay > 0:
                    time.sleep(min(args.retry_delay, 10.0))
            rebuild_seed_summary(seed_dir, models)
            if not seed_is_complete(seed_dir, models):
                raise RuntimeError(f"seed={seed} finished without all required artifacts")
            status = "trained"
        statuses.append({"seed": seed, "status": status, "output_dir": str(seed_dir)})
        if status != "dry_run":
            completed_frames.append(pd.read_csv(seed_dir / "all_model_summary.csv"))

    pd.DataFrame(statuses).to_csv(args.output_dir / "run_status.csv", index=False)
    if completed_frames:
        runs, aggregate = aggregate_seed_summaries(completed_frames)
        runs.to_csv(args.output_dir / "source_multiseed_runs.csv", index=False)
        aggregate.to_csv(args.output_dir / "source_multiseed_summary.csv", index=False)
    run_audit = {
        "scope": "current hierarchical compound CVAE only",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "cache_audit": str(audit_path.resolve()),
        "split_seed": audit.get("split_seed"),
        "models": models,
        "training_seeds": args.seeds,
        "epochs_max": args.epochs,
        "fixed_split_across_seeds": True,
        "uncertainty_unit": "independent complete training seed",
        "interval": "two-sided 95% Student-t interval across seeds",
        "note": "Five seeds estimate optimization variability; experimental validation remains separate.",
    }
    (args.output_dir / "multiseed_audit.json").write_text(
        json.dumps(run_audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
