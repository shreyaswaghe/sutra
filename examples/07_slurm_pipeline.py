"""
Integration example: Sutra + slurm-pipeline
============================================

What is slurm-pipeline?
-----------------------
slurm-pipeline (https://github.com/buttenschoen-lab-umass/slurm-pipeline) is a
Python library for running **ensemble** simulations on a Slurm HPC cluster.

The core idea: for each point in a parameter grid (e.g. all combinations of
Reynolds number and angle-of-attack), you want N independent realisations —
either to capture stochastic variability or to estimate statistical uncertainty.
slurm-pipeline automates submitting those N×M jobs as Slurm array jobs, waiting
for them to finish, and calling your analysis code once all N realisations for
each parameter point have completed.

Key concepts
------------
ParameterScan
    Defines the model class, the parameter grid (``scan_params``), and how many
    realisations to run per point (``n_simulations_per_point``).  It also holds
    your analysis functions:

    * ``analysis_functions``          — called per realisation; produce per-run
                                        scalars/arrays stored in result.analysis
    * ``ensemble_analysis_functions`` — called once per parameter point with the
                                        full list of SimulationResult objects

SimulationResult (what your analysis functions receive)
    result.time        — time array from the simulation
    result.solution    — state trajectory (shape: [n_timesteps, n_vars])
    result.params      — parameter dict for this realisation {"Re": 1e4, ...}
    result.analysis    — dict of per-realisation quantities from analysis_functions
    result.output_dir  — NFS directory where slurm-pipeline stored the job output

SlurmPipeline / SlurmConfig
    SlurmConfig declares Slurm resource directives (partition, CPUs, memory).
    SlurmPipeline.submit_parameter_scan() submits everything and returns a job ID.

How Sutra fits in
-----------------
Sutra pre-creates a Run record for every parameter point before jobs are
submitted.  On each compute node, after the ensemble finishes, the
``make_sutra_ensemble_recorder`` adapter:

  1. Reads the run map (JSON file on NFS) to identify which Run UUID matches
     this parameter point — using tolerant float comparison, not array-task order.
  2. Opens Run.resume_by_uuid() (pending → running → completed/failed).
  3. Auto-attaches output files from result.output_dir using glob patterns.
  4. Calls your extractor functions and records scalars/arrays as observables.

The catalogue lives on NFS so the login node and all compute nodes share it.

Running this example locally (no Slurm or slurm-pipeline required)
-------------------------------------------------------------------
    uv run python examples/07_slurm_pipeline.py [--reset] [--serve]

The example simulates exactly what would happen on compute nodes — fake
SimulationResult objects, synthetic output files, and the adapter call — so
you can see the full round-trip without a cluster.
"""

from __future__ import annotations

import shutil
import statistics
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from sutra import Catalogue, Observable
from sutra.integrations.slurm_pipeline import make_sutra_ensemble_recorder


# ─────────────────────────────────────────────────────────────────────────────
# Simulating slurm-pipeline's SimulationResult
#
# In real usage this class comes from slurm_pipeline.SimulationResult.
# The adapter only uses .params, .analysis, and .output_dir.
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SimulationResult:
    """Mirrors slurm_pipeline.SimulationResult (minimal interface)."""
    time: Any           # time points
    solution: Any       # state trajectory
    params: dict        # {"Re": 1e4, "aoa": 5.0, ...}
    sim_id: int
    analysis: dict = field(default_factory=dict)   # from analysis_functions
    output_dir: str | None = None                  # NFS path to job output


# ─────────────────────────────────────────────────────────────────────────────
# Physics model
#
# In real usage this would be a class with __init__, random_ic(), simulate().
# slurm-pipeline instantiates it once per realisation and calls simulate().
# ─────────────────────────────────────────────────────────────────────────────

