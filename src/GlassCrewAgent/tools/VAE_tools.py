"""CrewAI tool for inverse glass design with the deployed hierarchical CVAEs."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from crewai.tools import tool


PROJECT_ROOT = Path(__file__).resolve().parents[3]
GENERATOR_SCRIPT = PROJECT_ROOT / "model" / "generate_hierarchical_recipes.py"
MODEL_DIR = PROJECT_ROOT / "output" / "hierarchical_compound_cvaes"
GLASSPY_DATA_HOME = PROJECT_ROOT / "output" / "glasspy_runtime_data"
GLASSPY_PYTHON = Path("/home/shiqiany/miniconda3/envs/GlassForward/bin/python")

CHEMISTRY_LABELS = {
    "oxide": "oxide glass",
    "halide": "halide glass",
    "chalcogenide": "chalcogenide glass",
    "other": "other chemistry",
    "oxide_halide_mixed": "oxide-halide mixed glass",
    "oxide_chalcogenide_mixed": "oxide-chalcogenide mixed glass",
    "halide_chalcogenide_mixed": "halide-chalcogenide mixed glass",
}


def _strict_float(value: Any, name: str) -> float:
    if value is None:
        raise ValueError(f"{name} is required by the deployed three-property CVAE.")
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not a Boolean value.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a plain number; got {value!r}.") from exc


def _run_generator(
    refractive_index: float,
    abbe_number: float,
    mean_dispersion: float,
    chemistry: Optional[str],
    num_samples: int,
    top_k: int,
    seed: int,
) -> Dict[str, Any]:
    if not GENERATOR_SCRIPT.is_file():
        raise FileNotFoundError(f"Hierarchical generator not found: {GENERATOR_SCRIPT}")
    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(f"Trained hierarchical CVAEs not found: {MODEL_DIR}")

    command = [
        sys.executable,
        str(GENERATOR_SCRIPT),
        "--refractive-index", str(refractive_index),
        "--abbe-number", str(abbe_number),
        "--mean-dispersion", str(mean_dispersion),
        "--model-dir", str(MODEL_DIR),
        "--draws-per-model", str(num_samples),
        "--top-k", str(top_k),
        "--seed", str(seed),
        "--forward-python", str(GLASSPY_PYTHON),
        "--glasspy-data-home", str(GLASSPY_DATA_HOME),
    ]
    if chemistry:
        command.extend(["--chemistry", chemistry])

    completed = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(detail or f"generator exited with code {completed.returncode}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The hierarchical generator returned invalid JSON.") from exc


def _format_result(payload: Dict[str, Any], chemistry: Optional[str]) -> str:
    target = payload["target"]
    candidates = payload.get("candidates", [])
    lines = [
        "# Generated Glass Compound Recipes",
        "",
        "## Design target",
        f"- Refractive index: **{target['RefractiveIndex']:.6g}**",
        f"- Abbe number: **{target['AbbeNum']:.6g}**",
        f"- Mean dispersion: **{target['MeanDispersion']:.6g}**",
        f"- Chemistry constraint: **{CHEMISTRY_LABELS.get(chemistry, 'unspecified; all available models queried')}**",
        f"- Candidates retained after deduplication: **{payload['candidates_after_deduplication']}**",
        f"- Screening backend: **{payload['forward_backend']}**",
        "",
        "Candidates are ranked jointly by optical-property agreement, VITRIFY glass-formation probability, composition applicability distance, and recipe complexity. Lower total score is better.",
        "",
    ]
    if payload.get("backend_notice"):
        lines.extend(["## Backend notice", str(payload["backend_notice"]), ""])
    for candidate in candidates:
        prediction = candidate["forward_prediction"]
        probability = candidate.get("glass_formation_probability")
        probability_text = "unavailable" if probability is None else f"{probability:.4f}"
        distance = candidate.get("applicability_distance")
        distance_text = "unavailable" if distance is None else f"{distance:.4f}"
        lines.extend([
            f"## Candidate {candidate['rank']}: {candidate['formula']}",
            f"- Source model: {candidate['source_model']}",
            f"- GlassNet refractive index: {prediction['RefractiveIndex']:.6f}",
            f"- GlassNet Abbe number: {prediction['AbbeNum']:.6f}",
            f"- GlassNet mean dispersion: {prediction['MeanDispersion']:.8f}",
            f"- VITRIFY glass-formation probability: {probability_text}",
            f"- Applicability distance: {distance_text}",
            f"- Standardized property error: {candidate['property_error_standardized']:.6f}",
            f"- Total ranking score: {candidate['total_ranking_score']:.6f}",
            "- Composition (mol%):",
        ])
        for compound, value in candidate["recipe_mol_percent"].items():
            lines.append(f"  - {compound}: {value:.4f}%")
        lines.extend([f"  - Total: {sum(candidate['recipe_mol_percent'].values()):.4f}%", ""])
    lines.extend([
        "## Scientific scope",
        "These are computational screening candidates. GlassNet and VITRIFY are pretrained screening models based on SciGlass-related data; their predictions are not independent experimental validation. Applicability distance should be considered together with the probability and property error.",
    ])
    return "\n".join(lines)


@tool("Generate Glass Compound Recipes from Optical Properties")
def generate_glass_composition(
    refractive_index: float,
    abbe_number: float,
    mean_dispersion: float,
    chemistry: Optional[str] = None,
    num_samples: int = 200,
    top_k: int = 5,
    seed: int = 2026,
) -> str:
    """Generate and rank compound-level glass recipes for three optical targets.

    Provide refractive index, Abbe number, and mean dispersion as plain numbers.
    If chemistry is omitted, the unified model and every available chemistry expert
    are queried. Otherwise chemistry may be oxide, halide, chalcogenide, other, or
    one of the supported mixed labels. Results are screened by GlassNet, VITRIFY,
    and a training-domain distance metric.
    """
    try:
        refractive_index = _strict_float(refractive_index, "refractive_index")
        abbe_number = _strict_float(abbe_number, "abbe_number")
        mean_dispersion = _strict_float(mean_dispersion, "mean_dispersion")
        num_samples, top_k, seed = int(num_samples), int(top_k), int(seed)
        if num_samples < 1 or top_k < 1:
            raise ValueError("num_samples and top_k must be positive integers.")
        if top_k > num_samples * 8:
            raise ValueError("top_k is too large for the requested sampling budget.")
        if chemistry is not None:
            chemistry = chemistry.strip().lower()
            if chemistry not in CHEMISTRY_LABELS:
                raise ValueError(
                    "chemistry must be one of: " + ", ".join(CHEMISTRY_LABELS)
                )
        payload = _run_generator(
            refractive_index, abbe_number, mean_dispersion,
            chemistry, num_samples, top_k, seed,
        )
        return _format_result(payload, chemistry)
    except (TypeError, ValueError) as exc:
        return f"Input error: {exc}"
    except (FileNotFoundError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return f"Glass composition generation failed: {exc}"
