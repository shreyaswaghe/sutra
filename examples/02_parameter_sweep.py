"""
Parameter sweep — 2-D grid of runs with scalar and array observables.

Demonstrates the main synchronous workflow: declare a sweep over a
parameter grid, execute each configuration inside `sweep.run()`, attach a
mesh resource, and record multiple observables (scalars + 1-D array).

    uv run python examples/02_parameter_sweep.py [--serve]
"""

import argparse
import shutil
from pathlib import Path

import numpy as np
from sutra import Catalogue, Observable


# ── Synthetic physics ─────────────────────────────────────────────────────────

def drag(Re: float, aoa_deg: float) -> float:
    aoa = np.radians(aoa_deg)
    return 1.328 / Re**0.5 + 2 * np.sin(aoa) ** 2

def lift(Re: float, aoa_deg: float) -> float:
    return 2 * np.pi * np.sin(np.radians(aoa_deg)) * (1 + 0.8 / Re**0.5)

def residuals(Re: float, n: int = 60) -> np.ndarray:
    decay = 0.93 - 0.04 * np.log10(Re / 1e4)
    return np.array([decay ** i for i in range(n)])


# ── Sweep ─────────────────────────────────────────────────────────────────────

def run_sweep(cat_path: Path) -> None:
    cat = Catalogue.open(cat_path, name="Flat-plate study")

    # Establish the catalogue-scoped vocabulary up front. Any other sweep added
    # later in this catalogue can reuse these names and share rows.
    cat.declare_observables([
        Observable("setup.cell_count",   dtype="scalar",   unit="cells", stage="setup"),
        Observable("result.Cd",          dtype="scalar",   unit="-"),
        Observable("result.Cl",          dtype="scalar",   unit="-"),
        Observable("result.convergence", dtype="array_1d", unit="residual"),
    ])

    sweep = cat.create_sweep(
        name="Re_AoA",
        description="Flat-plate aerodynamics over Reynolds number × angle of attack.",
        parameters={
            "Re":  [1e4, 1e5, 1e6],
            "aoa": [0, 5, 10],
        },
        observables=[
            "setup.cell_count",
            "result.Cd",
            "result.Cl",
            "result.convergence",
            # result.Cl_Cd is sweep-local — derived metric specific to this sweep
            Observable("result.Cl_Cd", dtype="scalar", unit="-"),
        ],
    )

    # Fake mesh file — one per Re, shared across AoA runs (dedup by content hash)
    mesh_dir = cat_path / "meshes"
    mesh_dir.mkdir(exist_ok=True)

    for Re in [1e4, 1e5, 1e6]:
        mesh = mesh_dir / f"mesh_Re{Re:.0e}.stl"
        mesh.write_text(f"solid flat_plate_Re{Re:.0e}\nendsolid\n")

        for aoa in [0, 5, 10]:
            Cd, Cl = drag(Re, aoa), lift(Re, aoa)
            cells  = int(2000 * (Re / 1e4) ** 0.25)

            with sweep.run(Re=Re, aoa=aoa) as run:
                run.attach_resource("mesh", mesh, resource_type="surface_mesh",
                                    mime_type="model/stl")
                run.record("setup.cell_count",   cells)
                run.record("result.Cd",          Cd)
                run.record("result.Cl",          Cl)
                run.record("result.Cl_Cd",       Cl / max(Cd, 1e-12))
                run.record("result.convergence", residuals(Re))

    shutil.rmtree(mesh_dir)

    rows = cat._store.list_scalar_values_for_sweep(sweep.id)
    print(f"Sweep '{sweep.id}': {len(rows)} runs completed")
    print(f"  Cd range: [{min(r['result.Cd'] for r in rows):.4f}, "
          f"{max(r['result.Cd'] for r in rows):.4f}]")
    print(f"Catalogue: {cat_path}")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path",    default="./sweep_cat")
    ap.add_argument("--serve",   action="store_true")
    ap.add_argument("--port",    type=int, default=8000)
    ap.add_argument("--reset",   action="store_true")
    args = ap.parse_args()

    cat_path = Path(args.path)
    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)

    run_sweep(cat_path)

    if args.serve:
        import uvicorn
        from sutra.api.app import create_app
        print(f"\nOpen http://localhost:{args.port}\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=args.port)
