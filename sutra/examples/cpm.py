"""Cellular Potts Model (CPM) — two-population cell sorting.

Multi-agent simulation: each lattice site belongs to one cell; the system
energy depends on (i) per-cell-type adhesion at interfaces and (ii) deviation
from each cell's target area. Metropolis dynamics on single-pixel proposals.

When the heterotypic adhesion energy J_het > J_hom, cells of the same type
prefer to touch each other — and you get demixing / sorting. This is one of
the canonical models for tissue self-organisation.

Sutra surface highlighted here:
  - image_set: a time-lapse showing the sorting process emerge
  - lineage edge via attach_resource: a 'seed_state' resource for each run
    (the initial configuration) — lets you trace results back to ICs
  - HDF5 with full lattice trajectory + per-cell trace
  - stdout capture: timestep printouts go into the run's stdout resource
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


# ── Simulation ────────────────────────────────────────────────────────────────

def init_lattice(L: int, n_cells: int, rng: np.random.Generator):
    """Plant `n_cells` square seeds on an L×L lattice; assign cell types 1/2."""
    lattice    = np.zeros((L, L), dtype=np.int32)   # 0 = medium, 1..n = cell id
    cell_type  = np.zeros(n_cells + 1, dtype=np.int32)   # 0 = medium
    side = max(2, int(np.sqrt(L * L * 0.4 / n_cells)))
    centres = rng.choice(L * L, size=n_cells, replace=False)
    for i, c in enumerate(centres, start=1):
        cy, cx = divmod(int(c), L)
        y0 = max(0, cy - side // 2); y1 = min(L, y0 + side)
        x0 = max(0, cx - side // 2); x1 = min(L, x0 + side)
        lattice[y0:y1, x0:x1] = i
        cell_type[i] = (i % 2) + 1            # alternate types: 1, 2, 1, 2, …
    return lattice, cell_type


def cell_areas(lattice: np.ndarray, n_cells: int) -> np.ndarray:
    a = np.bincount(lattice.ravel(), minlength=n_cells + 1)
    return a.astype(np.float32)


def hamiltonian_delta(lattice, cell_type, J, target_area, lam, y, x, new_id):
    """Energy change if site (y, x) flips to belong to cell `new_id`."""
    L = lattice.shape[0]
    old_id = lattice[y, x]
    if old_id == new_id:
        return 0.0
    neigh = [
        lattice[(y - 1) % L, x], lattice[(y + 1) % L, x],
        lattice[y, (x - 1) % L], lattice[y, (x + 1) % L],
    ]
    t_old, t_new = cell_type[old_id], cell_type[new_id]
    dH = 0.0
    for n_id in neigh:
        t_n = cell_type[n_id]
        old_contact = 0.0 if (n_id == old_id) else J[t_old, t_n]
        new_contact = 0.0 if (n_id == new_id) else J[t_new, t_n]
        dH += new_contact - old_contact
    # area constraint
    a = cell_areas(lattice, len(cell_type) - 1)
    for cid in (old_id, new_id):
        if cid == 0:
            continue
        a_old = a[cid]
        a_new = a_old + (1 if cid == new_id else -1)
        dH += lam * ((a_new - target_area) ** 2 - (a_old - target_area) ** 2)
    return float(dH)


def sorting_index(lattice: np.ndarray, cell_type: np.ndarray) -> float:
    """Fraction of cell-cell boundary edges where both sides have the same type
    (excluding medium). 0 = perfectly checkerboarded, 1 = fully sorted."""
    same = total = 0
    L = lattice.shape[0]
    for ax in (0, 1):
        a = lattice
        b = np.roll(lattice, 1, axis=ax)
        cell_cell = (a != 0) & (b != 0) & (a != b)
        if not cell_cell.any():
            continue
        ta = cell_type[a[cell_cell]]
        tb = cell_type[b[cell_cell]]
        same  += int((ta == tb).sum())
        total += int(cell_cell.sum())
    return float(same / total) if total else 0.0


def simulate(L: int, n_cells: int, T: float, J_het: float, J_hom: float,
             seed: int, mc_sweeps: int, n_snapshots: int = 8):
    rng = np.random.default_rng(seed)
    lattice, cell_type = init_lattice(L, n_cells, rng)
    target_area = float(L * L * 0.4 / n_cells)
    lam = 1.0
    J = np.array([
        [0.0,   2.0, 2.0],    # row 0 = medium
        [2.0,   J_hom, J_het],
        [2.0,   J_het, J_hom],
    ], dtype=np.float32)

    seed_lattice = lattice.copy()
    sorting_hist = []
    snap_every = max(1, mc_sweeps // n_snapshots)
    snapshots = [lattice.copy()]
    snap_times = [0]

    n_sites = L * L
    for sweep in range(mc_sweeps):
        for _ in range(n_sites):
            y, x = rng.integers(0, L, size=2)
            # propose taking the identity of a random neighbour
            dy, dx = rng.choice([(-1, 0), (1, 0), (0, -1), (0, 1)])
            new_id = lattice[(y + dy) % L, (x + dx) % L]
            if new_id == lattice[y, x]:
                continue
            dH = hamiltonian_delta(lattice, cell_type, J, target_area, lam,
                                   int(y), int(x), int(new_id))
            if dH <= 0 or rng.random() < np.exp(-dH / T):
                lattice[y, x] = new_id

        sorting_hist.append(sorting_index(lattice, cell_type))
        if (sweep + 1) % snap_every == 0:
            snapshots.append(lattice.copy())
            snap_times.append(sweep + 1)
            print(f"  mc_sweep {sweep+1}/{mc_sweeps}  sort_idx="
                  f"{sorting_hist[-1]:.3f}", flush=True)

    return {
        "seed_lattice": seed_lattice,
        "final_lattice": lattice,
        "cell_type": cell_type,
        "sorting_history": np.array(sorting_hist, dtype=np.float32),
        "snapshots": np.stack(snapshots),
        "snap_times": np.array(snap_times),
    }


def _render_lattice(lattice: np.ndarray, cell_type: np.ndarray, title: str) -> bytes:
    rgb = np.zeros(lattice.shape + (3,), dtype=np.float32)
    # colour by cell type (1 = warm, 2 = cool)
    t_lat = cell_type[lattice]
    rgb[t_lat == 1] = [0.92, 0.45, 0.25]
    rgb[t_lat == 2] = [0.25, 0.55, 0.92]
    # darken cell boundaries
    boundary = (lattice != np.roll(lattice, 1, axis=0)) | \
               (lattice != np.roll(lattice, 1, axis=1))
    rgb[boundary] *= 0.5

    fig, ax = plt.subplots(figsize=(2.6, 2.6), dpi=110)
    ax.imshow(rgb, interpolation="nearest")
    ax.set_title(title, fontsize=8); ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


# ── Sutra integration ─────────────────────────────────────────────────────────

def populate(cat, *, quick: bool = True):
    from sutra import Observable

    cat.declare_observables([
        Observable("result.final_sorting", dtype="scalar"),
        Observable("result.sorting_history", dtype="array_1d"),
        Observable("result.final_config", dtype="image"),
        Observable("result.timelapse",    dtype="image_set"),
    ])

    if quick:
        configs = [(8, 5, J_het, 1) for J_het in [4, 12, 20]]
        L, n_cells, mc_sweeps = 32, 12, 80
    else:
        configs = [
            (T, J_hom, J_het, seed)
            for T in [5, 10, 20]
            for J_hom in [1, 2]
            for J_het in [4, 8, 12, 16, 20]
            for seed in [1, 2]
        ]
        L, n_cells, mc_sweeps = 48, 20, 200

    sweep = cat.create_sweep(
        name="cpm_cell_sorting",
        description="Cellular Potts Model: two cell populations sort under "
                    "differential adhesion when J_heterotypic > J_homotypic. "
                    "Each run records the full lattice trajectory as an HDF5 "
                    "resource and a labelled time-lapse image_set.",
        parameters={
            "T":       sorted({c[0] for c in configs}),
            "J_hom":   sorted({c[1] for c in configs}),
            "J_het":   sorted({c[2] for c in configs}),
            "seed":    sorted({c[3] for c in configs}),
        },
        observables=[
            "result.final_sorting", "result.sorting_history",
            "result.final_config", "result.timelapse",
        ],
    )

    for T, J_hom, J_het, seed in configs:
        _run_one(sweep, L=L, n_cells=n_cells, T=T,
                 J_het=J_het, J_hom=J_hom, seed=seed, mc_sweeps=mc_sweeps)

    return sweep,    # tuple so demo.py can spread uniformly


def _run_one(sweep, *, L: int, n_cells: int, T: float,
             J_het: float, J_hom: float, seed: int, mc_sweeps: int) -> None:
    with sweep.run(capture_output=True, T=T, J_hom=J_hom, J_het=J_het, seed=seed) as run:
        print(f"cpm L={L} n_cells={n_cells} T={T} J_hom={J_hom} J_het={J_het} seed={seed}")
        out = simulate(L=L, n_cells=n_cells, T=T,
                       J_het=J_het, J_hom=J_hom, seed=seed, mc_sweeps=mc_sweeps)

        # Lineage: write the seed initial-condition lattice as a resource. The
        # 'derived_from'-like edge shows up in the run's lineage panel.
        with tempfile.NamedTemporaryFile(suffix=".npy", delete=False) as tf:
            np.save(tf, out["seed_lattice"])
            seed_path = Path(tf.name)
        run.attach_resource("seed_lattice.npy", seed_path,
                            resource_type="initial_condition",
                            mime_type="application/x-numpy")
        seed_path.unlink()

        # Full trajectory HDF5
        h5_path = Path(tempfile.mkstemp(suffix=".h5", prefix="cpm_")[1])
        with h5py.File(h5_path, "w") as f:
            f.create_dataset("snapshots", data=out["snapshots"], compression="gzip")
            f.create_dataset("snap_times", data=out["snap_times"])
            f.create_dataset("sorting_history", data=out["sorting_history"])
            f.create_dataset("cell_type", data=out["cell_type"])
            f.attrs.update({"L": L, "n_cells": n_cells, "T": T,
                            "J_hom": J_hom, "J_het": J_het, "seed": seed,
                            "mc_sweeps": mc_sweeps})
        run.attach_resource("trajectory.h5", h5_path,
                            resource_type="trajectory",
                            mime_type="application/x-hdf5")
        h5_path.unlink()

        final_idx = float(out["sorting_history"][-1])
        run.record("result.final_sorting",    final_idx)
        run.record("result.sorting_history",  out["sorting_history"])
        run.record("result.final_config", _render_lattice(
            out["final_lattice"], out["cell_type"],
            f"final · J_het={J_het} sort={final_idx:.2f}"))

        # Time-lapse: every snapshot as a labelled frame
        frames = [
            (_render_lattice(snap, out["cell_type"],
                             f"mc_sweep {t}  sort={sorting_index(snap, out['cell_type']):.2f}"),
             f"mc={int(t)}")
            for snap, t in zip(out["snapshots"], out["snap_times"])
        ]
        run.record("result.timelapse", frames)


def demo() -> None:
    out = simulate(L=24, n_cells=6, T=10, J_het=12, J_hom=2,
                   seed=1, mc_sweeps=20, n_snapshots=3)
    assert 0.0 <= out["sorting_history"][-1] <= 1.0
    print(f"ok: sort_idx_final={out['sorting_history'][-1]:.3f}")


if __name__ == "__main__":
    demo()
