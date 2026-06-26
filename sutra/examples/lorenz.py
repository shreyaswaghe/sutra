"""Lorenz '63 system — chaos parameter scan.

  dx/dt = σ (y - x)
  dy/dt = x (ρ - z) - y
  dz/dt = xy - β z

The (σ=10, β=8/3) plane and ρ as the bifurcation parameter:
  ρ < 1                 → origin stable
  1 < ρ < 24.74         → two stable fixed points
  ρ > 24.74             → strange attractor (chaos)

Sutra surface this example highlights:
  - dense sweep with many small runs (good test of the UI's filter+plot scale)
  - paired array_1d observables (x(t), y(t), z(t)) for cross-axis plot building
  - twin image observables (xy and xz projections) — the user can pick which
    in PlotCard / image cell
  - simple HDF5 trajectory (one dataset)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np

import io as _io
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def integrate(sigma: float, rho: float, beta: float,
              x0: float, dt: float, n_steps: int):
    """RK4 integration. Returns (T, 3) array."""
    def f(state):
        x, y, z = state
        return np.array([sigma * (y - x), x * (rho - z) - y, x * y - beta * z])

    out = np.empty((n_steps, 3), dtype=np.float32)
    state = np.array([x0, x0, x0 + 0.5], dtype=np.float64)
    for i in range(n_steps):
        out[i] = state
        k1 = f(state)
        k2 = f(state + 0.5 * dt * k1)
        k3 = f(state + 0.5 * dt * k2)
        k4 = f(state + dt * k3)
        state = state + (dt / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)
    return out


def largest_lyapunov(traj: np.ndarray, sigma: float, rho: float, beta: float,
                     dt: float, n_renorm: int = 50) -> float:
    """Crude Benettin estimator on the trajectory's late portion."""
    n = len(traj)
    if n < 2 * n_renorm:
        return float("nan")
    base = traj[n // 2:].astype(np.float64)
    delta = np.array([1e-7, 0.0, 0.0])
    total = 0.0
    count = 0
    for i in range(0, len(base) - n_renorm, n_renorm):
        s = base[i]
        ds = delta.copy()
        for _ in range(n_renorm):
            k1  = _lorenz_rhs(s, sigma, rho, beta)
            k1d = _lorenz_jac_vec(s, sigma, rho, beta, ds)
            s  = s  + dt * k1
            ds = ds + dt * k1d
        d_norm = float(np.linalg.norm(ds))
        if d_norm > 0:
            total += np.log(d_norm / 1e-7)
            count += 1
            delta = ds / d_norm * 1e-7
    return float(total / (count * n_renorm * dt)) if count else float("nan")


def _lorenz_rhs(s, sigma, rho, beta):
    x, y, z = s
    return np.array([sigma * (y - x), x * (rho - z) - y, x * y - beta * z])


def _lorenz_jac_vec(s, sigma, rho, beta, v):
    x, y, z = s
    J = np.array([[-sigma,    sigma,  0],
                  [rho - z,  -1,     -x],
                  [y,         x,    -beta]])
    return J @ v


def _render_projection(traj: np.ndarray, axes: tuple[int, int],
                       title: str) -> bytes:
    i, j = axes
    labels = "xyz"
    fig, ax = plt.subplots(figsize=(2.6, 2.6), dpi=110)
    ax.plot(traj[:, i], traj[:, j], linewidth=0.4, color="#1a6e9c")
    ax.set_xlabel(labels[i]); ax.set_ylabel(labels[j])
    ax.set_title(title, fontsize=8)
    ax.tick_params(labelsize=7)
    fig.tight_layout()
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def populate(cat, *, quick: bool = True):
    from sutra import Observable

    cat.declare_observables([
        Observable("result.lyapunov",     dtype="scalar"),
        Observable("result.x_trace",      dtype="array_1d"),
        Observable("result.y_trace",      dtype="array_1d"),
        Observable("result.z_trace",      dtype="array_1d"),
        Observable("result.attractor_xy", dtype="image"),
        Observable("result.attractor_xz", dtype="image"),
    ])

    if quick:
        rhos    = [20.0, 28.0, 35.0]
        betas   = [8.0 / 3.0]
        x0s     = [1.0]
        n_steps = 4000
    else:
        rhos    = list(np.round(np.linspace(15, 40, 10), 3))
        betas   = [2.5, 8.0 / 3.0, 3.0]
        x0s     = [0.1, 1.0]
        n_steps = 8000

    sweep = cat.create_sweep(
        name="lorenz_bifurcation",
        description="Lorenz '63 system at σ=10. Sweep over ρ (the canonical "
                    "bifurcation parameter), β, and initial x0. Largest "
                    "Lyapunov exponent estimated from the late trajectory. "
                    "Designed as a dense sweep — good for stressing UI "
                    "filtering + plotting.",
        parameters={
            "sigma": [10.0],
            "rho":   rhos,
            "beta":  betas,
            "x0":    x0s,
        },
        observables=[
            "result.lyapunov", "result.x_trace", "result.y_trace",
            "result.z_trace", "result.attractor_xy", "result.attractor_xz",
        ],
    )

    dt = 0.01
    for rho in rhos:
        for beta in betas:
            for x0 in x0s:
                _run_one(sweep, sigma=10.0, rho=rho, beta=beta,
                         x0=x0, dt=dt, n_steps=n_steps)

    return sweep,


def _run_one(sweep, *, sigma: float, rho: float, beta: float,
             x0: float, dt: float, n_steps: int) -> None:
    with sweep.run(sigma=sigma, rho=rho, beta=beta, x0=x0) as run:
        traj = integrate(sigma=sigma, rho=rho, beta=beta,
                         x0=x0, dt=dt, n_steps=n_steps)
        lyap = largest_lyapunov(traj, sigma, rho, beta, dt)

        h5_path = Path(tempfile.mkstemp(suffix=".h5", prefix="lorenz_")[1])
        with h5py.File(h5_path, "w") as f:
            f.create_dataset("trajectory", data=traj, compression="gzip")
            f.attrs.update({"sigma": sigma, "rho": rho, "beta": beta,
                            "x0": x0, "dt": dt, "n_steps": n_steps,
                            "lyapunov": lyap})
        run.attach_resource("trajectory.h5", h5_path,
                            resource_type="trajectory",
                            mime_type="application/x-hdf5")
        h5_path.unlink()

        # Decimate per-axis traces — full sequences are in the HDF5; the
        # observable values just need enough points to plot.
        stride = max(1, n_steps // 1500)
        run.record("result.lyapunov", lyap)
        run.record("result.x_trace",  traj[::stride, 0])
        run.record("result.y_trace",  traj[::stride, 1])
        run.record("result.z_trace",  traj[::stride, 2])
        run.record("result.attractor_xy", _render_projection(
            traj, (0, 1), f"ρ={rho:.2f}  β={beta:.3f}  λ≈{lyap:+.3f}"))
        run.record("result.attractor_xz", _render_projection(
            traj, (0, 2), f"ρ={rho:.2f}  β={beta:.3f}"))


def demo() -> None:
    traj = integrate(sigma=10.0, rho=28.0, beta=8 / 3,
                     x0=1.0, dt=0.01, n_steps=2000)
    lyap = largest_lyapunov(traj, 10.0, 28.0, 8 / 3, 0.01)
    assert traj.shape == (2000, 3)
    assert lyap > 0     # chaos at ρ=28
    print(f"ok: lyapunov≈{lyap:+.3f}  attractor range=({traj.min():.1f}, "
          f"{traj.max():.1f})")


if __name__ == "__main__":
    demo()
