"""Build compact SciGlass compound-composition caches for system CVAEs.

This reader deliberately uses GlassPy's local SciGlass CSV archives directly.
It avoids constructing the complete ~793-column GlassPy dataframe and therefore
uses much less memory. Compound fractions are the molar fractions recorded by
SciGlass, not elemental fractions.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd


CONDITION_NAMES = np.asarray(
    ["RefractiveIndex", "AbbeNum", "MeanDispersion"]
)
DEFAULT_GLASS_DATA = Path(
    "/mnt/c/Users/牧之原/AppData/Local/GlassPy/GlassPy/data"
)
DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "compound_system_caches"

# GlassPy removes complete records containing these ambiguous pseudo-compounds.
AMBIGUOUS_COMPOUNDS = {
    "", "Al2O3+Fe2O3", "MoO3+WO3", "CaO+MgO", "FeO+Fe2O3",
    "Li2O+Na2O+K2O", "Na2O+K2O", "F2O-1", "FemOn", "HF+H2O",
    "R2O", "R2O3", "RO", "RmOn",
}

PRIMARY_FORMERS = {
    "silicate": "SiO2",
    "borate": "B2O3",
    "phosphate": "P2O5",
    "germanate": "GeO2",
    "tellurite": "TeO2",
    "aluminate": "Al2O3",
    "bismuthate": "Bi2O3",
}
FORMULA_TOKEN = re.compile(r"[A-Z][a-z]?")


def parse_gcomp(value: str) -> dict[str, float]:
    """Parse a SciGlass Gcomp row and return its mol% dictionary."""
    fields = value[1:-1].split("\x7f")
    if len(fields) % 4:
        raise ValueError("malformed Gcomp field count")
    return {
        fields[n * 4]: float(fields[n * 4 + 3])
        for n in range(len(fields) // 4)
    }


def _elements(formula: str) -> set[str]:
    return set(FORMULA_TOKEN.findall(formula))


def classify_system(comp: dict[str, float], former_threshold: float = 0.10) -> str:
    """Assign one reproducible glass family from the reported molar recipe.

    Oxide families are named by the dominant conventional network former when
    it contributes at least ``former_threshold`` molar fraction. Remaining recipes are
    classified by their dominant broad chemistry.
    """
    scores = {name: comp.get(formula, 0.0) for name, formula in PRIMARY_FORMERS.items()}
    family = max(scores, key=scores.get)
    if scores[family] >= former_threshold:
        return family

    oxide = halide = chalcogenide = 0.0
    for formula, amount in comp.items():
        els = _elements(formula)
        if "O" in els:
            oxide += amount
        elif els & {"F", "Cl", "Br", "I"}:
            halide += amount
        elif els & {"S", "Se", "Te"}:
            chalcogenide += amount
    if halide >= max(0.20, oxide, chalcogenide):
        return "halide"
    if chalcogenide >= max(0.20, oxide, halide):
        return "chalcogenide"
    if oxide >= 0.20:
        return "other_oxide"
    return "other_nonoxide"


def load_joined_records(data_dir: Path) -> pd.DataFrame:
    properties = pd.read_csv(
        data_dir / "select_SciGK.csv.zip",
        sep="\t",
        usecols=["KOD", "GLASNO", "ND300", "NUD300", "DNFC300"],
        low_memory=False,
    )
    for column in ["ND300", "NUD300", "DNFC300"]:
        properties[column] = pd.to_numeric(properties[column], errors="coerce")
    properties["ID"] = (
        properties["KOD"].astype("int64") * 100_000_000
        + properties["GLASNO"].astype("int64")
    )
    properties = properties.dropna(subset=["ND300", "NUD300", "DNFC300"])
    properties = properties.drop_duplicates("ID", keep="first").set_index("ID")

    compounds = pd.read_csv(
        data_dir / "select_Gcomp.csv.zip", sep="\t", low_memory=False
    )
    compounds["ID"] = (
        compounds["Kod"].astype("int64") * 100_000_000
        + compounds["GlasNo"].astype("int64")
    )
    compounds = compounds.drop_duplicates("ID", keep=False).set_index("ID")
    joined = properties.join(compounds[["Composition"]], how="inner")
    joined = joined.rename(
        columns={"ND300": "RefractiveIndex", "NUD300": "AbbeNum", "DNFC300": "MeanDispersion"}
    )
    # GlassPy's translator converts the stored 1e-4 unit to an absolute value.
    joined["MeanDispersion"] *= 1e-4
    return joined


def clean_records(joined: pd.DataFrame, sum_tolerance: float = 1.0):
    records, rejected = [], Counter()
    for sample_id, row in joined.iterrows():
        try:
            comp = parse_gcomp(row["Composition"])
        except (TypeError, ValueError, IndexError):
            rejected["parse_error"] += 1
            continue
        if any(comp.get(name, 0.0) != 0 for name in AMBIGUOUS_COMPOUNDS):
            rejected["ambiguous_compound"] += 1
            continue
        comp = {name: value for name, value in comp.items() if value > 0}
        total = sum(comp.values())
        if not 100.0 - sum_tolerance <= total <= 100.0 + sum_tolerance:
            rejected["composition_sum"] += 1
            continue
        conditions = np.asarray(
            [row["RefractiveIndex"], row["AbbeNum"], row["MeanDispersion"]],
            dtype=np.float32,
        )
        if not (1.0 < conditions[0] < 4.0 and 0.0 < conditions[1] < 200.0 and 0.0 < conditions[2] < 1.0):
            rejected["property_range"] += 1
            continue
        comp = {name: value / total for name, value in comp.items()}
        records.append((int(sample_id), conditions, comp, classify_system(comp)))
    return records, rejected


def build_system_cache(
    records,
    system: str,
    output_dir: Path,
    min_compound_count: int,
) -> dict:
    subset = [record for record in records if record[3] == system]
    presence = Counter(
        name for _, _, comp, _ in subset for name, value in comp.items() if value > 0
    )
    effective_min_count = min(
        min_compound_count, max(5, int(np.ceil(0.005 * len(subset))))
    )
    vocabulary = sorted(
        [name for name, count in presence.items() if count >= effective_min_count],
        key=lambda name: (-presence[name], name),
    )
    vocabulary.append("Other")
    vocab_index = {name: index for index, name in enumerate(vocabulary)}
    c = np.vstack([record[1] for record in subset]).astype(np.float32)
    x = np.zeros((len(subset), len(vocabulary)), dtype=np.float32)
    ids = np.asarray([record[0] for record in subset], dtype=np.int64)
    for i, (_, _, comp, _) in enumerate(subset):
        for name, value in comp.items():
            x[i, vocab_index.get(name, vocab_index["Other"])] += value
    # Guard against rounding and preserve the simplex exactly enough for training.
    x /= x.sum(axis=1, keepdims=True)

    # A target dominated by the catch-all bin is not an actionable chemical
    # recipe. Retain only recipes for which the explicit vocabulary represents
    # at least 80 mol%.
    represented = x[:, -1] <= 0.20
    dropped_low_coverage = int((~represented).sum())
    c, x, ids = c[represented], x[represented], ids[represented]

    # Remove exact condition-recipe duplicates while retaining genuinely
    # multimodal recipes for the same requested properties.
    combined = np.concatenate([c, x], axis=1)
    _, unique = np.unique(np.round(combined, 8), axis=0, return_index=True)
    unique.sort()
    c, x, ids = c[unique], x[unique], ids[unique]

    cache_path = output_dir / f"{system}.npz"
    np.savez_compressed(
        cache_path,
        C=c,
        X=x,
        sample_ids=ids,
        condition_names=CONDITION_NAMES,
        compound_names=np.asarray(vocabulary),
        system=np.asarray(system),
    )
    return {
        "system": system,
        "samples_before_deduplication": len(subset),
        "samples_dropped_low_vocabulary_coverage": dropped_low_coverage,
        "samples": len(c),
        "output_compounds": len(vocabulary),
        "effective_min_compound_count": effective_min_count,
        "other_mean_fraction": float(x[:, -1].mean()),
        "other_max_fraction": float(x[:, -1].max()),
        "cache": str(cache_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_GLASS_DATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--min-system-samples", type=int, default=100)
    parser.add_argument("--min-compound-count", type=int, default=20)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    joined = load_joined_records(args.data_dir)
    records, rejected = clean_records(joined)
    counts = Counter(record[3] for record in records)
    reports = []
    for system, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        if count >= args.min_system_samples:
            reports.append(
                build_system_cache(records, system, args.output_dir, args.min_compound_count)
            )

    audit = {
        "source_rows_with_complete_optical_properties": len(joined),
        "clean_rows": len(records),
        "rejected": dict(rejected),
        "system_counts": dict(sorted(counts.items())),
        "min_system_samples": args.min_system_samples,
        "min_compound_count": args.min_compound_count,
        "trained_system_candidates": [report["system"] for report in reports],
        "system_caches": reports,
        "condition_units": {
            "RefractiveIndex": "dimensionless",
            "AbbeNum": "dimensionless",
            "MeanDispersion": "absolute nF-nC",
            "composition": "molar fraction",
        },
    }
    (args.output_dir / "dataset_audit.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    pd.DataFrame(reports).to_csv(args.output_dir / "system_summary.csv", index=False)
    print(json.dumps(audit, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
