# AGENTS.md

## Quick start
```bash
conda activate GlassCrewAgent
pip install -e .
python app.py                              # Web UI at :5000
python src/GlassCrewAgent/main.py          # CLI
python -m pytest tests/test_MPtools.py -v  # single test
python -m pytest tests/ -v                 # all tests
```

## Architecture
- **Framework**: CrewAI with `@CrewBase` decorator, YAML config (`config/agents.yaml`, `config/tasks.yaml`), sequential process
- **Package layout**: `src/` dir (`package_dir={"": "src"}` in setup.py), imports use `src.GlassCrewAgent.*`
- **3 entry points**: `main.py` → `kickoff_with_input()`, `app.py` → `crew.kickoff(inputs=...)` via SSE, `crew.py` → `handle_user_goal()`
- **Web UI**: Flask SSE streaming via `step_callback`, 2 tabs (Running Log + Result View), results autosaved to `output/`
- **7 agents**: searcher, mp_agent, composition_generator, fdtd_simulation_agent, reviewer, manager, vasp_calculation_expert
- **manager** is the only agent with `allow_delegation: true` — delegates to other agents

## Tooling gotchas

### VASP (4-layer architecture)
- `vasp_tools.py` (entry layer, 6 tools) → re-exports from `vasp_platform`, `vasp_simulation`, `vasp_analysis`
- **NEVER call `@tool`-decorated functions directly** from another tool — use `.func()`: `run_complete_vasp_calculation_from_mp.func(mp_id)`
- Connection mode: `VASP_CONNECTION_MODE` env var (`ssh` or `api`); API mode needs `SCNET_API_USER/ACCESS_KEY/SECRET_KEY`
- SFTP can't resolve `~` → always `realpath` remote dirs
- scnet.cn home is `/public/home/{user}/` not `/home/{user}/`
- After loading VASP module, must source `env.sh`; strip `vasp-` prefix from module name for dir path
- Band gap: use `run_band_gap_calculation_from_mp` (3-step: relax → SCF → non-SCF band structure), not single static

### Meep FDTD
- Workflow order: `clear_current_simulation` → `create_simulation_cell` → geometry → source → `initialize_simulation` → monitors → `run_simulation_until_time` → analysis
- `run_simulation_until_time` is the step that actually runs the sim; results don't exist before it
- Frequency units: `f = 1/λ(μm)`, e.g. 589nm → f≈1.7
- `add_flux_monitor` requires `fcen`, `df`, `nfreq` params
- `mp.get_flux_freqs()` for frequency points, don't manually `linspace`

### Composition generator
- All optical params must be pure floats: `1.50` not `"1.50"` or `"nd=1.50"`
- Output includes all 77 possible components — don't filter low-concentration ones

## Testing
- `./tests/` has pytest tests and standalone scripts. Dirs are flat (no `__init__.py` except root `__init__.py`)
- VASP end-to-end: `python tests/test_vasp_end_to_end.py [mp-id]`
- VASP upload only: `python tests/test_vasp_upload_existing.py`
- Meep simulator test: `python tests/test_meep_tools.py`
- Always run `conda run -n GlassCrewAgent` prefix for one-off scripts, `conda activate` for interactive

## Output
- Reports: `output/final_glass_report_{timestamp}.md` + `output/final_glass_report.md` (latest)
- Meep: `output/meep_simulations/`
- VASP: `src/GlassCrewAgent/data/vasp_calculations/`
