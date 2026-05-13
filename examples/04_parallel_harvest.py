"""
Parallel harvest — running extractor functions concurrently across runs.

The harvest(workers=N) option runs extractor functions for different runs
in a thread pool.  All SQLite and HDF5 writes are serialised back on the
calling thread, so there is no data-corruption risk.

Use this when:
  - You have many runs to harvest (dozens or more)
  - The machine has spare CPU/IO capacity
  - Extractor functions are I/O or CPU bound (parsing large output files)

Do NOT use this (keep workers=1) when:
  - Active simulations are running on the same machine
  - Extractor functions are not thread-safe (e.g. they write global state)

CLI equivalent:
    sutra harvest ./parallel_cat 1 --extractors extractors.py --workers 4

    uv run python examples/04_parallel_harvest.py
"""

import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from sutra import Catalogue, Observable
from sutra.sdk import Run

CATALOGUE_PATH = Path("./parallel_cat")
N_RE  = 5
N_AOA = 6   # 30 runs total


# ── Synthetic solver output ───────────────────────────────────────────────────

def write_output(Re: float, aoa: float, path: Path) -> None:
    aoa_r = np.radians(aoa)
    Cd = 1.328 / Re**0.5 + 2 * np.sin(aoa_r)**2
    Cl = 2 * np.pi * np.sin(aoa_r) * (1 + 0.8 / Re**0.5)
    # 5000-point convergence history — larger file, heavier parse
    conv = np.geomspace(1.0, 1e-8, 5000)
    path.write_text(
        f"Cd {Cd:.10f}\n"
        f"Cl {Cl:.10f}\n"
        f"convergence {' '.join(f'{v:.8e}' for v in conv)}\n"
    )


# ── Extractors ────────────────────────────────────────────────────────────────

def extract_Cd(path: Path) -> float:
    return float(next(l for l in path.read_text().splitlines()
                      if l.startswith("Cd")).split()[1])


def extract_Cl(path: Path) -> float:
    return float(next(l for l in path.read_text().splitlines()
                      if l.startswith("Cl")).split()[1])


def extract_convergence(path: Path) -> np.ndarray:
    line = next(l for l in path.read_text().splitlines()
                if l.startswith("convergence"))
    arr = np.array([float(v) for v in line.split()[1:]])
    # Simulate post-processing: FFT + smoothing, representative of real
    # field-data extraction where compute dominates over disk I/O
    smoothed = np.convolve(arr, np.ones(50) / 50, mode="same")
    _ = np.fft.rfft(smoothed)
    return arr


# ── Setup ─────────────────────────────────────────────────────────────────────

def setup_sweep(cat_path: Path) -> tuple:
    if cat_path.exists():
        shutil.rmtree(cat_path)

    cat = Catalogue.open(cat_path, name="Parallel harvest demo")
    sweep = cat.create_sweep(
        name="Re_AoA_parallel",
        parameters={
            "Re":  list(np.geomspace(1e3, 1e7, N_RE)),
            "aoa": list(range(0, N_AOA * 5, 5)),
        },
        observables=[
            Observable("result.Cd",          dtype="scalar",   unit="-"),
            Observable("result.Cl",          dtype="scalar",   unit="-"),
            Observable("result.convergence", dtype="array_1d", unit="residual"),
        ],
    )
    sweep.add_extractor("result.Cd",          "solver_output", extract_Cd)
    sweep.add_extractor("result.Cl",          "solver_output", extract_Cl)
    sweep.add_extractor("result.convergence", "solver_output", extract_convergence)

    configs = [
        {"Re": Re, "aoa": aoa}
        for Re  in np.geomspace(1e3, 1e7, N_RE)
        for aoa in range(0, N_AOA * 5, 5)
    ]
    pending = sweep.plan(configs)
    print(f"Planned {len(pending)} runs")

    # Simulate external solver: write output files and attach to runs
    tmp = Path(tempfile.mkdtemp())
    for run_obj, cfg in zip(pending, configs):
        out = tmp / f"out_Re{cfg['Re']:.0e}_aoa{cfg['aoa']}.txt"
        write_output(cfg["Re"], cfg["aoa"], out)
        with Run.resume(cat_path, run_obj.id) as run:
            run.attach_resource("solver_output", out, resource_type="solver_output")

    shutil.rmtree(tmp)
    return cat, sweep


# ── Timing comparison ─────────────────────────────────────────────────────────

def time_harvest(sweep, workers: int, force: bool = True) -> float:
    t0 = time.perf_counter()
    n = sweep.harvest(force=force, workers=workers)
    elapsed = time.perf_counter() - t0
    return n, elapsed


def main() -> None:
    cat, sweep = setup_sweep(CATALOGUE_PATH)
    n_runs = N_RE * N_AOA

    print(f"\n{'─' * 48}")
    print(f"{'workers':>10}  {'runs':>6}  {'time (s)':>10}  {'speedup':>8}")
    print(f"{'─' * 48}")

    # Sequential baseline
    n, t_seq = time_harvest(sweep, workers=1)
    print(f"{'1 (sequential)':>10}  {n:>6}  {t_seq:>10.3f}  {'1.0×':>8}")

    # Parallel with increasing worker counts
    for w in [2, 4, 8]:
        n, t_par = time_harvest(sweep, workers=w, force=True)
        speedup = t_seq / t_par if t_par > 0 else float("inf")
        print(f"{w:>10}  {n:>6}  {t_par:>10.3f}  {speedup:>7.1f}×")

    print(f"{'─' * 48}")
    print(f"\nCatalogue: {CATALOGUE_PATH.resolve()}")
    print("Run `uv run sutra serve ./parallel_cat` to inspect results.")


if __name__ == "__main__":
    main()
