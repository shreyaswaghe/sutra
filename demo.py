"""
Sutra demo — populates a catalogue with example sweeps and starts the web UI.

Demonstrates the full Phase 0 + Phase 1 surface:

  • cat.declare_observables(...)  — catalogue-scoped vocabulary shared across sweeps
  • create_sweep(observables=[name, ...])  — reference shared obs by name; mix
    with Observable() objects for sweep-local additions
  • cat.create_study(...)  — group sweeps that belong to one campaign; roll up
    aggregate_stats across their member runs

Six sweep patterns are demonstrated:

  1. Re_AoA_sweep      — synchronous runs, scalars + 1D/2D array observables.
  2. grid_convergence  — grid refinement study.
  3. extractor_demo    — batch pattern: plan() / external execution / harvest().
  4. flow_visualisation— image observable (single contour) + image_set (labelled
                         y-slice stack) per run.
  5. capture_output    — SDK capture_output=True: stdout/stderr captured as resources.
  6. cli_wrapper       — sutra run wraps an external script with no SDK changes;
                         stdout/stderr captured, params file fingerprinted.
                         Run `sutra rerun <catalogue> <run_id>` to replay any run.

Sweeps 1-4 are grouped into a "Flat-plate aerodynamics" study; 5-6 into a
"1-D heat equation" study.

Usage:
    uv run python demo.py              # populate + start server
    uv run python demo.py --no-serve   # just populate the catalogue

Browse to http://localhost:8000 after starting.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np


# ── Synthetic physics helpers ─────────────────────────────────────────────────

def flat_plate_drag(Re: float, aoa_deg: float) -> float:
    """Simplified flat-plate drag coefficient."""
    aoa = np.radians(aoa_deg)
    Cd_friction = 1.328 / np.sqrt(Re)
    Cd_pressure = 2 * np.sin(aoa) ** 2
    return Cd_friction + Cd_pressure


def flat_plate_lift(Re: float, aoa_deg: float) -> float:
    aoa = np.radians(aoa_deg)
    return 2 * np.pi * np.sin(aoa) * (1 + 0.8 / np.sqrt(Re))


def fake_convergence(Re: float, n_iter: int = 80) -> np.ndarray:
    """Residual history that drops faster for higher Re."""
    decay = 0.92 - 0.04 * np.log10(Re / 1e4)
    noise = np.random.default_rng(int(Re)).normal(0, 0.02, n_iter)
    residuals = np.array([max(1e-8, decay**i + abs(noise[i])) for i in range(n_iter)])
    return residuals


def fake_surface_pressure(Re: float, aoa_deg: float, nx: int = 40, ny: int = 20) -> np.ndarray:
    """Synthetic 2-D surface pressure coefficient field."""
    x = np.linspace(0, 1, nx)
    y = np.linspace(0, 1, ny)
    X, Y = np.meshgrid(x, y)
    aoa = np.radians(aoa_deg)
    Cp = -np.sin(aoa) * (1 - X) * np.exp(-2 * Y) * (1 + 0.1 * np.log10(Re / 1e4))
    return Cp.astype(np.float32)


def fake_mesh_stl(name: str) -> bytes:
    """Minimal valid ASCII STL for demo resource attachment."""
    return (
        f"solid {name}\n"
        "  facet normal 0 0 1\n"
        "    outer loop\n"
        "      vertex 0 0 0\n"
        "      vertex 1 0 0\n"
        "      vertex 0 1 0\n"
        "    endloop\n"
        "  endfacet\n"
        f"endsolid {name}\n"
    ).encode()


# ── Demo population ───────────────────────────────────────────────────────────

def fake_solver_output(Re: float, aoa_deg: float, out_dir: Path) -> Path:
    """Simulate a C++ solver writing a plain-text output file."""
    Cd = flat_plate_drag(Re, aoa_deg)
    Cl = flat_plate_lift(Re, aoa_deg)
    conv = fake_convergence(Re, n_iter=50)

    out_file = out_dir / f"solver_Re{Re:.0e}_aoa{aoa_deg:.0f}.txt"
    lines = [
        f"drag_coeff  {Cd:.8f}",
        f"lift_coeff  {Cl:.8f}",
        "convergence_history " + " ".join(f"{v:.6e}" for v in conv),
    ]
    out_file.write_text("\n".join(lines))
    return out_file


def parse_drag(path: Path) -> float:
    for line in path.read_text().splitlines():
        if line.startswith("drag_coeff"):
            return float(line.split()[1])
    raise ValueError(f"drag_coeff not found in {path}")


def parse_lift(path: Path) -> float:
    for line in path.read_text().splitlines():
        if line.startswith("lift_coeff"):
            return float(line.split()[1])
    raise ValueError(f"lift_coeff not found in {path}")


def parse_convergence(path: Path) -> np.ndarray:
    for line in path.read_text().splitlines():
        if line.startswith("convergence_history"):
            return np.array([float(v) for v in line.split()[1:]])
    raise ValueError(f"convergence_history not found in {path}")


def populate(catalogue_path: Path) -> None:
    from collections import Counter
    from sutra import Catalogue, Observable

    print(f"Populating catalogue at {catalogue_path}")
    cat = Catalogue.open(catalogue_path, name="Flat-plate demo")

    # ── Catalogue vocabulary ──────────────────────────────────────────────
    # Observables shared across multiple sweeps are declared once at catalogue
    # scope. Each sweep that needs them just references the name; the rows are
    # canonical (one observable_id) across all consuming sweeps.
    cat.declare_observables([
        Observable("setup.cell_count",       dtype="scalar",   unit="cells",    stage="setup"),
        Observable("result.drag_coeff",      dtype="scalar",   unit="-"),
        Observable("result.lift_coeff",      dtype="scalar",   unit="-"),
        Observable("result.convergence",     dtype="array_1d", unit="residual"),
        Observable("result.max_value",       dtype="scalar",   unit="K"),
        Observable("result.final_residual",  dtype="scalar",   unit="-"),
    ])

    # ── Sweep 1: Reynolds × angle-of-attack ───────────────────────────────
    print("  Creating sweep 1: Re × AoA study…")
    sweep1 = cat.create_sweep(
        name="Re_AoA_sweep",
        description="Flat-plate aerodynamics across Reynolds number and angle of attack",
        parameters={
            "Re":  [1e4, 3e4, 1e5, 3e5, 1e6],
            "aoa": [0, 2, 5, 8, 12, 16],
        },
        observables=[
            # Shared (catalogue-scoped, referenced by name) — these become one
            # canonical observable row across sweep 1, 2, 3, 4.
            "setup.cell_count",
            "result.drag_coeff",
            "result.lift_coeff",
            "result.convergence",
            # Sweep-local (passed as Observable objects) — only this sweep
            # records them.
            Observable("setup.mesh_quality",     dtype="scalar",   unit="-",  stage="setup"),
            Observable("result.lift_drag_ratio", dtype="scalar",   unit="-"),
            Observable("result.surface_Cp",      dtype="array_2d", unit="Pa"),
        ],
    )

    # Write a shared mesh resource to a temp file, then attach per-run
    tmp_dir = Path(tempfile.mkdtemp())
    for Re in [1e4, 3e4, 1e5, 3e5, 1e6]:
        mesh_file = tmp_dir / f"mesh_Re{Re:.0e}.stl"
        mesh_file.write_bytes(fake_mesh_stl(f"flat_plate_Re{Re:.0e}"))

        for aoa in [0, 2, 5, 8, 12, 16]:
            Cd = flat_plate_drag(Re, aoa)
            Cl = flat_plate_lift(Re, aoa)
            cell_count = int(5000 * (Re / 1e4) ** 0.3)
            mesh_quality = np.clip(0.85 + 0.1 * np.log10(Re / 1e4) - 0.005 * aoa, 0.6, 0.99)

            with sweep1.run(Re=Re, aoa=aoa) as run:
                run.attach_resource("mesh", mesh_file, resource_type="surface_mesh",
                                    mime_type="model/stl")
                run.record("setup.mesh_quality",    mesh_quality)
                run.record("setup.cell_count",       cell_count)
                run.record("result.drag_coeff",      Cd)
                run.record("result.lift_coeff",      Cl)
                run.record("result.lift_drag_ratio", Cl / max(Cd, 1e-9))
                run.record("result.convergence",     fake_convergence(Re))
                run.record("result.surface_Cp",      fake_surface_pressure(Re, aoa))

    print(f"    → {len([1e4,3e4,1e5,3e5,1e6]) * 6} runs completed")

    # ── Sweep 2: grid-resolution study at fixed Re ────────────────────────
    print("  Creating sweep 2: grid-resolution study…")
    sweep2 = cat.create_sweep(
        name="grid_convergence",
        description="Grid refinement study at Re=1e5, AoA=5° to assess spatial discretisation error",
        parameters={
            "refinement_level": [1, 2, 3, 4, 5],
        },
        observables=[
            "setup.cell_count",
            "result.drag_coeff",
            "result.lift_coeff",
            "result.convergence",
        ],
    )

    base_cells = 1000
    for level in [1, 2, 3, 4, 5]:
        cells = base_cells * (4 ** (level - 1))
        noise = 1 + 0.05 / level * np.random.default_rng(level).normal()
        with sweep2.run(refinement_level=level) as run:
            run.record("setup.cell_count",   cells)
            run.record("result.drag_coeff",  flat_plate_drag(1e5, 5) * noise)
            run.record("result.lift_coeff",  flat_plate_lift(1e5, 5) * noise)
            run.record("result.convergence", fake_convergence(1e5, n_iter=60))

    print(f"    → 5 runs completed")

    # ── Sweep 3: extractor pattern (plan → run externally → harvest) ──────
    print("  Creating sweep 3: extractor demo (plan + harvest)…")
    sweep3 = cat.create_sweep(
        name="extractor_demo",
        description=(
            "Demonstrates the plan/harvest pattern: runs are pre-created as "
            "'pending', an external process writes output files, then harvest() "
            "pulls observables from those files via registered extractors."
        ),
        parameters={
            "Re":  [1e4, 1e5, 1e6],
            "aoa": [0, 5, 10],
        },
        observables=[
            "result.drag_coeff",
            "result.lift_coeff",
            "result.convergence",
        ],
    )

    # Register extractors — these are pure Python callables that know how to
    # read the solver's output file format.
    sweep3.add_extractor("result.drag_coeff",  "solver_output", parse_drag)
    sweep3.add_extractor("result.lift_coeff",  "solver_output", parse_lift)
    sweep3.add_extractor("result.convergence", "solver_output", parse_convergence)

    # Phase 1: plan() pre-creates pending Run records without executing anything.
    configs = [{"Re": Re, "aoa": aoa} for Re in [1e4, 1e5, 1e6] for aoa in [0, 5, 10]]
    run_objs = sweep3.plan(configs)

    # Phase 2: "external solver" runs — in practice this would be a Slurm job
    # array or any subprocess; here we simulate it in-process.
    solver_dir = tmp_dir / "solver_outputs"
    solver_dir.mkdir(parents=True, exist_ok=True)

    from sutra.sdk import Run
    from sutra.core.models import RunStatus

    for run_obj, cfg in zip(run_objs, configs):
        # Simulate an external solver writing output
        out_file = fake_solver_output(cfg["Re"], cfg["aoa"], solver_dir)

        # Resume updates status running → completed and attaches the resource
        with Run.resume(catalogue_path, run_obj.id) as run:
            run.attach_resource("solver_output", out_file, resource_type="solver_output")

    # Phase 3: harvest() runs extractors and marks runs as 'harvested'
    n_harvested = sweep3.harvest()
    print(f"    → {len(configs)} runs planned; {n_harvested} harvested")

    shutil.rmtree(tmp_dir)

    # ── Sweep 4: image observables (pressure contour per run) ─────────────────
    # Each run records a rendered PNG as a 'image' observable alongside scalars.
    # Open a run's detail page to see the contour image inline.
    print("  Creating sweep 4: image observables…")
    import io as _io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sweep4 = cat.create_sweep(
        name="flow_visualisation",
        description=(
            "Demonstrates visual observables: each run records a pressure-contour "
            "PNG (image), a labelled stack of y-slice contours (image_set), and "
            "the usual scalars alongside."
        ),
        parameters={
            "Re":  [1e4, 1e5, 1e6],
            "aoa": [0, 5, 10, 15],
        },
        observables=[
            "result.drag_coeff",
            "result.lift_coeff",
            "result.convergence",
            Observable("result.pressure_contour", dtype="image"),
            Observable("result.y_slices",         dtype="image_set"),
        ],
    )

    vis_tmp = Path(tempfile.mkdtemp())
    vis_solver_dir = vis_tmp / "solver_out"
    vis_solver_dir.mkdir()

    def _render_contour(Cp_field: np.ndarray, title: str) -> bytes:
        fig, ax = plt.subplots(figsize=(4, 2.5), dpi=90)
        im = ax.imshow(Cp_field, origin="lower", aspect="auto", cmap="RdBu_r",
                       vmin=-0.4, vmax=0.4)
        fig.colorbar(im, ax=ax, shrink=0.8, label="Cp")
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("x/c", fontsize=8)
        ax.set_ylabel("y/c", fontsize=8)
        ax.tick_params(labelsize=7)
        fig.tight_layout()
        buf = _io.BytesIO()
        fig.savefig(buf, format="png")
        plt.close(fig)
        return buf.getvalue()

    for Re in [1e4, 1e5, 1e6]:
        for aoa in [0, 5, 10, 15]:
            Cp = fake_surface_pressure(Re, aoa)
            pressure_png = _render_contour(Cp, f"Re={Re:.0e}  AoA={aoa}°")

            # image_set: y-slice stack — same field viewed at 4 chord positions.
            # Each frame is labelled; the UI can render a scrubber to step through.
            y_slice_frames = [
                (_render_contour(Cp * (0.6 + 0.1 * i),
                                 f"Re={Re:.0e}  AoA={aoa}°  y/c={0.2*i:.1f}"),
                 f"y/c={0.2 * i:.1f}")
                for i in range(5)
            ]

            out_file = fake_solver_output(Re, aoa, vis_solver_dir)
            with sweep4.run(Re=Re, aoa=aoa) as run:
                run.attach_resource("solver_output", out_file,
                                    resource_type="solver_output")
                run.record("result.drag_coeff",       flat_plate_drag(Re, aoa))
                run.record("result.lift_coeff",       flat_plate_lift(Re, aoa))
                run.record("result.convergence",      fake_convergence(Re))
                run.record("result.pressure_contour", pressure_png)
                run.record("result.y_slices",         y_slice_frames)

    shutil.rmtree(vis_tmp)
    print(f"    → {3 * 4} runs completed")

    # ── Sweep 5: capture_output=True ─────────────────────────────────────────
    # When capture_output=True, everything printed inside sweep.run() is mirrored
    # to the terminal AND stored as a 'stdout' resource on the run record.
    # Open any run's detail page and click the stdout resource to read the log.
    print("  Creating sweep 5: capture_output demo…")
    sweep5_cap = cat.create_sweep(
        name="capture_output",
        description=(
            "SDK capture_output=True: stdout/stderr from the run body are captured "
            "and stored as resources alongside scalar and array observables."
        ),
        parameters={
            "k":  [0.05, 0.1, 0.2],
            "nx": [60, 100],
        },
        observables=[
            "result.max_value",
            "result.final_residual",
            Observable("result.residuals", dtype="array_1d"),
        ],
    )

    def _heat_solver_inline(k: float, nx: int, n_steps: int = 350) -> dict:
        """1-D heat equation — explicit FTCS.  Prints progress to stdout."""
        dx = 1.0 / (nx - 1)
        dt = 0.45 * dx ** 2 / k   # largest stable step with safety margin
        r  = k * dt / dx ** 2     # always ~0.45 by construction
        x   = np.linspace(0.0, 1.0, nx)
        u   = np.zeros(nx)
        res = []
        print(f"  heat_solver: k={k}  nx={nx}  r={r:.4f}  steps={n_steps}")
        for step in range(n_steps):
            u_new         = u.copy()
            u_new[1:-1]   = (u[1:-1]
                             + r * (u[2:] - 2 * u[1:-1] + u[:-2])
                             + dt * np.sin(np.pi * x[1:-1]))
            u_new[0] = u_new[-1] = 0.0
            res.append(float(np.max(np.abs(u_new - u))))
            u = u_new
            if (step + 1) % (n_steps // 4) == 0:
                print(f"    step {step+1}/{n_steps}  residual={res[-1]:.3e}")
        print(f"  done: max={float(np.max(u)):.6f}  final_res={res[-1]:.2e}")
        return {"max_value": float(np.max(u)), "final_residual": res[-1],
                "residuals": np.array(res)}

    for k in [0.05, 0.1, 0.2]:
        for nx in [60, 100]:
            with sweep5_cap.run(capture_output=True, k=k, nx=nx) as run:
                result = _heat_solver_inline(k=k, nx=nx)
                run.record("result.max_value",      result["max_value"])
                run.record("result.final_residual", result["final_residual"])
                run.record("result.residuals",      result["residuals"])

    # Verify a stdout resource was captured
    sample = cat._store.list_runs(sweep5_cap.id)[0]
    rtypes = [r.resource_type for r in cat._store.list_resources_for_run(sample.id)]
    print(f"    → 6 runs completed; sample run resources: {rtypes}")

    # ── Sweep 6: CLI wrapper (sutra run) ──────────────────────────────────────
    print("  Creating sweep 6: CLI wrapper demo (sutra run)…")
    sweep6_cli = cat.create_sweep(
        name="cli_wrapper",
        description=(
            "sutra run wraps examples/solver.py — an external script with no SDK "
            "calls. stdout and stderr are captured and fingerprinted automatically. "
            "Use `sutra rerun` to replay any run. "
            "Open the Coverage tab and select 'k' × 'nx' to see the 3×3 grid."
        ),
        parameters={
            "k":  [0.05, 0.1, 0.2],
            "nx": [60,   80,  120],
        },
        observables=["result.max_value", "result.final_residual"],
    )

    # Extractors: parse the captured stdout resource to pull scalar values.
    # solver.py prints "max_value=X  final_residual=Y" on its last output line.
    def _parse_stdout_max(path: Path) -> float:
        for line in reversed(path.read_text(errors="replace").splitlines()):
            for part in line.split():
                if part.startswith("max_value="):
                    return float(part.split("=")[1])
        raise ValueError("max_value not found in stdout")

    def _parse_stdout_res(path: Path) -> float:
        for line in reversed(path.read_text(errors="replace").splitlines()):
            for part in line.split():
                if part.startswith("final_residual="):
                    return float(part.split("=")[1])
        raise ValueError("final_residual not found in stdout")

    sweep6_cli.add_extractor("result.max_value",      "stdout", _parse_stdout_max)
    sweep6_cli.add_extractor("result.final_residual", "stdout", _parse_stdout_res)

    cli_params_dir = catalogue_path / "cli_params"
    cli_params_dir.mkdir(exist_ok=True)

    # Compute a stable dt per (k, nx): dt = 0.4 * dx² / k  (CFL safety margin 0.4)
    cli_configs = [
        {"k": k, "nx": nx,
         "dt": round(0.4 / (k * (nx - 1) ** 2), 8),
         "n_steps": 300, "source": 1.0}
        for k in [0.05, 0.1, 0.2]
        for nx in [60, 80, 120]
    ]

    first_cli_run_id = None
    for i, params in enumerate(cli_configs):
        params_file = cli_params_dir / f"p_{i:02d}.json"
        params_file.write_text(json.dumps(params))

        cmd = [
            sys.executable, "-m", "sutra", "run",
            str(catalogue_path),
            "--sweep",  str(sweep6_cli.id),
            "--params", str(params_file),
            "--reason", f"grid point {i}: k={params['k']} nx={params['nx']}",
            "--allow-dirty",
            "--",
            sys.executable, "examples/solver.py", str(params_file),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"    [warn] run {i} failed (exit {result.returncode}): "
                  f"{result.stderr.strip()[:120]}")
        elif first_cli_run_id is None:
            runs6 = cat._store.list_runs(sweep6_cli.id)
            if runs6:
                first_cli_run_id = runs6[0].id

    runs6 = cat._store.list_runs(sweep6_cli.id)
    counts6 = Counter(r.status.value for r in runs6)
    print(f"    → {len(cli_configs)} runs submitted via sutra run: {dict(counts6)}")

    # Harvest scalar observables from the captured stdout resources
    n_harvested = sweep6_cli.harvest()
    print(f"    → {n_harvested} runs harvested (max_value + final_residual extracted)")

    if first_cli_run_id:
        print(f"    → To replay: sutra rerun {catalogue_path} {first_cli_run_id}")

    # ── Studies: group related sweeps for cross-sweep rollup ───────────────
    print("  Creating studies (cross-sweep groupings)…")
    aero = cat.create_study(
        name="Flat-plate aerodynamics",
        description=(
            "Coordinated aerodynamics campaign — direct sweep, grid convergence, "
            "extractor-pattern variant, and the visualised version. They share "
            "the catalogue-scoped result.drag_coeff / result.lift_coeff / "
            "result.convergence vocabulary."
        ),
    )
    for sw in (sweep1, sweep2, sweep3, sweep4):
        aero.add_sweep(sw)

    heat = cat.create_study(
        name="1-D heat equation",
        description="Heat solver runs — both inline (capture_output) and CLI-wrapped.",
    )
    heat.add_sweep(sweep5_cap)
    heat.add_sweep(sweep6_cli)

    aero_stats = aero.aggregate_stats()
    if aero_stats and "result.drag_coeff" in aero_stats:
        s = aero_stats["result.drag_coeff"]
        print(f"    → '{aero.name}': aggregate result.drag_coeff "
              f"across {s['n']} values: mean={s['mean']:.4g}")

    print("Done.")


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--path", default="./demo_catalogue",
                        help="Catalogue directory (created if absent)")
    parser.add_argument("--no-serve", action="store_true",
                        help="Only populate; do not start the web server")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reset", action="store_true",
                        help="Delete existing catalogue before populating")
    args = parser.parse_args()

    cat_path = Path(args.path)

    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)
        print(f"Removed {cat_path}")

    if not (cat_path / ".sutra" / "catalogue.db").exists():
        populate(cat_path)
    else:
        print(f"Catalogue already exists at {cat_path}  (use --reset to repopulate)")

    if not args.no_serve:
        import uvicorn
        from sutra.api.app import create_app

        app = create_app(cat_path)
        print(f"\nOpen http://localhost:{args.port} in your browser\n")
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
