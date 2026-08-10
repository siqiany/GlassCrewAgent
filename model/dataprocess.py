"""Extract the CVAE dataset from SciGlass into a compact, reusable cache.

SciGlass is deliberately imported inside ``build_cache`` because constructing its
dataframe uses several GB of RAM. Training should consume the resulting NPZ file
instead of importing this module for global variables.
"""

from __future__ import annotations

import argparse
import gc
from pathlib import Path

import numpy as np


CONDITION_COLUMNS = [
    ("property", "RefractiveIndex"),
    ("property", "AbbeNum"),
    ("property", "MeanDispersion"),
]
PROPERTY_OUTPUT_COLUMNS = [("property", "Tg")]
DEFAULT_CACHE = Path(__file__).resolve().parent / "sciglass_cvae_raw.npz"


def _flat_name(column: tuple[str, str]) -> str:
    return f"{column[0]}_{column[1]}"


def build_cache(cache_path: Path = DEFAULT_CACHE, force: bool = False) -> Path:
    """Load SciGlass once, select complete rows, and save float32 arrays."""
    cache_path = Path(cache_path)
    if cache_path.exists() and not force:
        print(f"Using existing cache: {cache_path}")
        return cache_path

    from glasspy.data.load import SciGlass

    print("Loading SciGlass (this may temporarily use about 7 GB RAM)...")
    source = SciGlass(autocleanup=True, metadata=False)
    df = source.data

    element_columns = [column for column in df.columns if column[0] == "elements"]
    output_columns = element_columns + PROPERTY_OUTPUT_COLUMNS
    requested_columns = CONDITION_COLUMNS + output_columns
    missing = [column for column in requested_columns if column not in df.columns]
    if missing:
        raise KeyError(f"SciGlass is missing required columns: {missing}")

    # All requested variables are essential for this CVAE. Silently dropping a
    # wholly empty column would make model dimensions vary between datasets.
    complete = df.loc[:, requested_columns].dropna(axis=0, how="any")
    c_raw = complete.loc[:, CONDITION_COLUMNS].to_numpy(dtype=np.float32, copy=True)
    x_raw = complete.loc[:, output_columns].to_numpy(dtype=np.float32, copy=True)

    # Remove exact duplicate rows before splitting to prevent leakage. Keep
    # records with the same composition but different measured properties.
    combined = np.concatenate([c_raw, x_raw], axis=1)
    _, unique_indices = np.unique(combined, axis=0, return_index=True)
    unique_indices.sort()
    c_raw = c_raw[unique_indices]
    x_raw = x_raw[unique_indices]

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        cache_path,
        C=c_raw,
        X=x_raw,
        condition_names=np.asarray([_flat_name(c) for c in CONDITION_COLUMNS]),
        output_names=np.asarray([_flat_name(c) for c in output_columns]),
    )
    print(
        f"Saved {len(c_raw):,} samples ({c_raw.shape[1]} conditions, "
        f"{x_raw.shape[1]} outputs) to {cache_path}"
    )

    del combined, complete, df, source
    gc.collect()
    return cache_path


def load_cache(cache_path: Path = DEFAULT_CACHE) -> tuple[np.ndarray, ...]:
    """Read cached arrays without importing GlassPy."""
    cache_path = Path(cache_path)
    if not cache_path.exists():
        raise FileNotFoundError(
            f"Dataset cache not found: {cache_path}. Run dataprocess.py first."
        )
    with np.load(cache_path, allow_pickle=False) as data:
        return (
            data["C"].astype(np.float32, copy=False),
            data["X"].astype(np.float32, copy=False),
            data["condition_names"].astype(str),
            data["output_names"].astype(str),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--force", action="store_true", help="rebuild an existing cache")
    args = parser.parse_args()
    build_cache(args.cache, force=args.force)


if __name__ == "__main__":
    main()
