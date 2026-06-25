"""Tutorial 08 — registering plots from the launch script.

Three shapes, lazy → expressive:

  1. sweep.add_plot(name=..., source="...")     — imperative, source as string
  2. @sweep.plot(name="...")                    — decorator, body = source
  3. @study.plot / @cat.plot                    — same, scoped to a study or
                                                  the whole catalogue

All three round-trip into the same `code_plot` schema the UI editor produces,
so you can register from Python and then tweak in the browser (the next
launch-script run will overwrite, since upsert is keyed by name).

Run:  python tutorial/08_sdk_plots.py
"""
from pathlib import Path

import numpy as np

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/08_sdk_plots")


def main():
    cat = Catalogue.open(CAT_PATH, reset=True)
    cat.declare_observables([
        Observable("result.energy",  dtype="scalar"),
        Observable("result.entropy", dtype="scalar"),
        Observable("result.trace",   dtype="array_1d"),
    ])

    sweep_A = cat.create_sweep(
        name="alpha_scan",
        parameters={"alpha": [0.1, 0.5, 1.0, 2.0], "seed": [1, 2]},
        observables=["result.energy", "result.entropy", "result.trace"],
    )
    for alpha in (0.1, 0.5, 1.0, 2.0):
        for seed in (1, 2):
            with sweep_A.run(allow_dirty=True, alpha=alpha, seed=seed) as run:
                rng = np.random.default_rng(seed * 100 + int(alpha * 10))
                trace = np.cumsum(rng.normal(0, alpha, size=200))
                run.record("result.energy",  float(trace[-1]))
                run.record("result.entropy", float(-alpha * np.log(alpha + 1e-9)))
                run.record("result.trace",   trace)

    sweep_B = cat.create_sweep(
        name="beta_scan",
        parameters={"beta": [0.2, 0.6, 1.4], "seed": [1]},
        observables=["result.energy", "result.entropy"],
    )
    for beta in (0.2, 0.6, 1.4):
        with sweep_B.run(allow_dirty=True, beta=beta, seed=1) as run:
            run.record("result.energy",  float(-beta**2))
            run.record("result.entropy", float(np.log1p(beta)))

    # ── (1) Imperative: source as a string ────────────────────────────────
    sweep_A.add_plot(
        name="energy vs alpha",
        source="""
            sub = df.dropna(subset=["alpha", "result.energy"])
            ax.scatter(sub["alpha"], sub["result.energy"], s=24)
            ax.set_xlabel("α"); ax.set_ylabel("energy")
            ax.set_title(f"n={len(sub)} runs")
        """,
    )

    # ── (2) Decorator: body becomes the plot source ───────────────────────
    @sweep_A.plot(name="entropy vs alpha", figsize=(6.0, 3.5))
    def _(df, ax):
        sub = df.dropna(subset=["alpha", "result.entropy"])
        ax.plot(sub["alpha"], sub["result.entropy"], "o-")
        ax.set_xlabel("α"); ax.set_ylabel("entropy")
        ax.set_yscale("symlog")

    # Per-run scope: render ONE figure per run. Promote in the UI to attach
    # the per-run figure as an image observable.
    @sweep_A.plot(name="per-run trace", scope="per_run")
    def _(df, ax, load_array, row):
        xs = load_array("result.trace")[0]
        ax.plot(xs, lw=0.6)
        ax.set_title(f"α={row.alpha} seed={int(row.seed)}")

    # ── (3) Study-scoped plot: cross-sweep dashboard ──────────────────────
    study = cat.create_study(
        name="alpha-beta comparison",
        description="Energy across the two scans, on the same axes.",
        sweeps=[sweep_A, sweep_B],
    )

    @study.plot(name="energy by sweep")
    def _(df, ax):
        for name, group in df.groupby("sweep_name"):
            ax.scatter(
                group.get("alpha", group.get("beta")),
                group["result.energy"],
                label=name, s=24, alpha=0.8,
            )
        ax.set_xlabel("control parameter"); ax.set_ylabel("energy")
        ax.legend()

    # ── (4) Catalogue-wide: auto-includes every sweep, even ones added later ──
    @cat.plot(name="run count per sweep")
    def _(df, ax):
        counts = df["sweep_name"].value_counts()
        ax.barh(counts.index, counts.values)
        ax.set_xlabel("# runs")

    print(f"\nCatalogue ready at {CAT_PATH.resolve()}")
    print("Open with:  sutra serve", CAT_PATH)


if __name__ == "__main__":
    main()
