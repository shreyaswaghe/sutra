"""
SDK capture_output — record all print() output from a run automatically.

When capture_output=True is passed to sweep.run(), Sutra intercepts
sys.stdout and sys.stderr for the duration of the context manager.
Output is mirrored to the terminal in real time AND stored as 'stdout'
and 'stderr' resources on the run record.  This works even for failed runs.

    uv run python examples/06_capture_output.py [--serve] [--reset]

After running, open a run's detail page and click the 'stdout' resource
to read the captured log.
"""

import argparse
import shutil
from pathlib import Path

import numpy as np
from sutra import Catalogue, Observable


# ── Synthetic solver (pure Python, no external script needed) ─────────────────

def run_heat_solver(k: float, nx: int, n_steps: int, source: float) -> dict:
    dt = 0.0005
    dx = 1.0 / (nx - 1)
    r  = k * dt / dx ** 2

    if r > 0.5:
        raise ValueError(
            f"Stability violated: r={r:.3f} > 0.5  (k={k}, dt={dt}, nx={nx})"
        )

    x = np.linspace(0.0, 1.0, nx)
    u = np.zeros(nx)
    residuals = []

    print(f"Starting solver: k={k}  nx={nx}  n_steps={n_steps}  r={r:.4f}")

    for step in range(n_steps):
        u_new       = u.copy()
        u_new[1:-1] = (u[1:-1]
                       + r * (u[2:] - 2 * u[1:-1] + u[:-2])
                       + dt * source * np.sin(np.pi * x[1:-1]))
        u_new[0] = u_new[-1] = 0.0
        residuals.append(float(np.max(np.abs(u_new - u))))
        u = u_new

        if (step + 1) % (n_steps // 4) == 0:
            print(f"  step {step+1:4d}/{n_steps}  residual={residuals[-1]:.3e}")

    print(f"Done: max_value={float(np.max(u)):.6f}  "
          f"final_residual={residuals[-1]:.2e}")
    return {
        "max_value":      float(np.max(u)),
        "mean_value":     float(np.mean(u)),
        "final_residual": float(residuals[-1]),
        "residuals":      np.array(residuals),
    }


# ── Main demo ─────────────────────────────────────────────────────────────────

def run_demo(cat_path: Path) -> None:
    cat = Catalogue.open(cat_path, name="Capture output demo")

    sweep = cat.create_sweep(
        name="heat_capture",
        description="SDK capture_output=True — stdout/stderr stored as run resources.",
        parameters={
            "k":  [0.05, 0.1, 0.15, 0.2],
            "nx": [60, 100],
        },
        observables=[
            Observable("result.max_value",      dtype="scalar", unit="K"),
            Observable("result.mean_value",     dtype="scalar", unit="K"),
            Observable("result.final_residual", dtype="scalar", unit="-"),
            Observable("result.residuals",      dtype="array_1d", unit="-"),
        ],
    )

    configs = [
        {"k": k, "nx": nx}
        for k in [0.05, 0.1, 0.15, 0.2]
        for nx in [60, 100]
    ]

    for cfg in configs:
        k, nx = cfg["k"], cfg["nx"]
        print(f"\n── k={k}  nx={nx} ──")
        try:
            # capture_output=True: all print() inside the block is stored as
            # a 'stdout' resource AND still appears on your terminal.
            with sweep.run(capture_output=True, k=k, nx=nx) as run:
                results = run_heat_solver(k=k, nx=nx, n_steps=400, source=1.0)
                run.record("result.max_value",      results["max_value"])
                run.record("result.mean_value",     results["mean_value"])
                run.record("result.final_residual", results["final_residual"])
                run.record("result.residuals",      results["residuals"])

        except Exception as exc:
            # Even for failed runs, captured output is still attached.
            print(f"  [failed] {exc}")

    # ── Verify resources ──────────────────────────────────────────────────────
    runs = cat._store.list_runs(sweep.id)
    print(f"\n── Verification ──")
    for run_db in runs[:3]:
        resources = cat._store.list_resources_for_run(run_db.id)
        rtypes = [r.resource_type for r in resources]
        params = run_db.parameters
        print(f"  run {run_db.id}  k={params.get('k')}  nx={params.get('nx')}  "
              f"status={run_db.status.value}  resources={rtypes}")

    # ── Read back one captured stdout ─────────────────────────────────────────
    if runs:
        resources = cat._store.list_resources_for_run(runs[0].id)
        stdout_res = next((r for r in resources if r.resource_type == "stdout"), None)
        if stdout_res:
            rs_root = cat_path / ".sutra" / "resources"
            content = (rs_root / stdout_res.rel_path).read_bytes().decode(errors="replace")
            print(f"\n  Captured stdout for run {runs[0].id}:\n")
            for line in content.splitlines():
                print(f"    {line}")

    print(f"\nCatalogue: {cat_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path",  default="./capture_cat")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--port",  type=int, default=8000)
    args = ap.parse_args()

    cat_path = Path(args.path)
    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)

    run_demo(cat_path)

    if args.serve:
        import uvicorn
        from sutra.api.app import create_app
        print(f"\nOpen http://localhost:{args.port}\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=args.port)
