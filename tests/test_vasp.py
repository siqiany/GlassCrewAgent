import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from src.GlassCrewAgent.tools import vasp_platform as platform
from src.GlassCrewAgent.tools import vasp_simulation as simulation
from src.GlassCrewAgent.tools.vasp_tools import (
    list_available_partitions,
    parse_vasp_output,
    plot_vasp_summary_plots,
    run_band_gap_calculation_from_mp,
    run_complete_vasp_calculation_from_mp,
    test_ssh_connection as ssh_tool,
)


class Channel:
    def __init__(self, code=0):
        self.code = code

    def recv_exit_status(self):
        return self.code


class Stream:
    def __init__(self, value="", code=0):
        self.value = value.encode()
        self.channel = Channel(code)

    def read(self):
        return self.value


class FakeSSH:
    def __init__(self, responses):
        self.responses = list(responses)
        self.commands = []

    def exec_command(self, command, timeout=None):
        self.commands.append((command, timeout))
        out, err, code = self.responses.pop(0)
        return None, Stream(out, code), Stream(err)


class FakeSFTP:
    def __init__(self):
        self.uploads = []

    def put(self, local, remote):
        self.uploads.append((local, remote))

    def get(self, remote, local):
        Path(local).write_text("downloaded")

    def stat(self, remote):
        return Mock(st_size=10)


@pytest.fixture(autouse=True)
def ssh_mode(monkeypatch):
    monkeypatch.setenv("VASP_CONNECTION_MODE", "ssh")
    monkeypatch.setenv("SUPERCOMPUTING_USERNAME", "testuser")


def make_inputs(tmp_path, incar="NSW = 0\nIBRION = -1\n", kpoints="Gamma\n0\nGamma\n2 2 2\n0 0 0\n"):
    for name, content in {
        "POSCAR": "Si\n1\n1 0 0\n0 1 0\n0 0 1\nSi\n1\nDirect\n0 0 0\n",
        "INCAR": incar,
        "KPOINTS": kpoints,
        "POTCAR": "TITEL = PAW_PBE Si\n",
    }.items():
        (tmp_path / name).write_text(content)
    return tmp_path


def test_public_surface_is_exactly_six_tools():
    import src.GlassCrewAgent.tools.vasp_tools as entry
    assert entry.__all__ == [
        "test_ssh_connection", "list_available_partitions",
        "run_complete_vasp_calculation_from_mp", "run_band_gap_calculation_from_mp",
        "parse_vasp_output", "plot_vasp_summary_plots",
    ]
    assert all(hasattr(tool, "func") for tool in (
        ssh_tool, list_available_partitions, run_complete_vasp_calculation_from_mp,
        run_band_gap_calculation_from_mp, parse_vasp_output, plot_vasp_summary_plots,
    ))


def test_vasp_agent_is_enabled_with_matching_yaml_and_six_tools():
    import yaml
    config_path = Path("src/GlassCrewAgent/config/agents.yaml")
    config = yaml.safe_load(config_path.read_text())
    assert "vasp_calculation_expert" in config
    assert config["vasp_calculation_expert"]["allow_delegation"] is False
    crew_source = Path("src/GlassCrewAgent/crew.py").read_text()
    source = crew_source.split("def vasp_calculation_expert", 1)[1].split("@task", 1)[0]
    for name in (
        "test_ssh_connection", "list_available_partitions",
        "run_complete_vasp_calculation_from_mp", "run_band_gap_calculation_from_mp",
        "parse_vasp_output", "plot_vasp_summary_plots",
    ):
        assert name in source
    assert "submit_vasp_job" not in source
    task_text = Path("src/GlassCrewAgent/config/tasks.yaml").read_text()
    assert "After any real VASP run" in task_text
    assert "delegate its actual inputs" in task_text


def test_complete_crew_constructs_with_project_local_storage():
    from src.GlassCrewAgent.crew import GlassCrew
    crew = GlassCrew().crew()
    roles = [agent.role for agent in crew.agents]
    assert any("VASP" in role for role in roles)
    vasp_agent = next(agent for agent in crew.agents if "VASP" in agent.role)
    assert len(vasp_agent.tools) == 6
    assert Path(os.environ["CREWAI_STORAGE_DIR"]).is_dir()


