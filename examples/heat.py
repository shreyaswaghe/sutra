"""1-D heat equation (FTCS) — demonstrates the CLI-wrap + extractor pattern.

Two ways this module gets used:

  1. demo.py imports `populate(cat, quick=...)`, which fans out runs by shelling
     `sutra run` on this same file (so each run captures stdout + is rerunnable
     via `sutra rerun`). This is the realistic pattern for wrapping an external
     binary that knows nothing about Sutra.

  2. CLI:  `python examples/heat.py params.json out.h5`
     Pure solver. Reads a JSON params file, writes an HDF5 trajectory, prints
     scalar summary on stdout. Sutra is not involved here — that's the point.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np

import io as _io
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# ── Solver ─────────────────────────────────────────────────────────────────────

def solve(k: float, nx: int, source_amp: float, n_steps: int, dump_every: int = 4):
    """FTCS heat equation with sinusoidal source on a unit interval, zero BCs.

    Returns (T_history (n_dumps, nx), residuals (n_steps,), x (nx,), times (n_dumps,)).
    """
    dx = 1.0 / (nx - 1)
    dt = 0.4 * dx * dx / k                                # CFL-safe explicit step
    x  = np.linspace(0.0, 1.0, nx)
    src = source_amp * np.sin(np.pi * x)
    u   = np.zeros(nx)

    T_history, times, residuals = [], [], []
    for step in range(n_steps):
        u_new = u.copy()
        u_new[1:-1] = (
            u[1:-1]
            + (k * dt / dx**2) * (u[2:] - 2 * u[1:-1] + u[:-2])
            + dt * src[1:-1]
        )
        u_new[0] = u_new[-1] = 0.0
        residuals.append(float(np.max(np.abs(u_new - u))))
        u = u_new
        if step % dump_every == 0:
            T_history.append(u.copy())
            times.append(step * dt)
    return np.array(T_history), np.array(residuals), x, np.array(times)


def _render_spacetime(T_hist: np.ndarray, x: np.ndarray, times: np.ndarray) -> bytes:
    fig, ax = plt.subplots(figsize=(4.2, 2.6), dpi=110)
    im = ax.imshow(T_hist.T, origin="lower", aspect="auto", cmap="inferno",
                   extent=[times[0], times[-1], x[0], x[-1]])
    fig.colorbar(im, ax=ax, label="T")
    ax.set_xlabel("time")
    ax.set_ylabel("x")
    fig.tight_layout()
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


# ── Solver-as-CLI entrypoint (the part `sutra run` wraps) ──────────────────────

def _cli_main(params_path: str, h5_path: str) -> None:
    """Stdin-free solver. Prints `key=value` summary lines so the extractor can
    parse them from the captured stdout resource."""
    params = json.loads(Path(params_path).read_text())
    T_hist, res, x, times = solve(
        k=params["k"], nx=params["nx"],
        source_amp=params["source_amp"], n_steps=params["n_steps"],
    )
    with h5py.File(h5_path, "w") as f:
        f.create_dataset("T", data=T_hist.astype(np.float32), compression="gzip")
        f.create_dataset("x",         data=x.astype(np.float32))
        f.create_dataset("times",     data=times.astype(np.float32))
        f.create_dataset("residuals", data=res.astype(np.float32))
        for key, val in params.items():
            f.attrs[key] = val

    # Scalar summary on the last line — extractors read this from captured stdout.
    print(f"params: k={params['k']} nx={params['nx']} src={params['source_amp']}")
    print(f"steps={params['n_steps']}  dt-stable nx={params['nx']}  CFL=0.4")
    print(f"summary  max_T={float(T_hist[-1].max()):.6f}  "
          f"final_residual={float(res[-1]):.6e}  "
          f"steady_T={float(np.mean(T_hist[-1])):.6f}")


# ── Sutra integration: populate(cat) called by demo.py ─────────────────────────

def populate(cat, *, quick: bool = True):
    """Create the heat-equation sweeps. Returns (main_sweep, gridconv_sweep, study)."""
    from sutra import Observable

    cat.declare_observables([
        Observable("result.max_T",          dtype="scalar",   unit="K"),
        Observable("result.final_residual", dtype="scalar",   unit="-"),
        Observable("result.steady_T",       dtype="scalar",   unit="K"),
        Observable("result.residuals",      dtype="array_1d", unit="-"),
        Observable("result.T_final",        dtype="array_1d", unit="K"),
        Observable("result.spacetime",      dtype="image"),
    ])

    if quick:
        main_grid     = [(k, nx, src) for k in [0.05, 0.1, 0.2]
                                       for nx in [60, 100, 160]
                                       for src in [1.0]]
        gridconv_grid = [(0.1, nx, 1.0) for nx in [40, 80, 160, 320]]
        n_steps = 200
    else:
        main_grid     = [(k, nx, src) for k in [0.02, 0.05, 0.1, 0.2, 0.5]
                                       for nx in [60, 120, 200, 320]
                                       for src in [0.5, 1.5]]
        gridconv_grid = [(0.1, nx, 1.0) for nx in [40, 80, 160, 320, 640]]
        n_steps = 600

    main = cat.create_sweep(
        name="heat_main_scan",
        description="1-D heat equation under sinusoidal forcing; explicit FTCS. "
                    "Each run is invoked via `sutra run` so stdout + stable params "
                    "fingerprint are captured automatically.",
        parameters={
            "k":          sorted({g[0] for g in main_grid}),
            "nx":         sorted({g[1] for g in main_grid}),
            "source_amp": sorted({g[2] for g in main_grid}),
        },
        observables=[
            "result.max_T", "result.final_residual", "result.steady_T",
            "result.residuals", "result.T_final", "result.spacetime",
        ],
    )
    _execute_sweep(cat, main, main_grid, n_steps)

    gridconv = cat.create_sweep(
        name="heat_grid_convergence",
        description="Grid refinement at fixed (k=0.1, source=1.0). Pair with the "
                    "main scan via the 'Heat-equation calibration' study to "
                    "estimate spatial discretisation error.",
        parameters={
            "k":          [0.1],
            "nx":         sorted({g[1] for g in gridconv_grid}),
            "source_amp": [1.0],
        },
        observables=[
            "result.max_T", "result.final_residual", "result.steady_T",
            "result.residuals", "result.T_final", "result.spacetime",
        ],
    )
    _execute_sweep(cat, gridconv, gridconv_grid, n_steps)

    study = cat.create_study(
        name="Heat-equation calibration",
        description="Main parameter scan + grid-convergence sub-study. Share the "
                    "same scalar observables so cross-sweep aggregation works.",
    )
    study.add_sweep(main)
    study.add_sweep(gridconv)
    return main, gridconv, study


def _execute_sweep(cat, sweep, grid, n_steps: int) -> None:
    """Run each (k, nx, src) by shelling `sutra run examples/heat.py` so the
    stdout + params-file fingerprint are captured and the run is rerunnable.
    Then harvest scalars from the captured stdout, and re-record arrays / images
    in a second pass (the CLI doesn't speak Sutra)."""
    catalogue_path = Path(cat._root).resolve()
    tmp_dir = Path(tempfile.mkdtemp(prefix="heat_"))
    self_path = Path(__file__).resolve()

    # First pass: shell `sutra run` to dispatch each config + capture stdout.
    for i, (k, nx, src) in enumerate(grid):
        params = {"k": k, "nx": nx, "source_amp": src, "n_steps": n_steps}
        params_file = tmp_dir / f"p_{i:03d}.json"
        h5_file     = tmp_dir / f"traj_{i:03d}.h5"
        params_file.write_text(json.dumps(params))

        cmd = [
            sys.executable, "-m", "sutra", "run",
            str(catalogue_path),
            "--sweep",  str(sweep.id),
            "--params", str(params_file),
            "--reason", f"k={k} nx={nx} src={src}",
            "--allow-dirty",
            "--",
            sys.executable, str(self_path), str(params_file), str(h5_file),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"    [warn] heat run {i} failed: {r.stderr.strip()[:160]}")
            continue

        # Locate the just-created run (most-recent completed run matching params).
        runs = [r for r in cat._store.list_runs(sweep.id)
                if r.parameters.get("k") == k and r.parameters.get("nx") == nx
                and r.parameters.get("source_amp") == src]
        if not runs:
            continue
        run_row = max(runs, key=lambda r: r.created_at)

        # Re-open the run to attach the h5 + record arrays/image.
        from sutra.sdk import Run
        T_hist, res, x, times = solve(k=k, nx=nx, source_amp=src, n_steps=n_steps)
        spacetime_png = _render_spacetime(T_hist, x, times)
        with Run.resume(catalogue_path, run_row.id) as run:
            run.attach_resource("trajectory", h5_file, resource_type="trajectory",
                                mime_type="application/x-hdf5")
            run.record("result.residuals", res)
            run.record("result.T_final",   T_hist[-1])
            run.record("result.spacetime", spacetime_png)

    # Second pass: extract scalars from captured stdout.
    sweep.add_extractor("result.max_T",          "stdout", _parse_stdout("max_T"))
    sweep.add_extractor("result.final_residual", "stdout", _parse_stdout("final_residual"))
    sweep.add_extractor("result.steady_T",       "stdout", _parse_stdout("steady_T"))
    sweep.harvest()


def _parse_stdout(key: str):
    def _parser(path: Path) -> float:
        for line in reversed(path.read_text(errors="replace").splitlines()):
            for part in line.split():
                if part.startswith(f"{key}="):
                    return float(part.split("=", 1)[1])
        raise ValueError(f"{key}= not found in stdout")
    return _parser


def demo() -> None:
    """Smoke check: solve once + assert basic invariants."""
    T_hist, res, x, _ = solve(k=0.1, nx=40, source_amp=1.0, n_steps=200)
    assert T_hist.shape[1] == 40
    assert (T_hist >= 0).all() and (T_hist[-1] > 0).any()
    assert res[-1] < res[0]
    print(f"ok: max_T={T_hist[-1].max():.4f}  final_res={res[-1]:.2e}")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        _cli_main(sys.argv[1], sys.argv[2])
    elif len(sys.argv) == 1:
        demo()
    else:
        sys.exit(f"usage: {sys.argv[0]} [params.json out.h5]")
