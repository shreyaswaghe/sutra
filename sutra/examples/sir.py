"""SIR epidemic on a Watts-Strogatz small-world network.

Each node is in state S (0), I (1), or R (2). At each step every infected
node infects each susceptible neighbour with probability p_inf, then recovers
with probability p_rec. The basic reproduction number is R0 ≈ k * p_inf / p_rec
where k is the mean degree.

Sutra surface this example highlights:
  - graphml resource attached to each run — the network the epidemic ran on.
    Different runs with the same (N, k, rewire_p, seed) share a hash, so the
    content-addressed resource store collapses them automatically.
  - multi-curve array_1d (S/I/R traces) — three different observables of the
    same length so they plot together cleanly
  - sweep_uuids field set up by Sutra so a single 'epidemic' plot can compare
    across rewire probabilities without explicit cross-sweep wiring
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


# ── Watts-Strogatz network (hand-rolled — avoid networkx dep) ──────────────────

def watts_strogatz(n: int, k: int, p: float, rng: np.random.Generator):
    """Returns (edges as a (n, max_degree) int32 array padded with -1, degree array).
    `k` must be even — each node starts wired to its k/2 nearest neighbours per side."""
    assert k % 2 == 0
    adj = [set() for _ in range(n)]
    for i in range(n):
        for j in range(1, k // 2 + 1):
            adj[i].add((i + j) % n)
            adj[(i + j) % n].add(i)
    # rewire
    for i in range(n):
        for j in list(adj[i]):
            if j > i and rng.random() < p:
                new_j = int(rng.integers(0, n))
                while new_j == i or new_j in adj[i]:
                    new_j = int(rng.integers(0, n))
                adj[i].discard(j); adj[j].discard(i)
                adj[i].add(new_j); adj[new_j].add(i)
    deg = np.array([len(s) for s in adj], dtype=np.int32)
    max_d = int(deg.max())
    edges = np.full((n, max_d), -1, dtype=np.int32)
    for i, s in enumerate(adj):
        edges[i, :len(s)] = sorted(s)
    return edges, deg


def write_graphml(edges: np.ndarray, deg: np.ndarray, path: Path) -> None:
    """Tiny GraphML emitter — no networkx needed."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
             '  <graph id="ws" edgedefault="undirected">']
    n = len(deg)
    for i in range(n):
        lines.append(f'    <node id="n{i}"/>')
    seen = set()
    for i in range(n):
        for j in edges[i]:
            if j < 0:
                break
            key = (i, int(j)) if i < int(j) else (int(j), i)
            if key in seen:
                continue
            seen.add(key)
            lines.append(f'    <edge source="n{key[0]}" target="n{key[1]}"/>')
    lines += ['  </graph>', '</graphml>']
    path.write_text("\n".join(lines))


# ── Simulation ────────────────────────────────────────────────────────────────