def test_cli_entrypoint_uses_project_src_imports():
    source = Path("src/GlassCrewAgent/main.py").read_text()
    assert "from src.GlassCrewAgent.crew import kickoff_with_input" in source
    compile(source, "src/GlassCrewAgent/main.py", "exec")


def test_tool_to_tool_alias_uses_func():
    with patch.object(platform.test_connection, "func", return_value="ok") as func:
        assert ssh_tool.func() == "ok"
        func.assert_called_once_with()


def test_api_is_explicitly_unsupported_without_fallback(monkeypatch):
    monkeypatch.setenv("VASP_CONNECTION_MODE", "api")
    with patch.object(platform, "_get_ssh") as get_ssh:
        result = ssh_tool.func()
    assert "unsupported/deprecated" in result
    assert "VASP_CONNECTION_MODE=ssh" in result
    assert "No automatic fallback" in result
    get_ssh.assert_not_called()


def test_missing_username_is_actionable(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPERCOMPUTING_USERNAME")
    monkeypatch.setenv("SUPERCOMPUTING_PRIVATE_KEY_PATH", str(tmp_path / "key"))
    with pytest.raises(platform.VaspPlatformError, match="SUPERCOMPUTING_USERNAME"):
        platform._get_ssh()


def test_private_key_path_error(monkeypatch, tmp_path):
    path = tmp_path / "missing-key"
    monkeypatch.setenv("SUPERCOMPUTING_PRIVATE_KEY_PATH", str(path))
    with pytest.raises(platform.VaspPlatformError, match=str(path)):
        platform._get_ssh()


def test_nonzero_remote_command_is_failure():
    ssh = FakeSSH([("", "permission denied", 13)])
    with pytest.raises(platform.VaspPlatformError, match="status 13"):
        platform._run_remote(ssh, "mkdir x")


@pytest.mark.parametrize("raw,expected", [
    ("~/vasp/job1", "/public/home/testuser/vasp/job1"),
    ("/public/home/testuser/vasp/job1", "/public/home/testuser/vasp/job1"),
    ("~/vasp//job1/", "/public/home/testuser/vasp/job1"),
    ("~/vasp/job with spaces", "/public/home/testuser/vasp/job with spaces"),
])
def test_remote_path_is_absolute_before_sftp(raw, expected):
    ssh = FakeSSH([("/public/home/testuser\n", "", 0)])
    assert platform._resolve_remote_path(ssh, raw, "testuser") == expected


@pytest.mark.parametrize("raw", ["~/../other/job", "/tmp/job", "/public/home/other/job"])
def test_remote_path_escape_is_rejected(raw):
    ssh = FakeSSH([("/public/home/testuser\n", "", 0)])
    with pytest.raises(platform.VaspPlatformError, match="escapes"):
        platform._resolve_remote_path(ssh, raw, "testuser")


@pytest.mark.parametrize("missing", ["POSCAR", "INCAR", "KPOINTS", "POTCAR", "vasp.slurm"])
def test_submission_rejects_missing_or_empty_input(tmp_path, missing):
    make_inputs(tmp_path)
    (tmp_path / "vasp.slurm").write_text("#!/bin/bash\n")
    (tmp_path / missing).write_text("") if (tmp_path / missing).exists() else None
    with pytest.raises(platform.VaspPlatformError):
        platform._validate_local_inputs(str(tmp_path))


def test_potcar_element_order_must_match_poscar(tmp_path):
    make_inputs(tmp_path)
    (tmp_path / "vasp.slurm").write_text("#!/bin/bash\n")
    (tmp_path / "POTCAR").write_text("TITEL = PAW_PBE O\n")
    with pytest.raises(platform.VaspPlatformError, match="element order mismatch"):
        platform._validate_local_inputs(str(tmp_path))


def test_slurm_script_scnet_module_env_and_no_login_execution(tmp_path, monkeypatch):
    make_inputs(tmp_path)
    monkeypatch.setenv("VASP_MODULE_NAME", "vasp-6.4.2-intelmpi2017_ioptcell")
    result = simulation.generate_slurm_script.func(str(tmp_path), "normal", 1, 32)
    assert "Error" not in result
    script = (tmp_path / "vasp.slurm").read_text()
    assert "module purge" in script
    assert "module load vasp-6.4.2-intelmpi2017_ioptcell" in script
    assert "/apprepo/vasp/6.4.2-intelmpi2017_ioptcell/scripts/env.sh" in script
    assert "ulimit -s unlimited" in script
    assert "srun --mpi=pmi2 vasp_std" in script
    assert "mpirun" not in script


def test_gamma_nonspin_uses_vasp_gam(tmp_path):
    make_inputs(tmp_path, kpoints="Gamma\n0\nGamma\n1 1 1\n0 0 0\n")
    simulation.generate_slurm_script.func(str(tmp_path), "normal")
    assert "srun --mpi=pmi2 vasp_gam" in (tmp_path / "vasp.slurm").read_text()


def test_spin_gamma_uses_vasp_std(tmp_path):
    make_inputs(tmp_path, incar="ISPIN = 2\n", kpoints="Gamma\n0\nGamma\n1 1 1\n0 0 0\n")
    simulation.generate_slurm_script.func(str(tmp_path), "normal")
    assert "srun --mpi=pmi2 vasp_std" in (tmp_path / "vasp.slurm").read_text()


@pytest.mark.parametrize("incar", ["NCORE = 5\n", "NPAR = 7\n", "NCORE = 4\nNPAR = 8\n"])
def test_parallelization_is_validated(tmp_path, incar):
    make_inputs(tmp_path, incar=incar)
    assert "Error" in simulation.generate_slurm_script.func(str(tmp_path), "normal", 1, 32)


def test_squeue_disappearance_uses_sacct_completed(monkeypatch):
    ssh = FakeSSH([("", "", 0), ("123|COMPLETED|2026-01-01|00:01:00\n", "", 0)])
    monkeypatch.setattr(platform, "_get_ssh", lambda: (ssh, Mock()))
    result = platform.check_job_status.func(123)
    assert "COMPLETED" in result and "Success: True" in result
    assert "sacct" in ssh.commands[1][0]


def test_fake_sftp_and_sbatch_complete_submission(tmp_path, monkeypatch):
    make_inputs(tmp_path)
    (tmp_path / "vasp.slurm").write_text("#!/bin/bash\nsrun --mpi=pmi2 vasp_std\n")
    ssh = FakeSSH([
        ("/public/home/testuser\n", "", 0),
        ("", "", 0),
        ("", "", 0),
        ("Submitted batch job 98765\n", "", 0),
    ])
    sftp = FakeSFTP()
    monkeypatch.setattr(platform, "_get_ssh", lambda: (ssh, sftp))
    result = platform.submit_vasp_job.func(str(tmp_path))
    assert "Job ID: 98765" in result
    assert len(sftp.uploads) == 5
    assert all(remote.startswith("/public/home/testuser/") for _, remote in sftp.uploads)
    assert all("~" not in remote for _, remote in sftp.uploads)
    submit_command = ssh.commands[-1][0]
    assert "sbatch vasp.slurm" in submit_command
    assert "vasp_std" not in submit_command


def test_existing_remote_directory_is_not_overwritten(tmp_path, monkeypatch):
    make_inputs(tmp_path)
    (tmp_path / "vasp.slurm").write_text("#!/bin/bash\n")
    ssh = FakeSSH([
        ("/public/home/testuser\n", "", 0),
        ("", "already exists", 1),
    ])
    sftp = FakeSFTP()
    monkeypatch.setattr(platform, "_get_ssh", lambda: (ssh, sftp))
    result = platform.submit_vasp_job.func(str(tmp_path))
    assert "Error creating remote directory" in result
    assert not sftp.uploads


def test_fake_result_download_uses_absolute_remote_path(tmp_path, monkeypatch):
    ssh = FakeSSH([(
        "-rw-r--r-- 1 user group 10 Jan 1 00:00 OUTCAR\n"
        "-rw-r--r-- 1 user group 10 Jan 1 00:00 CONTCAR\n", "", 0
    )])
    sftp = FakeSFTP()
    monkeypatch.setattr(platform, "_get_ssh", lambda: (ssh, sftp))
    result = platform.download_vasp_results.func(
        123, str(tmp_path), "/public/home/testuser/vasp/job1"
    )
    assert "Downloaded files (2)" in result
    assert (tmp_path / "output" / "OUTCAR").read_text() == "downloaded"
    assert ssh.commands[0][0].endswith("/public/home/testuser/vasp/job1")


@pytest.mark.parametrize("state", ["FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED"])
def test_terminal_failure_is_never_success(monkeypatch, state):
    ssh = FakeSSH([("", "", 0), (f"123|{state}|x|y\n", "", 0)])
    monkeypatch.setattr(platform, "_get_ssh", lambda: (ssh, Mock()))
    result = platform.check_job_status.func(123)
    assert f"status: {state}" in result
    assert "Success: False" in result


def test_dry_run_default_does_not_call_platform(monkeypatch, tmp_path):
    structure = tmp_path / "mp-1.json"
    structure.write_text("{}")
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    monkeypatch.setattr(simulation, "_call_tool", Mock(side_effect=[
        f"Structure saved to: {structure}", f"Directory: {input_dir}", "SLURM ready"
    ]))
    result = run_complete_vasp_calculation_from_mp.func("mp-1", "normal")
    assert "dry-run" in result
    assert simulation._call_tool.call_count == 3


@pytest.mark.parametrize("bad_value", [0.5, 2.0, 99, 1000.5, True])
def test_unsafe_kpoint_density_is_rejected_before_any_tool_call(monkeypatch, bad_value):
    call = Mock()
    monkeypatch.setattr(simulation, "_call_tool", call)
    result = run_band_gap_calculation_from_mp.func(
        "mp-149", "normal", kpoints_density=bad_value, submit=True
    )
    assert result.startswith("Error:")
    assert "KPPRA" in result or "integer" in result
    assert "No SSH connection or job submission was attempted" in result
    call.assert_not_called()


def test_safe_kppra_default_is_exposed_to_crewai():
    import inspect
    signature = inspect.signature(run_band_gap_calculation_from_mp.func)
    parameter = signature.parameters["kpoints_density"]
    assert parameter.default == 1000
    assert parameter.annotation in (int, "int")


def test_metal_band_structure_does_not_request_undefined_edges():
    band_structure = Mock()
    band_structure.is_metal.return_value = True
    result = simulation._band_structure_results(band_structure)
    assert result["band_gap"] == 0.0
    assert result["is_metal"] is True
    assert "vbm" not in result and "cbm" not in result
    band_structure.get_band_gap.assert_not_called()
    band_structure.get_vbm.assert_not_called()
    band_structure.get_cbm.assert_not_called()


def test_contcar_is_copied_as_scf_poscar(tmp_path):
    source = tmp_path / "relax" / "output" / "CONTCAR"
    source.parent.mkdir(parents=True)
    source.write_text("relaxed structure")
    target = tmp_path / "scf" / "input" / "POSCAR"
    assert simulation._copy_required_output(str(source), str(target), "Relaxation CONTCAR") == str(target)
    assert target.read_text() == "relaxed structure"


def test_missing_or_empty_contcar_stops_workflow(tmp_path):
    target = tmp_path / "scf" / "input" / "POSCAR"
    with pytest.raises(RuntimeError, match="missing or empty"):
        simulation._copy_required_output(str(tmp_path / "CONTCAR"), str(target), "Relaxation CONTCAR")
    empty = tmp_path / "empty-CONTCAR"
    empty.write_text("")
    with pytest.raises(RuntimeError, match="missing or empty"):
        simulation._copy_required_output(str(empty), str(target), "Relaxation CONTCAR")


def test_chgcar_is_copied_to_band_and_missing_stops(tmp_path):
    source = tmp_path / "scf" / "output" / "CHGCAR"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"charge-density")
    target = tmp_path / "band" / "input" / "CHGCAR"
    simulation._copy_required_output(str(source), str(target), "SCF CHGCAR")
    assert target.read_bytes() == b"charge-density"
    source.unlink()
    with pytest.raises(RuntimeError, match="SCF CHGCAR is missing or empty"):
        simulation._copy_required_output(str(source), str(target), "SCF CHGCAR")


