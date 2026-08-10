import sys
import os
import re
import numpy as np
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.GlassCrewAgent.tools.meep_tools import (
    create_simulation_cell,
    add_block_geometry,
    set_dispersive_material_from_n,
    set_dispersive_material_lorentzian,
    add_gaussian_pulse_source,
    initialize_simulation,
    add_flux_monitor,
    run_simulation_until_time,
    calculate_transmittance_reflectance,
    extract_electric_field_profile,
    clear_current_simulation,
    get_simulation_output_directory
)


def test_dispersive_material_api_and_geometry_assignment():
    """Complex-index and Lorentzian materials use the Meep 1.33 API correctly."""
    from src.GlassCrewAgent.tools.meep_tools import _sim_context

    clear_current_simulation.func()
    result = set_dispersive_material_from_n.func(
        n=4.0,
        k=0.5,
        frequency=0.25,
    )
    assert "Created lossy material" in result

    material = _sim_context["current_dispersive_material"]
    epsilon_real = 4.0**2 - 0.5**2
    epsilon_imag = 2 * 4.0 * 0.5
    assert material.epsilon_diag.x == pytest.approx(epsilon_real)
    assert material.D_conductivity_diag.x == pytest.approx(
        2 * np.pi * 0.25 * epsilon_imag / epsilon_real
    )

    create_simulation_cell.func(dimensions=1, size_x=4.0, pml_thickness=0.5)
    # Creating a cell clears material state, so recreate it before assigning it.
    set_dispersive_material_from_n.func(n=4.0, k=0.5, frequency=0.25)
    result = add_block_geometry.func(
        epsilon=1.0,
        center_x=0.0,
        size_x=0.5,
        use_current_dispersive_material=True,
    )
    assert "current dispersive material" in result
    assert _sim_context["geometry"][-1].material is _sim_context["current_dispersive_material"]

    add_gaussian_pulse_source.func(
        center_frequency=0.25,
        frequency_width=0.05,
        component="Ez",
        center_x=-1.0,
    )
    initialize_simulation.func(resolution=10)
    result = run_simulation_until_time.func(run_until=5.0)
    assert "Simulation completed" in result

    result = set_dispersive_material_lorentzian.func(
        epsilon_inf=2.0,
        lorentzian_frequencies=[0.3],
        lorentzian_gammas=[0.05],
        lorentzient_sigmas=[1.2],
    )
    assert "Created Lorentzian dispersive material" in result
    assert len(_sim_context["current_dispersive_material"].E_susceptibilities) == 1


def test_reinitialization_invalidates_old_flux_monitors():
    """Reinitialization cannot leave handles pointing at an old Simulation."""
    from src.GlassCrewAgent.tools.meep_tools import _sim_context

    clear_current_simulation.func()
    create_simulation_cell.func(dimensions=1, size_x=4.0, pml_thickness=0.5)
    add_gaussian_pulse_source.func(
        center_frequency=0.5,
        frequency_width=0.1,
        component="Ez",
        center_x=-1.0,
    )
    initialize_simulation.func(resolution=10)
    first = add_flux_monitor.func(plane_center_x=0.0, fcen=0.5, df=0.1, nfreq=3)
    assert "Monitor ID: flux_1" in first
    assert list(_sim_context["flux_monitors"]) == ["flux_1"]

    initialize_simulation.func(resolution=10)
    assert _sim_context["flux_monitors"] == {}
    second = add_flux_monitor.func(plane_center_x=0.0, fcen=0.5, df=0.1, nfreq=3)
    assert "Monitor ID: flux_1" in second


def test_meep_simulation_1d():
    """Test a simple 1D simulation: normal incidence on a dielectric slab"""
    print("Starting Meep 1D simulation test...")
    print("=" * 60)

    try:
        # Clear any existing simulation
        print("\n1. Clearing simulation context...")
        result = clear_current_simulation.func()
        print(result)

        # Create 1D simulation cell
        print("\n2. Creating 1D simulation cell...")
        # Total length 10 microns, PML thickness 1 micron on all sides
        result = create_simulation_cell.func(
            dimensions=1,
            size_x=10.0
        )
        print(result)

        # Add a dielectric block in the center
        print("\n3. Adding dielectric block (n = 1.5, glass)...")
        # Block from -1 to 1 micron centered at x=0, epsilon = n^2 = 2.25
        result = add_block_geometry.func(
            epsilon=2.25,
            center_x=0.0,
            size_x=2.0,
        )
        print(result)

        # Add Gaussian pulse source
        print("\n4. Adding Gaussian pulse source...")
        # Center frequency 0.15 (wavelength ~6.67 microns), width 0.1
        # Source is at x = -3.5 microns, Ez component
        result = add_gaussian_pulse_source.func(
            center_frequency=0.15,
            frequency_width=0.1,
            component="Ez",
            center_x=-3.5
        )
        print(result)

        # Initialize simulation
        print("\n5. Initializing simulation...")
        # Resolution 20 pixels/micron, default material air (epsilon=1)
        result = initialize_simulation.func(
            resolution=20,
            default_material_epsilon=1.0
        )
        print(result)

        # Add flux monitors
        print("\n6. Adding flux monitors...")
        # Incident flux before the slab
        # For the frequency range 0.05-0.25 we set fcen=0.15, df=0.2, nfreq=50
        result_incident = add_flux_monitor.func(
            plane_center_x=-2.0,
            fcen=0.15,
            df=0.2,
            nfreq=50
        )
        print("Incident flux monitor:")
        print(result_incident)

        # Transmitted flux after the slab
        result_transmitted = add_flux_monitor.func(
            plane_center_x=2.0,
            fcen=0.15,
            df=0.2,
            nfreq=50
        )
        print("\nTransmitted flux monitor:")
        print(result_transmitted)

        # Run simulation
        print("\n7. Running simulation until time 100...")
        result = run_simulation_until_time.func(
            run_until=100.0
        )
        print(result)

        # Calculate transmittance
        print("\n8. Calculating transmittance spectrum...")
        # Tool calls cross a text boundary, so use the stable monitor handle
        # returned by add_flux_monitor rather than reaching into private state.
        def extract_flux_id(result_str):
            match = re.search(r"Monitor ID:\s*(flux_\d+)", result_str)
            assert match, f"No stable flux monitor ID in: {result_str}"
            return match.group(1)

        incident_id = extract_flux_id(result_incident)
        transmitted_id = extract_flux_id(result_transmitted)

        result = calculate_transmittance_reflectance.func(
            incident_flux_id=incident_id,
            transmitted_flux_id=transmitted_id,
            frequency_min=0.05,
            frequency_max=0.25,
            nfreq=50,
            output_filename="1d_slab_transmittance.txt"
        )
        print(result)
        assert "calculation completed" in result

        # Extract electric field profile
        print("\n9. Extracting electric field profile...")
        result = extract_electric_field_profile.func(
            component="Ez",
            output_filename="1d_slab_field.txt"
        )
        print(result)

        # Get output directory
        print("\n10. Getting output directory...")
        result = get_simulation_output_directory.func()
        print(result)

        print("\n" + "=" * 60)
        print("Simulation completed successfully! Check output directory for results.")

    except ImportError as e:
        print("\nError: Could not import meep.")
        print("Make sure pymeep is installed in your conda environment:")
        print("    conda install -c conda-forge pymeep")
        print(f"Detailed error: {e}")
        return False
    except Exception as e:
        print(f"\nError during simulation: {e}")
        import traceback
        traceback.print_exc()
        return False

    return True


if __name__ == "__main__":
    success = test_meep_simulation_1d()
    sys.exit(0 if success else 1)