def _run_one_simulation(Re: float, aoa: float, seed: int, output_dir: Path) -> SimulationResult:
    """One realisation of a stochastic flat-plate simulation.

    slurm-pipeline would run this on a compute node, then collect results[0..N-1]
    and call ensemble_analysis_functions with the full list.
    """
    rng = np.random.default_rng(seed)

    t = np.linspace(0, 10, 200)

    # Deterministic drag/lift (Blasius flat-plate + thin-airfoil theory)
    aoa_r = np.radians(aoa)
    Cd_det = 1.328 / Re**0.5 + 2 * np.sin(aoa_r) ** 2
    Cl_det = 2 * np.pi * np.sin(aoa_r) * (1 + 0.8 / Re**0.5)

    # Stochastic fluctuations — each realisation has slightly different Cd/Cl
    Cd = float(Cd_det * (1 + rng.normal(0, 0.02)))
    Cl = float(Cl_det * (1 + rng.normal(0, 0.03)))

    # Convergence residual history (what analysis_functions would compute)
    convergence = np.array([max(1e-8, 0.88**i + rng.normal(0, 0.003)) for i in range(80)])

    # Write output files to the job's output directory
    # (In real usage the solver does this; we simulate it here)
    output_dir.mkdir(parents=True, exist_ok=True)
    np.save(output_dir / "solution.npy", rng.standard_normal((200, 4)))
    (output_dir / "run.log").write_text(
        f"Re={Re:.4e}  aoa={aoa}  seed={seed}\n"
        f"Cd={Cd:.6f}  Cl={Cl:.6f}\n"
        f"converged in 80 iterations\n"
    )

    # Fake state trajectory (2D: [velocity_x, velocity_y, pressure, temperature])
    solution = rng.standard_normal((len(t), 4))

    return SimulationResult(
        time=t,
        solution=solution,
        params={"Re": Re, "aoa": aoa},
        sim_id=seed,
        analysis={"Cd": Cd, "Cl": Cl, "convergence": convergence},
        output_dir=str(output_dir),
    )


def run_ensemble(Re: float, aoa: float, n: int, job_output_dir: Path) -> list[SimulationResult]:
    """Run N realisations — slurm-pipeline does this across N array tasks."""
    return [_run_one_simulation(Re, aoa, seed=i, output_dir=job_output_dir / f"task_{i:03d}") for i in range(n)]


# ─────────────────────────────────────────────────────────────────────────────
# LOGIN NODE — runs before job submission
#
# 1. Create the catalogue (on NFS in a real workflow).
# 2. Declare observables and plan one Run per parameter point.
# 3. Write the run map so compute nodes can match params → UUID.
# 4. Build the recorder and attach it to ParameterScan.
# 5. Submit via SlurmPipeline (shown as comments — requires the library).
# ─────────────────────────────────────────────────────────────────────────────