def test_parser_missing_file_is_not_fake_success(tmp_path):
    result = parse_vasp_output.func(str(tmp_path / "OUTCAR"))
    assert result.startswith("Error:")
    assert "not found" in result


@pytest.mark.parametrize("requested", ["step", "input"])
def test_parser_resolves_workflow_output_directory(tmp_path, requested):
    from src.GlassCrewAgent.tools import vasp_analysis
    step = tmp_path / "band"
    output = step / "output"
    output.mkdir(parents=True)
    outcar = output / "OUTCAR"
    outcar.write_text("free  energy   TOTEN  = -1.2500 eV\n")
    path = step if requested == "step" else step / "input" / "OUTCAR"
    assert vasp_analysis._resolve_outcar_path(str(path)) == str(outcar)
    result = parse_vasp_output.func(str(path))
    assert '"final_energy": -1.25' in result


def test_plotter_resolves_step_to_downloaded_output(tmp_path):
    from src.GlassCrewAgent.tools import vasp_analysis
    step = tmp_path / "scf"
    output = step / "output"
    output.mkdir(parents=True)
    assert vasp_analysis._resolve_vasp_output_dir(str(step)) == str(output)


def test_line_mode_parser_uses_band_structure_not_raw_occupations(tmp_path):
    from src.GlassCrewAgent.tools import vasp_analysis
    (tmp_path / "KPOINTS").write_text("Line_mode KPOINTS file\n20\nLine_mode\nReciprocal\n")
    band_structure = Mock()
    band_structure.is_metal.return_value = False
    band_structure.get_band_gap.return_value = {
        "energy": 0.6082, "direct": False, "transition": "Gamma-X"
    }
    band_structure.get_vbm.return_value = {"energy": 5.6135}
    band_structure.get_cbm.return_value = {"energy": 6.2217}
    vasprun = Mock()
    vasprun.get_band_structure.return_value = band_structure
    result = vasp_analysis._line_mode_band_data(vasprun, str(tmp_path))
    assert result == {
        "band_gap": 0.6082,
        "vbm": 5.6135,
        "cbm": 6.2217,
        "direct_gap": False,
        "transition": "Gamma-X",
        "is_metal": False,
        "band_gap_method": "line-mode BandStructure",
    }


