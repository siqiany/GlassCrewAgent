"""Inverse design tool for photoelectric detector crystals.

This module is deliberately separate from :mod:`VAE_tools`: the latter designs
glass recipes from refractive index, Abbe number, and dispersion, whereas this
tool uses a JARVIS-trained conditional VAE to propose semiconductor formulas
from a wavelength/band-gap target, then MatterGen to generate crystal candidates.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import zipfile
from dataclasses import asdict, dataclass
from functools import reduce
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from crewai.tools import tool


PROJECT_ROOT = Path(__file__).resolve().parents[3]
MODEL_ROOT = PROJECT_ROOT / "data" / "photoelectric_vae"
CHECKPOINT_PATH = MODEL_ROOT / "jarvis_cvae_v1" / "checkpoint.pt"
INDEX_ROOT = MODEL_ROOT / "jarvis_inverse_v1"
OUTPUT_ROOT = PROJECT_ROOT / "output" / "photoelectric_inverse_design"
HC_EV_NM = 1239.841984
PROPERTY_FIELDS = (
    "gap_selected_eV",
    "cutoff_wavelength_um_from_gap",
    "formation_energy_eV_per_atom",
    "energy_above_hull_eV_per_atom",
    "density_g_cm3",
    "dielectric_mean",
    "avg_electron_mass_m0",
    "avg_hole_mass_m0",
    "bulk_modulus_GPa",
    "shear_modulus_GPa",
    "exfoliation_energy_meV_per_atom",
    "max_IR_mode_cm-1",
    "min_IR_mode_cm-1",
    "spillage",
)


@dataclass(frozen=True)
class FormulaProposal:
    """A constrained chemical formula decoded from a CVAE composition sample."""

    formula: str
    chemical_system: str
    elements: tuple[str, ...]
    atom_counts: tuple[int, ...]
    composition_error: float
    oxidation_state_examples: tuple[dict[str, float], ...]
    decoded_sample_index: int

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class _ConditionalVAE:  # created only after PyTorch is available
    """The compact architecture used to train the imported photoelectric CVAE."""

    def __init__(self, config: dict[str, int], torch: Any, nn: Any) -> None:
        self.torch = torch
        composition_dim = int(config["composition_dim"])
        condition_dim = int(config["condition_dim"])
        hidden_dim = int(config["hidden_dim"])
        latent_dim = int(config["latent_dim"])

        class Model(nn.Module):
            def __init__(self) -> None:
                super().__init__()
                self.latent_dim = latent_dim
                self.encoder = nn.Sequential(
                    nn.Linear(composition_dim + condition_dim, hidden_dim), nn.SiLU(),
                    nn.Linear(hidden_dim, hidden_dim), nn.SiLU(),
                )
                self.mu = nn.Linear(hidden_dim, latent_dim)
                self.logvar = nn.Linear(hidden_dim, latent_dim)
                self.decoder = nn.Sequential(
                    nn.Linear(latent_dim + condition_dim, hidden_dim), nn.SiLU(),
                    nn.Linear(hidden_dim, composition_dim), nn.Softplus(),
                )

            def sample(self, condition: Any, count: int) -> Any:
                expanded = condition.expand(count, -1)
                latent = torch.randn(count, self.latent_dim, device=expanded.device)
                fractions = self.decoder(torch.cat([latent, expanded], dim=-1))
                return fractions / fractions.sum(dim=-1, keepdim=True).clamp_min(1e-8)

        self.model = Model()


def _parse_forbidden(value: str | Iterable[str] | None) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {item.strip() for item in value.replace(";", ",").split(",") if item.strip()}
    return {str(item).strip() for item in value if str(item).strip()}


def _load_model() -> tuple[Any, Any, list[str], np.ndarray, np.ndarray, list[dict[str, str]]]:
    try:
        import torch
        from torch import nn
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("PyTorch is required; install the project's declared torch dependency.") from exc
    if not CHECKPOINT_PATH.is_file() or not INDEX_ROOT.is_dir():
        raise FileNotFoundError(
            "The packaged photoelectric CVAE assets are missing. Expected "
            f"{CHECKPOINT_PATH} and {INDEX_ROOT}."
        )
    checkpoint = torch.load(CHECKPOINT_PATH, map_location="cpu", weights_only=True)
    property_fields = list(checkpoint["property_fields"])
    vocabulary = list(checkpoint["vocabulary"])
    if property_fields != list(PROPERTY_FIELDS):
        raise ValueError("Photoelectric CVAE property schema does not match this tool.")
    arrays = np.load(INDEX_ROOT / "inverse_index.npz")
    if list(arrays["property_fields"].tolist()) != property_fields:
        raise ValueError("Photoelectric CVAE index property schema does not match its checkpoint.")
    if list(arrays["vocabulary"].tolist()) != vocabulary:
        raise ValueError("Photoelectric CVAE index vocabulary does not match its checkpoint.")
    metadata = json.loads((INDEX_ROOT / "candidate_metadata.json").read_text(encoding="utf-8"))
    vae = _ConditionalVAE(checkpoint["config"], torch, nn).model
    vae.load_state_dict(checkpoint["model_state_dict"])
    vae.eval()
    return (
        torch,
        vae,
        vocabulary,
        np.asarray(checkpoint["condition_center"], dtype=float),
        np.asarray(checkpoint["condition_scale"], dtype=float),
        metadata,
    )


def _integerize(
    fractions: np.ndarray, vocabulary: list[str], max_elements: int, max_atoms: int
) -> tuple[list[str], list[int], float] | None:
    order = np.argsort(fractions)[::-1]
    selected = [index for index in order[:max_elements] if fractions[index] >= 0.025]
    if len(selected) < 2:
        selected = order[:2].tolist()
    selected_fractions = fractions[selected]
    selected_fractions /= selected_fractions.sum()
    best: tuple[list[int], float] | None = None
    for total_atoms in range(len(selected), max_atoms + 1):
        raw = selected_fractions * total_atoms
        counts = np.floor(raw).astype(int)
        counts[counts < 1] = 1
        remaining = total_atoms - int(counts.sum())
        if remaining > 0:
            for index in np.argsort(raw - np.floor(raw))[::-1][:remaining]:
                counts[index] += 1
        elif remaining < 0:
            for index in np.argsort(raw - counts):
                if remaining == 0:
                    break
                removable = min(counts[index] - 1, -remaining)
                counts[index] -= removable
                remaining += removable
        divisor = reduce(math.gcd, counts.tolist())
        counts = counts // divisor
        error = float(np.abs(counts / counts.sum() - selected_fractions).sum())
        if best is None or error < best[1]:
            best = (counts.tolist(), error)
    if best is None:
        return None
    return [vocabulary[index] for index in selected], best[0], best[1]


def _validate_formula(elements: list[str], counts: list[int]) -> tuple[str, tuple[dict[str, float], ...]] | None:
    """Require a plausible, charge-balanced solid-state formula."""
    try:
        from pymatgen.core import Composition, Element
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("pymatgen is required; install the project's declared dependency.") from exc
    parsed = [Element(element) for element in elements]
    if "H" in elements or any(element.is_noble_gas or element.is_actinoid for element in parsed):
        return None
    if not any(element.is_metal or element.is_metalloid for element in parsed):
        return None
    composition = Composition(dict(zip(elements, counts, strict=True)))
    try:
        guesses = composition.oxi_state_guesses(max_sites=-1)
    except (ValueError, ArithmeticError):
        guesses = ()
    examples: list[dict[str, float]] = []
    for guess in guesses:
        normalized = {str(element): float(value) for element, value in guess.items()}
        if not all(abs(value - round(value)) < 1e-8 for value in normalized.values()):
            continue
        if not any(abs(value) > 1e-8 for value in normalized.values()):
            continue
        electronegativities = {element: Element(element).X for element in normalized}
        if all(
            not (
                electronegativities[first] > electronegativities[second] + 1e-8
                and normalized[first] > normalized[second] + 1e-8
            )
            for first in normalized for second in normalized
        ):
            examples.append(normalized)
    if not examples:
        return None
    return composition.reduced_formula, tuple(examples[:3])


def _decode_formulas(
    wavelength_nm: float,
    band_gap_ev: float | None,
    forbidden: set[str],
    sample_count: int,
    formula_limit: int,
    seed: int,
) -> tuple[list[FormulaProposal], dict[str, Any]]:
    torch, vae, vocabulary, center, scale, metadata = _load_model()
    targets = {
        "gap_selected_eV": float(band_gap_ev or HC_EV_NM / wavelength_nm),
        "cutoff_wavelength_um_from_gap": float(wavelength_nm / 1000.0),
    }
    condition = np.zeros(len(PROPERTY_FIELDS), dtype=np.float32)
    for field, value in targets.items():
        index = PROPERTY_FIELDS.index(field)
        condition[index] = (value - center[index]) / scale[index]
    torch.manual_seed(seed)
    with torch.inference_mode():
        decoded = vae.sample(torch.as_tensor(condition).unsqueeze(0), count=sample_count)
        decoded_samples = decoded.cpu().numpy()
    known_formulas = {row["formula"] for row in metadata}
    proposals: list[FormulaProposal] = []
    seen: set[str] = set()
    rejections = {"forbidden_element": 0, "not_plausible_or_neutral": 0, "known_formula": 0, "duplicate": 0}
    for sample_index, fractions in enumerate(decoded_samples):
        integerized = _integerize(fractions, vocabulary, max_elements=4, max_atoms=12)
        if integerized is None:
            rejections["not_plausible_or_neutral"] += 1
            continue
        elements, counts, error = integerized
        if set(elements) & forbidden:
            rejections["forbidden_element"] += 1
            continue
        checked = _validate_formula(elements, counts)
        if checked is None:
            rejections["not_plausible_or_neutral"] += 1
            continue
        formula, oxidation_examples = checked
        if formula in seen:
            rejections["duplicate"] += 1
            continue
        seen.add(formula)
        if formula in known_formulas:
            rejections["known_formula"] += 1
            continue
        proposals.append(FormulaProposal(
            formula=formula,
            chemical_system="-".join(sorted(elements)),
            elements=tuple(elements),
            atom_counts=tuple(counts),
            composition_error=error,
            oxidation_state_examples=oxidation_examples,
            decoded_sample_index=sample_index,
        ))
        if len(proposals) >= formula_limit:
            break
    proposals.sort(key=lambda item: (max(_atomic_number(element) for element in item.elements), item.composition_error))
    return proposals, {
        "targets": targets,
        "sample_count": sample_count,
        "proposal_count": len(proposals),
        "rejections": rejections,
        "novelty_reference_count": len(known_formulas),
        "selection_policy": "lower maximum atomic number, then composition discretization error",
    }


def _atomic_number(element: str) -> int:
    from pymatgen.core import Element
    return int(Element(element).Z)


def _mattergen_executable() -> Path | None:
    configured = os.getenv("PHOTOELECTRIC_MATTERGEN_EXECUTABLE")
    if configured:
        path = Path(configured).expanduser()
        return path if path.is_file() else None
    legacy = PROJECT_ROOT.parent / "Photoelectric detection" / "external" / "mattergen" / ".venv" / "bin" / "mattergen-generate"
    return legacy if legacy.is_file() else None


def _mattergen_cuda_available(executable: Path) -> bool:
    """Check CUDA using the exact Python environment that owns MatterGen."""
    python_executable = executable.with_name("python")
    if not python_executable.is_file():
        raise RuntimeError(f"MatterGen Python executable was not found beside {executable}")
    completed = subprocess.run(
        [str(python_executable), "-c", "import torch; print(int(torch.cuda.is_available()))"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(f"Unable to check MatterGen CUDA availability: {detail}")
    return completed.stdout.strip() == "1"


def _mattergen_requires_cuda() -> bool:
    return os.getenv("PHOTOELECTRIC_MATTERGEN_REQUIRE_CUDA", "true").strip().lower() not in {
        "0", "false", "no", "off",
    }


def _generate_crystal(proposal: FormulaProposal, output_dir: Path) -> dict[str, Any]:
    executable = _mattergen_executable()
    if executable is None:
        raise RuntimeError(
            "MatterGen is not configured. Set PHOTOELECTRIC_MATTERGEN_EXECUTABLE to its "
            "mattergen-generate executable before requesting crystal generation."
        )
    if _mattergen_requires_cuda() and not _mattergen_cuda_available(executable):
        raise RuntimeError(
            "MatterGen CUDA is unavailable. Run `nvidia-smi` and verify "
            "`torch.cuda.is_available()` in the MatterGen environment. "
            "Set PHOTOELECTRIC_MATTERGEN_REQUIRE_CUDA=false only to intentionally allow slow CPU generation."
        )
    archive = output_dir / "generated_crystals_cif.zip"
    output_dir.mkdir(parents=True, exist_ok=True)
    if not archive.is_file():
        command = [
            str(executable), str(output_dir), "--pretrained-name=chemical_system",
            "--batch_size=1", "--num_batches=1",
            f"--properties_to_condition_on={{'chemical_system': '{proposal.chemical_system}'}}",
            "--diffusion_guidance_factor=2.0", "--record-trajectories=False",
        ]
        environment = os.environ.copy()
        hf_home = os.getenv("PHOTOELECTRIC_MATTERGEN_HF_HOME")
        if hf_home:
            environment["HF_HOME"] = hf_home
        environment.setdefault("MPLCONFIGDIR", str((OUTPUT_ROOT / ".matplotlib").resolve()))
        completed = subprocess.run(command, capture_output=True, text=True, timeout=3600, env=environment)
        if completed.returncode:
            raise RuntimeError((completed.stderr or completed.stdout).strip() or "MatterGen failed")
    if not archive.is_file():
        raise RuntimeError(f"MatterGen completed without creating {archive}")
    cif_dir = output_dir / "cifs"
    cif_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        members = sorted(name for name in bundle.namelist() if name.lower().endswith(".cif"))
        if not members:
            raise RuntimeError("MatterGen archive contains no CIF structure")
        path = cif_dir / "001-mattergen.cif"
        path.write_bytes(bundle.read(members[0]))
    from pymatgen.core import Structure
    structure = Structure.from_file(path)
    return {
        "structure_path": str(path.resolve()),
        "generated_formula": structure.composition.reduced_formula,
        "site_count": len(structure),
        "density_g_cm3": float(structure.density),
        "mattergen_formula_preserved": structure.composition.reduced_formula == proposal.formula,
    }


@tool("Generate Photoelectric Detector Crystal Candidates")
def generate_photoelectric_detector_candidates(
    target_wavelength_nm: float,
    target_band_gap_ev: float | None = None,
    forbidden_elements: str = "",
    sample_count: int = 512,
    formula_limit: int = 5,
    seed: int = 42,
    generate_crystal: bool = True,
) -> str:
    """Propose novel detector-material formulas using the photoelectric CVAE.

    Supply a positive target wavelength in nm and optionally an explicit band gap in eV.
    By default it also invokes MatterGen to generate one GPU-backed crystal
    candidate for each accepted formula. Set generate_crystal=False to return
    formulas only. MatterGen conditions on element system, not exact stoichiometry.
    """
    try:
        wavelength_nm = float(target_wavelength_nm)
        band_gap_ev = None if target_band_gap_ev is None else float(target_band_gap_ev)
        sample_count, formula_limit, seed = int(sample_count), int(formula_limit), int(seed)
        if wavelength_nm <= 0 or (band_gap_ev is not None and band_gap_ev <= 0):
            raise ValueError("target_wavelength_nm and target_band_gap_ev must be positive.")
        if not 1 <= sample_count <= 4096 or not 1 <= formula_limit <= 20:
            raise ValueError("sample_count must be 1–4096 and formula_limit must be 1–20.")
        proposals, metadata = _decode_formulas(
            wavelength_nm, band_gap_ev, _parse_forbidden(forbidden_elements),
            sample_count, formula_limit, seed,
        )
        run_dir = OUTPUT_ROOT / f"{wavelength_nm:g}nm"
        crystal_results: dict[str, dict[str, Any]] = {}
        failures: dict[str, str] = {}
        if generate_crystal:
            for proposal in proposals:
                try:
                    crystal_results[proposal.formula] = _generate_crystal(
                        proposal, run_dir / proposal.formula
                    )
                except Exception as exc:  # retain formula results for auditability
                    failures[proposal.formula] = f"{type(exc).__name__}: {exc}"
        manifest = {
            "method": "property-conditioned CVAE formula generation + chemistry filters",
            "formula_metadata": metadata,
            "proposals": [proposal.as_dict() for proposal in proposals],
            "crystal_generation_enabled": generate_crystal,
            "crystal_generation": crystal_results,
            "crystal_generation_failures": failures,
        }
        run_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = run_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = [
            "# Photoelectric Detector Crystal Candidates",
            "",
            f"- Target wavelength: **{wavelength_nm:g} nm**",
            f"- Target band gap: **{metadata['targets']['gap_selected_eV']:.4f} eV** "
            "(explicit value when supplied; otherwise photon-energy proxy)",
            f"- New charge-neutral formula proposals: **{len(proposals)}**",
            f"- Audit manifest: `{manifest_path}`",
            "",
        ]
        for index, proposal in enumerate(proposals, start=1):
            lines.extend([
                f"## Candidate {index}: {proposal.formula}",
                f"- Element system conditioned for MatterGen: {proposal.chemical_system}",
                f"- Integer composition: {dict(zip(proposal.elements, proposal.atom_counts, strict=True))}",
                f"- Composition discretization error: {proposal.composition_error:.4f}",
                f"- Oxidation-state example: {proposal.oxidation_state_examples[0]}",
            ])
            if proposal.formula in crystal_results:
                crystal = crystal_results[proposal.formula]
                lines.append(f"- MatterGen crystal: {crystal['generated_formula']} at `{crystal['structure_path']}`")
                lines.append(f"- Exact formula preserved by MatterGen: {crystal['mattergen_formula_preserved']}")
            if proposal.formula in failures:
                lines.append(f"- MatterGen stage unavailable: {failures[proposal.formula]}")
            lines.append("")
        if not proposals:
            lines.append("No proposal passed the configured novelty, plausibility, and charge-neutrality filters.")
        lines.extend([
            "## Scope and required validation",
            "These are computational discovery candidates, not demonstrated detector materials. "
            "A band-gap-derived cutoff is not detector responsivity, detectivity, dark current, "
            "or response time. Any generated crystal must be relaxed and screened for stability, "
            "optical absorption, defects, toxicity, synthesis, and device architecture before use.",
        ])
        return "\n".join(lines)
    except (TypeError, ValueError, FileNotFoundError, RuntimeError) as exc:
        return f"Photoelectric inverse-design generation failed: {exc}"