def login_node_setup(cat_path: Path, run_map_path: Path) -> tuple[Any, list]:
    """Set up the catalogue, plan runs, and build the ensemble recorder."""

    # ── 1. Create catalogue ───────────────────────────────────────────────
    cat = Catalogue.open(cat_path, name="slurm-pipeline demo")

    sweep = cat.create_sweep(
        name="Re_aoa_ensemble",
        description="Ensemble drag/lift sweep — 20 stochastic realisations per point.",
        parameters={
            "Re":  [1e4, 1e5, 1e6],
            "aoa": [0.0, 5.0, 10.0],
        },
        observables=[
            # Ensemble-averaged scalars
            Observable("result.mean_Cd",   dtype="scalar",   unit="-",
                       description="Ensemble mean drag coefficient"),
            Observable("result.mean_Cl",   dtype="scalar",   unit="-",
                       description="Ensemble mean lift coefficient"),
            Observable("result.std_Cd",    dtype="scalar",   unit="-",
                       description="Ensemble std dev of Cd (uncertainty)"),
            # Ensemble-mean convergence history (1D array)
            Observable("result.convergence", dtype="array_1d", unit="residual"),
        ],
    )

    # ── 2. Plan runs — one per parameter point ────────────────────────────
    configs = [
        {"Re": Re, "aoa": aoa}
        for Re  in [1e4, 1e5, 1e6]
        for aoa in [0.0, 5.0, 10.0]
    ]
    runs = sweep.plan(configs, allow_dirty=True)
    print(f"[LOGIN]  Planned {len(runs)} runs")

    # ── 3. Write run map to NFS ───────────────────────────────────────────
    # Each entry: {"run_uuid": "run-...", "params": {"Re": ..., "aoa": ...}}
    # Compute nodes read this to map their (Re, aoa) back to a Run UUID.
    sweep.write_run_map(run_map_path, runs)
    print(f"[LOGIN]  Run map → {run_map_path}")

    # ── 4. Build the ensemble recorder ───────────────────────────────────
    #
    # output_patterns tells Sutra to auto-attach files from result.output_dir.
    # Since each of our N realisations writes to its own subdirectory, we point
    # at the ensemble-level output dir (results[0].output_dir one level up) —
    # in this demo we pass the parent via output_dir template instead.
    #
    # extractors receive the full list[SimulationResult] and must return a
    # scalar or numpy array matching the observable's declared dtype.
    #
    record_to_sutra = make_sutra_ensemble_recorder(
        catalogue_path=cat_path,
        run_map_path=run_map_path,
        output_patterns=["*.csv"],          # auto-attach CSV summary files
        extractors={
            "result.mean_Cd": lambda res: float(
                statistics.mean(r.analysis["Cd"] for r in res)
            ),
            "result.mean_Cl": lambda res: float(
                statistics.mean(r.analysis["Cl"] for r in res)
            ),
            "result.std_Cd": lambda res: float(
                statistics.stdev(r.analysis["Cd"] for r in res)
            ),
            "result.convergence": lambda res: np.mean(
                np.stack([r.analysis["convergence"] for r in res]), axis=0
            ),
        },
        skip_if_completed=True,
    )

    # ── 5. What real submission looks like (requires slurm-pipeline) ──────
    #
    # from slurm_pipeline import ParameterScan, SlurmPipeline, SlurmConfig
    #
    # scan = ParameterScan(
    #     MyFluidModel,                           # your model class
    #     base_params={},
    #     integrator_params={"dt": 1e-3, "t_end": 200.0},
    #     scan_params={"Re": [1e4, 1e5, 1e6], "aoa": [0.0, 5.0, 10.0]},
    #     analysis_functions={
    #         # Called per realisation — results go into result.analysis
    #         "Cd": lambda t, sol, m: compute_drag(t, sol, m),
    #         "Cl": lambda t, sol, m: compute_lift(t, sol, m),
    #         "convergence": lambda t, sol, m: compute_residuals(sol),
    #     },
    #     ensemble_analysis_functions={
    #         # Called once per parameter point with all N results
    #         "sutra": record_to_sutra,
    #     },
    # )
    #
    # config = SlurmConfig.for_cpu_intensive(
    #     job_name="Re_aoa_scan",
    #     partition="general",
    #     cpus_per_task=4,         # cores per realisation
    # )
    # pipeline = SlurmPipeline(nfs_workdir="/nfs/results/slurm_workdir")
    # job_id = pipeline.submit_parameter_scan(scan, config, n_simulations_per_point=20)
    #
    # # Block until all jobs finish, then harvest file-based observables
    # sweep.wait_for_completion(poll_interval=60)

    return sweep, record_to_sutra, runs


# ─────────────────────────────────────────────────────────────────────────────
# COMPUTE NODE — what each Slurm job does
#
# In real usage slurm-pipeline handles all of this automatically.  It runs
# N simulations for one parameter point, collects SimulationResult objects,
# and calls ensemble_analysis_functions["sutra"](results).
#
# We simulate that call here for every parameter point so the example is
# fully self-contained.
# ─────────────────────────────────────────────────────────────────────────────