def simulate(N: int, R0: float, rewire_p: float, k: int,
             seed: int, n_steps: int = 200, p_rec: float = 0.05):
    """Discrete-time SIR. p_inf is set so that R0 ≈ k * p_inf / p_rec."""
    rng = np.random.default_rng(seed)
    edges, deg = watts_strogatz(N, k, rewire_p, rng)
    p_inf = float(R0 * p_rec / k)

    state    = np.zeros(N, dtype=np.int8)         # 0 S, 1 I, 2 R
    t_infect = np.full(N, -1, dtype=np.int32)
    # seed: 3 infected at well-spaced indices
    for s in (0, N // 3, 2 * N // 3):
        state[s] = 1; t_infect[s] = 0

    S, I, R = [], [], []
    for t in range(n_steps):
        infected = np.where(state == 1)[0]
        if len(infected) == 0:
            S += [int((state == 0).sum())] * (n_steps - t)
            I += [0] * (n_steps - t)
            R += [int((state == 2).sum())] * (n_steps - t)
            break
        # infections
        for i in infected:
            for j in edges[i]:
                if j < 0:
                    break
                if state[j] == 0 and rng.random() < p_inf:
                    state[j] = 1
                    t_infect[j] = t + 1
        # recoveries
        recovers = (rng.random(len(infected)) < p_rec)
        state[infected[recovers]] = 2
        S.append(int((state == 0).sum()))
        I.append(int((state == 1).sum()))
        R.append(int((state == 2).sum()))

    return {
        "S": np.array(S, dtype=np.float32),
        "I": np.array(I, dtype=np.float32),
        "R": np.array(R, dtype=np.float32),
        "t_infect": t_infect,
        "edges": edges, "deg": deg, "p_inf": p_inf,
    }


def _render_network(edges: np.ndarray, t_infect: np.ndarray, title: str) -> bytes:
    """Spring-ish layout (deterministic from sorted indices, fast)."""
    N = len(t_infect)
    theta = 2 * np.pi * np.arange(N) / N
    r = 0.9 + 0.1 * np.sin(5 * theta + 0.7 * np.cos(3 * theta))
    pos = np.stack([r * np.cos(theta), r * np.sin(theta)], axis=1)

    fig, ax = plt.subplots(figsize=(3.0, 3.0), dpi=110)
    # edges (translucent)
    for i in range(N):
        for j in edges[i]:
            if j < 0 or j < i:
                break
            ax.plot([pos[i, 0], pos[j, 0]], [pos[i, 1], pos[j, 1]],
                    color="0.85", linewidth=0.4, zorder=1)
    # nodes coloured by infection time (-1 = never)
    t_max = max(int(t_infect.max()), 1)
    norm = np.clip(t_infect / t_max, 0, 1)
    colors = plt.cm.plasma(norm)
    colors[t_infect < 0] = [0.55, 0.55, 0.55, 1.0]
    ax.scatter(pos[:, 0], pos[:, 1], c=colors, s=10, zorder=2)
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(title, fontsize=8)
    ax.set_aspect("equal"); ax.axis("off")
    fig.tight_layout()
    buf = _io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# ── Sutra integration ─────────────────────────────────────────────────────────

def populate(cat, *, quick: bool = True):
    from sutra import Observable

    cat.declare_observables([
        Observable("result.peak_I",      dtype="scalar", unit="people"),
        Observable("result.attack_rate", dtype="scalar", unit="-"),
        Observable("result.t_peak",      dtype="scalar", unit="steps"),
        Observable("result.S_trace",     dtype="array_1d"),
        Observable("result.I_trace",     dtype="array_1d"),
        Observable("result.R_trace",     dtype="array_1d"),
        Observable("result.network_final", dtype="image"),
    ])

    if quick:
        configs = [(R0, 500, 0.1, 1) for R0 in [1.5, 2.5, 4.0]]
        n_steps = 150
    else:
        configs = [
            (R0, N, rewire, seed)
            for R0 in [1.0, 1.5, 2.0, 2.5, 3.0, 4.0]
            for N in [500, 1000]
            for rewire in [0.05, 0.3]
            for seed in [1, 2]
        ]
        n_steps = 300

    sweep = cat.create_sweep(
        name="sir_smallworld",
        description="SIR epidemic on a Watts-Strogatz small-world network. Each "
                    "run attaches its underlying network as a graphml resource — "
                    "shared topology hashes collapse via the content-addressed "
                    "resource store. S/I/R curves plot together.",
        parameters={
            "R0":     sorted({c[0] for c in configs}),
            "N":      sorted({c[1] for c in configs}),
            "rewire": sorted({c[2] for c in configs}),
            "seed":   sorted({c[3] for c in configs}),
        },
        observables=[
            "result.peak_I", "result.attack_rate", "result.t_peak",
            "result.S_trace", "result.I_trace", "result.R_trace",
            "result.network_final",
        ],
    )

    for R0, N, rewire, seed in configs:
        _run_one(sweep, R0=R0, N=N, rewire=rewire, seed=seed, n_steps=n_steps)

    return sweep,


def _run_one(sweep, *, R0: float, N: int, rewire: float, seed: int, n_steps: int) -> None:
    with sweep.run(capture_output=True, R0=R0, N=N, rewire=rewire, seed=seed) as run:
        print(f"sir N={N} R0={R0} rewire={rewire} seed={seed}")
        out = simulate(N=N, R0=R0, rewire_p=rewire, k=6,
                       seed=seed, n_steps=n_steps)

        # network resource
        graphml_path = Path(tempfile.mkstemp(suffix=".graphml", prefix="ws_")[1])
        write_graphml(out["edges"], out["deg"], graphml_path)
        run.attach_resource("network.graphml", graphml_path,
                            resource_type="graph", mime_type="application/xml")
        graphml_path.unlink()

        # HDF5: trajectory + per-node infection times (lineage-worthy raw data)
        h5_path = Path(tempfile.mkstemp(suffix=".h5", prefix="sir_")[1])
        with h5py.File(h5_path, "w") as f:
            f.create_dataset("S", data=out["S"])
            f.create_dataset("I", data=out["I"])
            f.create_dataset("R", data=out["R"])
            f.create_dataset("t_infect", data=out["t_infect"])
            f.create_dataset("deg", data=out["deg"])
            f.attrs.update({"N": N, "R0": R0, "rewire": rewire,
                            "seed": seed, "p_inf": out["p_inf"]})
        run.attach_resource("trajectory.h5", h5_path,
                            resource_type="trajectory",
                            mime_type="application/x-hdf5")
        h5_path.unlink()

        peak_i = float(out["I"].max())
        t_peak = float(np.argmax(out["I"]))
        attack_rate = float(out["R"][-1] / N)
        print(f"  peak_I={peak_i:.0f}  t_peak={t_peak:.0f}  attack_rate={attack_rate:.3f}")

        run.record("result.peak_I",      peak_i)
        run.record("result.t_peak",      t_peak)
        run.record("result.attack_rate", attack_rate)
        run.record("result.S_trace",     out["S"])
        run.record("result.I_trace",     out["I"])
        run.record("result.R_trace",     out["R"])
        run.record("result.network_final", _render_network(
            out["edges"], out["t_infect"],
            f"R0={R0} N={N} rewire={rewire} ar={attack_rate:.2f}"))


def demo() -> None:
    out = simulate(N=400, R0=4.0, rewire_p=0.2, k=6, seed=1, n_steps=200)
    assert out["I"].max() > 5      # epidemic should take off
    print(f"ok: peak_I={out['I'].max():.0f}  attack_rate="
          f"{out['R'][-1] / 400:.3f}")


if __name__ == "__main__":
    demo()
