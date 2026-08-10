"""Build globally split, multi-label compound caches for hierarchical CVAEs.

The master cache and every overlapping expert cache share one vocabulary and one
composition-group split.  A boundary glass may therefore train several experts
without ever crossing from a training partition into validation or test data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

try:
    from model.compound_dataprocess import (
        CONDITION_NAMES,
        DEFAULT_GLASS_DATA,
        clean_records,
        load_joined_records,
        _elements,
    )
except ModuleNotFoundError:
    from compound_dataprocess import (
        CONDITION_NAMES,
        DEFAULT_GLASS_DATA,
        clean_records,
        load_joined_records,
        _elements,
    )


DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "hierarchical_compound_caches"
BROAD_CLASSES = ("oxide", "halide", "chalcogenide", "other")
PAIR_EXPERTS = {
    "oxide_halide_mixed": ("oxide", "halide"),
    "oxide_chalcogenide_mixed": ("oxide", "chalcogenide"),
    "halide_chalcogenide_mixed": ("halide", "chalcogenide"),
}


def chemistry_weights(comp: dict[str, float]) -> np.ndarray:
    """Return continuous broad-chemistry weights summing to one.

    A compound containing atoms from more than one broad anion class shares its
    molar contribution equally between those classes.  This keeps oxyhalide-like
    formulas from being forced into only one bucket.
    """
    scores = np.zeros(len(BROAD_CLASSES), dtype=np.float64)
    for formula, amount in comp.items():
        els = _elements(formula)
        matches = []
        if "O" in els:
            matches.append(0)
        if els & {"F", "Cl", "Br", "I"}:
            matches.append(1)
        if "O" not in els and els & {"S", "Se", "Te"}:
            matches.append(2)
        if not matches:
            matches.append(3)
        share = amount / len(matches)
        for index in matches:
            scores[index] += share
    total = scores.sum()
    if total <= 0:
        scores[-1] = 1.0
    else:
        scores /= total
    return scores.astype(np.float32)


def expert_memberships(weights: np.ndarray, overlap_threshold: float) -> list[str]:
    labels = [
        name for name, value in zip(BROAD_CLASSES, weights)
        if value >= overlap_threshold
    ]
    for label, (left, right) in PAIR_EXPERTS.items():
        if weights[BROAD_CLASSES.index(left)] >= overlap_threshold and weights[
            BROAD_CLASSES.index(right)
        ] >= overlap_threshold:
            labels.append(label)
    return labels


def composition_group(comp: dict[str, float]) -> str:
    canonical = "|".join(
        f"{name}:{value:.6f}" for name, value in sorted(comp.items())
    )
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()


def global_split(groups: np.ndarray, seed: int) -> np.ndarray:
    indices = np.arange(len(groups))
    outer = GroupShuffleSplit(n_splits=1, test_size=0.15, random_state=seed)
    train_val, test = next(outer.split(indices, groups=groups))
    inner = GroupShuffleSplit(
        n_splits=1, test_size=0.15 / 0.85, random_state=seed + 1
    )
    train_rel, val_rel = next(
        inner.split(train_val, groups=groups[train_val])
    )
    split = np.full(len(groups), 2, dtype=np.int8)
    split[train_val[train_rel]] = 0
    split[train_val[val_rel]] = 1
    split[test] = 2
    return split


def build_vocabulary(records, min_count: int) -> tuple[list[str], Counter]:
    # Vocabulary selection uses training data only; validation/test information
    # cannot influence which compounds the models are allowed to output.
    presence = Counter(
        name
        for record in records
        if record["split"] == 0
        for name, value in record["composition"].items()
        if value > 0
    )
    vocabulary = sorted(
        [name for name, count in presence.items() if count >= min_count],
        key=lambda name: (-presence[name], name),
    )
    vocabulary.append("Other")
    return vocabulary, presence


def arrays_for(records, vocabulary, max_other_fraction: float):
    vocab_index = {name: i for i, name in enumerate(vocabulary)}
    x = np.zeros((len(records), len(vocabulary)), dtype=np.float32)
    for row, record in enumerate(records):
        for name, value in record["composition"].items():
            x[row, vocab_index.get(name, vocab_index["Other"])] += value
    x /= x.sum(axis=1, keepdims=True)
    keep = x[:, -1] <= max_other_fraction
    return {
        "X": x[keep],
        "C": np.vstack([r["conditions"] for r in records]).astype(np.float32)[keep],
        "chemistry_weights": np.vstack([r["weights"] for r in records]).astype(np.float32)[keep],
        "sample_ids": np.asarray([r["sample_id"] for r in records], dtype=np.int64)[keep],
        "split": np.asarray([r["split"] for r in records], dtype=np.int8)[keep],
        "group_hash": np.asarray([r["group"] for r in records])[keep],
        "keep": keep,
    }


def save_cache(path: Path, arrays: dict, vocabulary: list[str], model_name: str):
    np.savez_compressed(
        path,
        X=arrays["X"], C=arrays["C"],
        chemistry_weights=arrays["chemistry_weights"],
        sample_ids=arrays["sample_ids"], split=arrays["split"],
        group_hash=arrays["group_hash"],
        condition_names=CONDITION_NAMES,
        chemistry_names=np.asarray(BROAD_CLASSES),
        compound_names=np.asarray(vocabulary), model_name=np.asarray(model_name),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_GLASS_DATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-compound-count", type=int, default=20)
    parser.add_argument("--min-expert-samples", type=int, default=100)
    parser.add_argument("--overlap-threshold", type=float, default=0.15)
    parser.add_argument("--max-other-fraction", type=float, default=0.20)
    parser.add_argument("--split-seed", type=int, default=2026)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    joined = load_joined_records(args.data_dir)
    raw_records, rejected = clean_records(joined)
    records = []
    for sample_id, conditions, comp, _old_system in raw_records:
        weights = chemistry_weights(comp)
        records.append({
            "sample_id": sample_id, "conditions": conditions,
            "composition": comp, "weights": weights,
            "group": composition_group(comp),
            "memberships": expert_memberships(weights, args.overlap_threshold),
        })
    groups = np.asarray([r["group"] for r in records])
    splits = global_split(groups, args.split_seed)
    for record, split in zip(records, splits):
        record["split"] = int(split)

    vocabulary, presence = build_vocabulary(records, args.min_compound_count)
    master = arrays_for(records, vocabulary, args.max_other_fraction)
    save_cache(args.output_dir / "unified.npz", master, vocabulary, "unified")

    reports = []
    candidate_names = list(BROAD_CLASSES) + list(PAIR_EXPERTS)
    for name in candidate_names:
        subset = [r for r in records if name in r["memberships"]]
        if len(subset) < args.min_expert_samples:
            continue
        arrays = arrays_for(subset, vocabulary, args.max_other_fraction)
        if len(arrays["X"]) < args.min_expert_samples:
            continue
        save_cache(args.output_dir / f"{name}.npz", arrays, vocabulary, name)
        reports.append({
            "model": name, "samples_before_coverage_filter": len(subset),
            "samples": len(arrays["X"]),
            "train": int((arrays["split"] == 0).sum()),
            "validation": int((arrays["split"] == 1).sum()),
            "test": int((arrays["split"] == 2).sum()),
        })

    weight_matrix = np.vstack([r["weights"] for r in records])
    audit = {
        "source_rows_with_complete_optical_properties": len(joined),
        "clean_rows": len(records), "rejected": dict(rejected),
        "split_seed": args.split_seed,
        "split_counts_before_coverage_filter": {
            "train": int((splits == 0).sum()),
            "validation": int((splits == 1).sum()),
            "test": int((splits == 2).sum()),
        },
        "overlap_threshold": args.overlap_threshold,
        "max_other_fraction": args.max_other_fraction,
        "vocabulary_size": len(vocabulary),
        "training_only_vocabulary": True,
        "most_common_training_compounds": presence.most_common(30),
        "mean_chemistry_weights": dict(zip(BROAD_CLASSES, weight_matrix.mean(axis=0).tolist())),
        "expert_caches": reports,
        "eligible_models": ["unified"] + [r["model"] for r in reports],
    }
    (args.output_dir / "dataset_audit.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    pd.DataFrame(reports).to_csv(args.output_dir / "expert_summary.csv", index=False)
    print(json.dumps(audit, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
