"""Build leakage-controlled fallback forward and applicability evaluators."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.decomposition import PCA
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.neighbors import NearestNeighbors
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


DEFAULT_CACHE = Path(__file__).resolve().parent / "hierarchical_compound_caches/unified.npz"
DEFAULT_OUTPUT = Path("output/hierarchical_compound_cvaes/evaluators")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--trees", type=int, default=300)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with np.load(args.cache, allow_pickle=False) as data:
        x, c, split = data["X"], data["C"], data["split"]
        names = data["condition_names"].astype(str)
    train, test = split == 0, split == 2
    forward = ExtraTreesRegressor(
        n_estimators=args.trees, min_samples_leaf=2,
        random_state=args.seed, n_jobs=-1,
    ).fit(x[train], c[train])
    pred = forward.predict(x[test])
    metrics = {}
    for i, name in enumerate(names):
        metrics[f"{name}_rmse"] = float(mean_squared_error(c[test, i], pred[:, i]) ** 0.5)
        metrics[f"{name}_mae"] = float(mean_absolute_error(c[test, i], pred[:, i]))

    # PCA distance is an applicability-domain diagnostic, not a property model.
    n_components = min(24, x.shape[1] - 1)
    domain = make_pipeline(
        StandardScaler(with_mean=False),
        PCA(n_components=n_components, random_state=args.seed),
        NearestNeighbors(n_neighbors=2, metric="euclidean"),
    )
    # sklearn Pipeline cannot end with a transformer-style NN for transform, so
    # store the fitted projection and neighbor index separately.
    scale = StandardScaler(with_mean=False).fit(x[train])
    pca = PCA(n_components=n_components, random_state=args.seed).fit(scale.transform(x[train]))
    train_z = pca.transform(scale.transform(x[train]))
    neighbors = NearestNeighbors(n_neighbors=2).fit(train_z)
    train_distance = neighbors.kneighbors(train_z, return_distance=True)[0][:, 1]
    bundle = {
        "scale": scale, "pca": pca, "neighbors": neighbors,
        "distance_p95": float(np.quantile(train_distance, 0.95)),
        "distance_p99": float(np.quantile(train_distance, 0.99)),
    }
    joblib.dump(forward, args.output_dir / "local_forward.joblib")
    joblib.dump(bundle, args.output_dir / "applicability_domain.joblib")
    report = {
        "notice": "Fallback forward model uses only the shared global training partition.",
        "test_samples": int(test.sum()), **metrics,
        "domain_distance_p95": bundle["distance_p95"],
        "domain_distance_p99": bundle["distance_p99"],
    }
    (args.output_dir / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
