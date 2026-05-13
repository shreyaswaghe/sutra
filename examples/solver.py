"""
Standalone heat-equation solver — used by examples 05 and 06.

Reads parameters from a JSON file, runs an explicit FTCS scheme on the
1-D heat equation, writes results to ./output/, and prints a summary to
stdout.  Exits with code 1 if the stability criterion is violated.

    python examples/solver.py params.json
"""

import json
import sys
import os
from pathlib import Path

import numpy as np


def solve(params: dict) -> dict:
    k       = float(params.get("k",       0.1))    # thermal diffusivity
    nx      = int(  params.get("nx",      80))     # grid points
    dt      = float(params.get("dt",      0.0005)) # time step
    n_steps = int(  params.get("n_steps", 400))    # number of steps
    source  = float(params.get("source",  1.0))    # source amplitude

    dx = 1.0 / (nx - 1)
    r  = k * dt / dx ** 2
    if r > 0.5:
        print(
            f"STABILITY VIOLATION: r = {r:.3f} > 0.5 (k={k}, dt={dt}, nx={nx})",
            file=sys.stderr,
        )
        sys.exit(1)

    x = np.linspace(0.0, 1.0, nx)
    u = np.zeros(nx)

    residuals = []
    for step in range(n_steps):
        u_new             = u.copy()
        u_new[1:-1]       = (u[1:-1]
                             + r * (u[2:] - 2 * u[1:-1] + u[:-2])
                             + dt * source * np.sin(np.pi * x[1:-1]))
        u_new[0]          = 0.0
        u_new[-1]         = 0.0
        residuals.append(float(np.max(np.abs(u_new - u))))
        u = u_new

        if step % 100 == 0:
            print(f"  step {step:4d}/{n_steps}  residual={residuals[-1]:.3e}")

    return {
        "solution":      np.column_stack([x, u]),
        "residuals":     np.array(residuals),
        "max_value":     float(np.max(u)),
        "mean_value":    float(np.mean(u)),
        "final_residual": float(residuals[-1]),
    }


if __name__ == "__main__":
    params_file = sys.argv[1] if len(sys.argv) > 1 else "params.json"
    params = json.loads(Path(params_file).read_text())

    print(f"solver.py: k={params.get('k')}  nx={params.get('nx')}  "
          f"dt={params.get('dt')}  n_steps={params.get('n_steps')}")

    results = solve(params)

    out = Path("output")
    out.mkdir(exist_ok=True)
    np.savetxt(out / "solution.txt",   results["solution"],
               header="x  u",         comments="")
    np.savetxt(out / "residuals.txt",  results["residuals"])
    stats = {k: v for k, v in results.items()
             if k not in ("solution", "residuals")}
    (out / "stats.json").write_text(json.dumps(stats, indent=2))

    print(f"max_value={results['max_value']:.6f}  "
          f"final_residual={results['final_residual']:.2e}")
    print(f"Output written to {out}/")
