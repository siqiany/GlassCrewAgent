"""Tests for the deployed hierarchical glass-composition CrewAI tool."""

from src.GlassCrewAgent.tools.VAE_tools import generate_glass_composition


def test_vae_full_parameters():
    result = generate_glass_composition.func(
        refractive_index=1.52,
        abbe_number=50.0,
        mean_dispersion=0.010,
        num_samples=30,
        top_k=2,
    )
    assert "# Generated Glass Compound Recipes" in result
    assert "GlassNet" in result
    assert "VITRIFY" in result
    assert "Composition (mol%)" in result


def test_vae_missing_parameter_is_rejected():
    result = generate_glass_composition.func(
        refractive_index=1.60,
        abbe_number=None,
        mean_dispersion=None,
    )
    assert result.startswith("Input error:")
    assert "abbe_number is required" in result


def test_vae_unknown_chemistry_is_rejected():
    result = generate_glass_composition.func(
        refractive_index=1.60,
        abbe_number=40.0,
        mean_dispersion=0.015,
        chemistry="unsupported_glass",
    )
    assert result.startswith("Input error:")
    assert "chemistry must be one of" in result


if __name__ == "__main__":
    test_vae_missing_parameter_is_rejected()
    test_vae_unknown_chemistry_is_rejected()
    test_vae_full_parameters()
    print("All hierarchical composition-tool tests passed.")