def test_combined_plot_accepts_pymatgen_tuple_return(tmp_path):
    from src.GlassCrewAgent.tools import vasp_analysis
    vasprun_path = tmp_path / "vasprun.xml"
    vasprun_path.write_text("placeholder")
    output = tmp_path / "combined.png"
    figure = Mock()
    fake_vasprun = Mock(complete_dos=Mock())
    fake_vasprun.get_band_structure.return_value = Mock()
    with patch("pymatgen.io.vasp.Vasprun", return_value=fake_vasprun), \
         patch("pymatgen.electronic_structure.plotter.BSDOSPlotter") as plotter:
        plotter.return_value.get_plot.return_value = (figure, Mock())
        result = vasp_analysis.plot_band_dos_combined.func(str(vasprun_path), str(output))
    assert result.startswith("Successfully")
    figure.savefig.assert_called_once()


def test_truncated_outcar_without_values_is_error(tmp_path):
    outcar = tmp_path / "OUTCAR"
    outcar.write_text("vasp started but output is truncated\n")
    result = parse_vasp_output.func(str(outcar))
    assert result.startswith("Error:")
    assert "No trustworthy" in result


def test_minimal_outcar_text_is_partial_success(tmp_path):
    outcar = tmp_path / "OUTCAR"
    outcar.write_text(
        "free  energy   TOTEN  =       -10.2500 eV\n"
        "energy  without entropy=      -10.2000\n"
        "E-fermi :  3.1415\n"
    )
    result = parse_vasp_output.func(str(outcar))
    assert '"final_energy": -10.25' in result
    assert '"energy_without_entropy": -10.2' in result
    assert '"fermi_level": 3.1415' in result
    assert '"partial": true' in result
