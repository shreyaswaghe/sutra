"""
Batch / harvest pattern — for simulations that run outside Python.

Three phases:
  1. plan()    — pre-create pending Run records (no execution yet).
  2. execute   — an external process (subprocess, MPI job, etc.) runs each job
                 and writes output files.  Represented here by Run.resume().
  3. harvest() — walk completed runs, invoke registered extractor functions
                 to pull observables from the output files.

This pattern is useful when the solver is a compiled binary or MPI job.
The catalogue tracks provenance even though Python never ran the solver itself.

NOTE on CLI harvesting:
    Extractor functions are Python code, not stored in the catalogue.
    To harvest from the command line, put your extractors in a file that
    defines register(sweep), then pass it to the CLI:

        sutra harvest ./batch_cat 1 --extractors extractors.py

    Without --extractors the CLI warns and extracts nothing.

    uv run python examples/03_batch_harvest.py [--serve]

Slurm variant (dry-run — generates wrapper script without submitting):
    uv run python examples/03_batch_harvest.py --slurm-dry-run
"""

import argparse
import shutil
import tempfile
from pathlib import Path

import numpy as np
from sutra import Catalogue, Observable
from sutra.sdk import Run


# ── Synthetic solver I/O ──────────────────────────────────────────────────────

def write_solver_output(Re: float, aoa: float, out_path: Path) -> None:
    """Simulate a solver writing a plain-text results file."""
    aoa_r = np.radians(aoa)
    Cd = 1.328 / Re**0.5 + 2 * np.sin(aoa_r)**2
    Cl = 2 * np.pi * np.sin(aoa_r) * (1 + 0.8 / Re**0.5)
    conv = [0.92**i for i in range(50)]
    out_path.write_text(
        f"Cd {Cd:.8f}\n"
        f"Cl {Cl:.8f}\n"
        f"convergence {' '.join(f'{v:.6e}' for v in conv)}\n"
    )


# ── Extractors (pure functions: Path → value) ─────────────────────────────────

def extract_Cd(path: Path) -> float:
    return float(next(l for l in path.read_text().splitlines()
                      if l.startswith("Cd")).split()[1])

def extract_Cl(path: Path) -> float:
    return float(next(l for l in path.read_text().splitlines()
                      if l.startswith("Cl")).split()[1])

def extract_convergence(path: Path) -> np.ndarray:
    line = next(l for l in path.read_text().splitlines()
                if l.startswith("convergence"))
    return np.array([float(v) for v in line.split()[1:]])


# ── Main demo ─────────────────────────────────────────────────────────────────

def run_demo(cat_path: Path, slurm_dry_run: bool = False) -> None:
    cat = Catalogue.open(cat_path, name="Batch demo")

    sweep = cat.create_sweep(
        name="batch_Re_AoA",
        description="plan/harvest pattern — solver runs externally.",
        parameters={
            "Re":  [1e4, 1e5, 1e6],
            "aoa": [0, 5, 10],
        },
        observables=[
            Observable("result.Cd",          dtype="scalar",   unit="-"),
            Observable("result.Cl",          dtype="scalar",   unit="-"),
            Observable("result.convergence", dtype="array_1d", unit="residual"),
        ],
    )

    # Register extractors: observable name + resource name/type → callable
    sweep.add_extractor("result.Cd",          "solver_output", extract_Cd)
    sweep.add_extractor("result.Cl",          "solver_output", extract_Cl)
    sweep.add_extractor("result.convergence", "solver_output", extract_convergence)

    # ── Phase 1: plan ─────────────────────────────────────────────────────
    configs = [{"Re": Re, "aoa": aoa}
               for Re in [1e4, 1e5, 1e6] for aoa in [0, 5, 10]]
    pending_runs = sweep.plan(configs)
    print(f"Phase 1: planned {len(pending_runs)} runs (status=pending)")

    if slurm_dry_run:
        user_script = cat_path / "run_job.sh"
        user_script.write_text("#!/bin/bash\n# Resource directives go here:\n# #SBATCH --partition=cpu\n# #SBATCH --time=1:00:00\npython my_solver.py\n")
        script = sweep.submit_slurm(user_script, dry_run=True)
        print("\n── Generated Slurm wrapper (dry run) ──")
        print(script)
        return

    # ── Phase 2: external execution (simulated in-process) ───────────────
    tmp = Path(tempfile.mkdtemp())
    for run_obj, cfg in zip(pending_runs, configs):
        out = tmp / f"out_Re{cfg['Re']:.0e}_aoa{cfg['aoa']}.txt"
        write_solver_output(cfg["Re"], cfg["aoa"], out)

        with Run.resume(cat_path, run_obj.id) as run:
            run.attach_resource("solver_output", out, resource_type="solver_output")

    print(f"Phase 2: {len(pending_runs)} jobs executed, output files attached")

    # ── Phase 3: harvest ──────────────────────────────────────────────────
    n = sweep.harvest()
    print(f"Phase 3: {n} runs harvested (observables extracted)")

    shutil.rmtree(tmp)

    rows = cat._store.list_scalar_values_for_sweep(sweep.id)
    cds = sorted(r["result.Cd"] for r in rows)
    print(f"  Cd range: [{cds[0]:.4f}, {cds[-1]:.4f}]")
    print(f"Catalogue: {cat_path}")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path",           default="./batch_cat")
    ap.add_argument("--serve",          action="store_true")
    ap.add_argument("--port",           type=int, default=8000)
    ap.add_argument("--reset",          action="store_true")
    ap.add_argument("--slurm-dry-run",  action="store_true",
                    help="Generate Slurm wrapper script without executing anything.")
    args = ap.parse_args()

    cat_path = Path(args.path)
    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)

    run_demo(cat_path, slurm_dry_run=args.slurm_dry_run)

    if args.serve:
        import uvicorn
        from sutra.api.app import create_app
        print(f"\nOpen http://localhost:{args.port}\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=args.port)