def simulate_compute_nodes(
    record_to_sutra,
    configs: list[dict],
    job_output_base: Path,
    n_per_point: int = 20,
) -> None:
    """Simulate slurm-pipeline calling ensemble_analysis_functions per point."""

    for cfg in configs:
        Re, aoa = cfg["Re"], cfg["aoa"]

        # slurm-pipeline runs N simulations and collects results
        job_dir = job_output_base / f"Re{Re:.0e}_aoa{aoa:.0f}"
        ensemble = run_ensemble(Re, aoa, n=n_per_point, job_output_dir=job_dir)

        # Write a per-ensemble CSV summary (for output_patterns demo)
        summary = job_dir / "ensemble_summary.csv"
        summary.write_text(
            "sim_id,Cd,Cl\n"
            + "\n".join(f"{r.sim_id},{r.analysis['Cd']:.6f},{r.analysis['Cl']:.6f}"
                        for r in ensemble)
        )

        # Set output_dir to the ensemble-level directory so output_patterns
        # picks up the summary CSV (not the per-task subdirectories).
        # In real usage slurm-pipeline sets result.output_dir per realisation;
        # here we attach it on the first result to point at the ensemble dir.
        ensemble[0].output_dir = str(job_dir)

        # slurm-pipeline calls record_to_sutra(ensemble) — this is the key line
        recorded = record_to_sutra(ensemble)

        tag = f"Re={Re:.0e}  aoa={aoa:.0f}°"
        scalar_summary = "  ".join(
            f"{k.split('.')[-1]}={v:.4f}"
            for k, v in recorded.items()
            if isinstance(v, (int, float))
        )
        print(f"[COMPUTE] {tag:<22}  {scalar_summary}")


# ─────────────────────────────────────────────────────────────────────────────
# LOGIN NODE — browse results
# ─────────────────────────────────────────────────────────────────────────────

def print_results(cat_path: Path) -> None:
    from sutra.core.models import RunStatus
    from sutra.core.store import Store

    store = Store(cat_path / ".sutra" / "catalogue.db")
    cat_db = store.list_catalogues()[0]
    sweep_db = store.list_sweeps(cat_db.id)[0]

    runs = store.list_runs(sweep_db.id)
    completed = [r for r in runs if r.status == RunStatus.completed]
    print(f"\n[LOGIN]  {len(completed)}/{len(runs)} runs completed")

    rows = store.list_scalar_values_for_sweep(sweep_db.id)
    if rows:
        cds = sorted(r["result.mean_Cd"] for r in rows if "result.mean_Cd" in r)
        cls = sorted(r["result.mean_Cl"] for r in rows if "result.mean_Cl" in r)
        stds = [r["result.std_Cd"] for r in rows if "result.std_Cd" in r]
        print(f"[LOGIN]  mean_Cd range:  [{cds[0]:.4f}, {cds[-1]:.4f}]")
        print(f"[LOGIN]  mean_Cl range:  [{cls[0]:.4f}, {cls[-1]:.4f}]")
        print(f"[LOGIN]  std_Cd range:   [{min(stds):.5f}, {max(stds):.5f}]")

    resource_count = sum(len(store.list_resources_for_run(r.id)) for r in completed)
    print(f"[LOGIN]  {resource_count} resource files attached (ensemble CSVs)")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main(cat_path: Path, serve: bool = False, port: int = 8000) -> None:
    run_map_path = cat_path / "run_map.json"
    job_output_base = cat_path / "job_outputs"

    configs = [
        {"Re": Re, "aoa": aoa}
        for Re  in [1e4, 1e5, 1e6]
        for aoa in [0.0, 5.0, 10.0]
    ]

    print("=" * 60)
    print("  Sutra + slurm-pipeline integration demo")
    print("=" * 60)
    print()

    sweep, record_to_sutra, runs = login_node_setup(cat_path, run_map_path)

    print()
    simulate_compute_nodes(record_to_sutra, configs, job_output_base, n_per_point=20)

    print_results(cat_path)
    print(f"\nCatalogue: {cat_path}")

    if serve:
        import uvicorn
        from sutra.api.app import create_app
        print(f"\nOpen http://localhost:{port}\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=port)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(
        description="Sutra + slurm-pipeline integration demo (locally runnable)."
    )
    ap.add_argument("--path",  default="./slurm_pipeline_cat")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--port",  type=int, default=8000)
    ap.add_argument("--reset", action="store_true",
                    help="Delete the catalogue directory before running.")
    args = ap.parse_args()

    cat_path = Path(args.path)
    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)

    main(cat_path, serve=args.serve, port=args.port)
