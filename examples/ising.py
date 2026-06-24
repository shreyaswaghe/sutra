"""2-D Ising model — demonstrates image_set + finite-size scaling study.

Sutra surface this example highlights:
  - image_set observable: a T-ordered filmstrip of spin configurations
  - cross-sweep study: T-scan + L-scan share `result.magnetization` etc, so
    the study's aggregate_stats() rolls them together
  - per-run `capture_output=True`: equilibration progress lives in run.stdout
  - in-process recording (no subprocess) — the no-CLI counterpart to heat.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import h5py
import numpy as np

import io as _io
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


T_CRIT = 2.0 / np.log(1.0 + np.sqrt(2.0))   # ≈ 2.269 (Onsager)


def metropolis_sweep(spins: np.ndarray, beta: float, rng: np.random.Generator) -> None:
    """One Monte Carlo sweep (L*L single-spin flip attempts) using checkerboard
    decomposition for numpy vectorisation. Mutates `spins` in place."""
    L = spins.shape[0]
    for parity in (0, 1):
        # neighbours via roll — periodic boundaries
        nb_sum = (
            np.roll(spins,  1, axis=0) + np.roll(spins, -1, axis=0)
            + np.roll(spins,  1, axis=1) + np.roll(spins, -1, axis=1)
        )
        dE = 2.0 * spins * nb_sum
        mask = (np.indices(spins.shape).sum(axis=0) % 2) == parity
        accept = (dE < 0) | (rng.random(spins.shape) < np.exp(-beta * dE.clip(min=0)))
        spins[mask & accept] *= -1


def simulate(L: int, T: float, seed: int, n_equil: int, n_measure: int):
    rng    = np.random.default_rng(seed)
    spins  = rng.choice([-1, 1], size=(L, L)).astype(np.int8)
    beta   = 1.0 / T
    M_trace, E_trace = [], []

    for sweep in range(n_equil):
        metropolis_sweep(spins, beta, rng)
        if sweep % 50 == 0:
            print(f"  equil sweep {sweep}/{n_equil}  M={spins.mean():+.3f}", flush=True)

    snapshots = [spins.copy()]
    for sweep in range(n_measure):
        metropolis_sweep(spins, beta, rng)
        M_trace.append(float(np.abs(spins.mean())))
        E_trace.append(float(_energy(spins) / spins.size))
        if (sweep + 1) % max(1, n_measure // 4) == 0:
            snapshots.append(spins.copy())

    M = float(np.mean(M_trace))
    chi = float(L * L * (np.mean(np.array(M_trace) ** 2) - M ** 2) / T)
    U   = float(np.mean(E_trace))
    return {
        "M": M, "chi": chi, "U": U,
        "M_trace": np.array(M_trace, dtype=np.float32),
        "E_trace": np.array(E_trace, dtype=np.float32),
        "snapshots": np.stack(snapshots).astype(np.int8),
        "final": spins.copy(),
    }


def _energy(spins: np.ndarray) -> float:
    return -float((spins * (np.roll(spins, 1, axis=0) + np.roll(spins, 1, axis=1))).sum())


def _render_spins(spins: np.ndarray, title: str) -> bytes:
    fig, ax = plt.subplots(figsize=(2.4, 2.4), dpi=110)
    ax.imshow(spins, cmap="RdBu", vmin=-1, vmax=1, interpolation="nearest")
    ax.set_title(title, fontsize=9)
    ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def populate(cat, *, quick: bool = True):
    from sutra import Observable

    cat.declare_observables([
        Observable("result.magnetization", dtype="scalar",   unit="-"),
        Observable("result.susceptibility", dtype="scalar",  unit="-"),
        Observable("result.energy_per_spin", dtype="scalar", unit="-"),
        Observable("result.M_trace", dtype="array_1d"),
        Observable("result.E_trace", dtype="array_1d"),
        Observable("result.final_config", dtype="image"),
        Observable("result.T_filmstrip", dtype="image_set"),
    ])

    if quick:
        T_scan_temps = [1.8, 2.0, T_CRIT, 2.5, 3.0]
        T_scan_L     = 24
        L_scan_Ls    = [16, 32]
        L_scan_T     = T_CRIT
        n_equil, n_measure = 300, 600
    else:
        T_scan_temps = np.round(np.linspace(1.5, 3.5, 9), 4).tolist()
        T_scan_L     = 32
        L_scan_Ls    = [16, 24, 32, 48]
        L_scan_T     = T_CRIT
        n_equil, n_measure = 800, 1600

    # ── Sweep A: temperature scan at fixed L ──────────────────────────────────
    sweep_T = cat.create_sweep(
        name="ising_T_scan",
        description=f"2D Ising temperature scan at L={T_scan_L}. The T-ordered "
                    "filmstrip is visible per-run as an image_set, and M(T)/χ(T) "
                    "live as scalars across runs.",
        parameters={"T": T_scan_temps, "L": [T_scan_L], "seed": [1, 2, 3] if not quick else [1]},
        observables=[
            "result.magnetization", "result.susceptibility", "result.energy_per_spin",
            "result.M_trace", "result.E_trace", "result.final_config",
            "result.T_filmstrip",
        ],
    )
    for T in T_scan_temps:
        for seed in ([1, 2, 3] if not quick else [1]):
            _run_one(sweep_T, T=T, L=T_scan_L, seed=seed,
                     n_equil=n_equil, n_measure=n_measure, filmstrip=True)

    # ── Sweep B: finite-size scan at T_c ──────────────────────────────────────
    sweep_L = cat.create_sweep(
        name="ising_finite_size_at_Tc",
        description=f"Ising at T_c (≈{T_CRIT:.4f}) across multiple system sizes. "
                    "Pair with the T-scan via the 'Ising critical scaling' study.",
        parameters={"T": [L_scan_T], "L": L_scan_Ls,
                    "seed": [1, 2, 3] if not quick else [1]},
        observables=[
            "result.magnetization", "result.susceptibility", "result.energy_per_spin",
            "result.M_trace", "result.E_trace", "result.final_config",
        ],
    )
    for L in L_scan_Ls:
        for seed in ([1, 2, 3] if not quick else [1]):
            _run_one(sweep_L, T=L_scan_T, L=L, seed=seed,
                     n_equil=n_equil, n_measure=n_measure, filmstrip=False)

    study = cat.create_study(
        name="Ising critical scaling",
        description="Onsager's 2D Ising: T-scan reveals the order-parameter cusp; "
                    "finite-size scan at T_c lets χ_max ~ L^(γ/ν) checks happen.",
    )
    study.add_sweep(sweep_T); study.add_sweep(sweep_L)
    return sweep_T, sweep_L, study


def _run_one(sweep, *, T: float, L: int, seed: int,
             n_equil: int, n_measure: int, filmstrip: bool) -> None:
    import tempfile
    with sweep.run(capture_output=True, T=T, L=L, seed=seed) as run:
        print(f"ising L={L} T={T} seed={seed}")
        out = simulate(L=L, T=T, seed=seed, n_equil=n_equil, n_measure=n_measure)
        print(f"  M={out['M']:+.4f}  χ={out['chi']:.3f}  U={out['U']:+.4f}")

        # HDF5 trajectory dump (key snapshots + traces). Attached as a resource;
        # power users can pull it and analyze offline without going through the API.
        h5_path = Path(tempfile.mkstemp(suffix=".h5", prefix="ising_")[1])
        with h5py.File(h5_path, "w") as f:
            f.create_dataset("snapshots", data=out["snapshots"], compression="gzip")
            f.create_dataset("M_trace",   data=out["M_trace"])
            f.create_dataset("E_trace",   data=out["E_trace"])
            f.create_dataset("final",     data=out["final"])
            f.attrs.update({"T": T, "L": L, "seed": seed,
                            "n_equil": n_equil, "n_measure": n_measure})
        run.attach_resource("trajectory", h5_path,
                            resource_type="trajectory",
                            mime_type="application/x-hdf5")
        h5_path.unlink()

        run.record("result.magnetization",    out["M"])
        run.record("result.susceptibility",   out["chi"])
        run.record("result.energy_per_spin",  out["U"])
        run.record("result.M_trace",          out["M_trace"])
        run.record("result.E_trace",          out["E_trace"])
        run.record("result.final_config",     _render_spins(out["final"],
                                                            f"T={T}  L={L}"))

        if filmstrip:
            # T-sweep snapshots: take *this* run's snapshots and label by sweep idx.
            frames = [
                (_render_spins(s, f"sweep {i} of {len(out['snapshots'])-1}"),
                 f"snap {i}")
                for i, s in enumerate(out["snapshots"])
            ]
            run.record("result.T_filmstrip", frames)


def demo() -> None:
    out = simulate(L=12, T=2.27, seed=1, n_equil=50, n_measure=100)
    assert -1 <= out["M"] <= 1 and out["chi"] >= 0
    print(f"ok: M={out['M']:+.4f}  chi={out['chi']:.3f}  U={out['U']:+.4f}")


if __name__ == "__main__":
    demo()
