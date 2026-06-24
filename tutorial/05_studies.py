"""Tutorial 05 — studies (cross-sweep grouping).

A Study groups multiple sweeps that belong to one research campaign. The
sweeps share the same catalogue-scoped observable vocabulary, so the
study can aggregate across them.

This script creates two sweeps that each measure 'result.score' under
different parameters, then groups them into one study and prints the
roll-up.

Run:  python tutorial/05_studies.py
"""
from pathlib import Path

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/05_studies")


def main() -> None:
    cat = Catalogue.open(CAT_PATH, name="Tutorial 05", reset=True)
    # The shared vocabulary that lets the two sweeps roll up together.
    cat.declare_observables([Observable("result.score", dtype="scalar")])

    # Sweep A: vary `alpha` at fixed beta.
    sw_a = cat.create_sweep(
        name="alpha_scan",
        parameters={"alpha": [0.1, 0.5, 1.0], "beta": [1.0]},
        observables=["result.score"],
    )
    for alpha in [0.1, 0.5, 1.0]:
        with sw_a.run(allow_dirty=True, alpha=alpha, beta=1.0) as run:
            run.record("result.score", alpha * 10)

    # Sweep B: vary `beta` at fixed alpha.
    sw_b = cat.create_sweep(
        name="beta_scan",
        parameters={"alpha": [0.5], "beta": [0.5, 1.0, 2.0]},
        observables=["result.score"],
    )
    for beta in [0.5, 1.0, 2.0]:
        with sw_b.run(allow_dirty=True, alpha=0.5, beta=beta) as run:
            run.record("result.score", beta * 7)

    # Group both into one study. Two equivalent forms:
    #   cat.create_study(name=..., sweeps=[a, b])          # one call
    #   s = cat.create_study(name=...); s.add_sweep(a); s.add_sweep(b)
    # add_sweep also lets you grow a study over time (e.g. add a sweep that
    # didn't exist when the study was created).
    study = cat.create_study(
        name="score_calibration",
        description="alpha-scan and beta-scan together; aggregate across both.",
        sweeps=[sw_a, sw_b],
    )

    # Aggregate: one entry per shared observable, rolled across both sweeps.
    stats = study.aggregate_stats()
    print(f"Study '{study.name}' aggregate across {len([0.1,0.5,1.0]) + 3} runs:")
    for obs_name, s in stats.items():
        print(f"  {obs_name}: n={s['n']}  mean={s['mean']:.3f}  "
              f"min={s['min']:.3f}  max={s['max']:.3f}")


if __name__ == "__main__":
    main()
