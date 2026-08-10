"""Regression tests for the current hierarchical-CVAE evaluation pipeline."""

from pathlib import Path

import numpy as np

from model.evaluate_hierarchical_cvae import (
    aggregate_reconstruction,
    chemistry_labels,
    js_per_sample,
    reconstruction_arrays,
)


ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "output/hierarchical_compound_cvaes"
CACHE_DIR = ROOT / "model/hierarchical_compound_caches"


def test_js_divergence_identity_and_symmetry():
    left = np.asarray([[0.7, 0.3], [0.2, 0.8]], dtype=float)
    right = np.asarray([[0.6, 0.4], [0.9, 0.1]], dtype=float)
    assert np.allclose(js_per_sample(left, left), 0.0, atol=1e-12)
    assert np.allclose(js_per_sample(left, right), js_per_sample(right, left))
    assert np.all(js_per_sample(left, right) >= 0)


def test_reconstruction_metrics_have_expected_support_counts():
    true = np.asarray([[0.8, 0.2, 0.0], [0.0, 0.7, 0.3]])
    pred = np.asarray([[0.75, 0.0, 0.25], [0.0, 0.6, 0.4]])
    arrays = reconstruction_arrays(true, pred, threshold=0.1)
    metrics = aggregate_reconstruction(arrays)
    assert arrays["tp"].tolist() == [1, 2]
    assert arrays["fp"].tolist() == [1, 0]
    assert arrays["fn"].tolist() == [1, 0]
    assert np.isclose(metrics["presence_precision"], 3 / 4)
    assert np.isclose(metrics["presence_recall"], 3 / 4)
    assert np.isclose(metrics["presence_f1"], 3 / 4)


def test_mixed_chemistry_labels_are_explicit():
    weights = np.asarray([[0.8, 0.2, 0, 0], [0.9, 0.1, 0, 0]])
    names = np.asarray(["oxide", "halide", "chalcogenide", "other"])
    labels = chemistry_labels(weights, names)
    assert labels.tolist() == ["mixed: oxide+halide", "oxide"]


def test_deployed_artifacts_share_vocabulary_and_group_held_out_test():
    vocabularies = []
    for checkpoint in sorted(MODEL_DIR.glob("*/model.pt")):
        model = checkpoint.parent.name
        cache_path = CACHE_DIR / f"{model}.npz"
        prediction_path = checkpoint.parent / "test_predictions.npz"
        assert cache_path.exists(), model
        assert prediction_path.exists(), model
        with np.load(cache_path, allow_pickle=False) as cache, np.load(
            prediction_path, allow_pickle=False
        ) as prediction:
            vocabularies.append(cache["compound_names"].astype(str))
            lookup = {int(value): index for index, value in enumerate(cache["sample_ids"])}
            indices = np.asarray([lookup[int(value)] for value in prediction["sample_ids"]])
            assert np.all(cache["split"][indices] == 2)
            assert np.allclose(prediction["true"].sum(axis=1), 1.0, atol=1e-5)
            assert np.allclose(prediction["reconstruction"].sum(axis=1), 1.0, atol=1e-5)
            train_groups = set(cache["group_hash"][cache["split"] == 0].astype(str))
            test_groups = set(cache["group_hash"][indices].astype(str))
            assert train_groups.isdisjoint(test_groups)
    assert vocabularies
    assert all(np.array_equal(vocabularies[0], value) for value in vocabularies[1:])
