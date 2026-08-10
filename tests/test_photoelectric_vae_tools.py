"""Unit tests for input and formula filters of the added photoelectric VAE tool."""

import numpy as np

from src.GlassCrewAgent.tools.photoelectric_vae_tools import _integerize, _parse_forbidden


def test_forbidden_elements_accepts_common_prompt_syntax():
    assert _parse_forbidden("Hg, Cd; Pb") == {"Hg", "Cd", "Pb"}


def test_integerization_returns_small_reduced_stoichiometry():
    elements, counts, error = _integerize(
        np.asarray([0.25, 0.50, 0.25]), ["Ga", "Se", "In"], max_elements=3, max_atoms=8
    )
    assert dict(zip(elements, counts, strict=True)) == {"Se": 2, "In": 1, "Ga": 1}
    assert error == 0.0
