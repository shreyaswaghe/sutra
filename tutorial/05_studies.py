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
import shutil

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/05_studies")


def main() -> None:
    if CAT_PATH.exists():
        shutil.rmtree(CAT_PATH)

    cat = Catalogue.open(CAT_PATH, name="Tutorial 05")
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

    # Group both into one study.
    study = cat.create_study(
        name="score_calibration",
        description="alpha-scan and beta-scan together; aggregate across both.",
    )
    study.add_sweep(sw_a)
    study.add_sweep(sw_b)

    # Aggregate: one entry per shared observable, rolled across both sweeps.
    stats = study.aggregate_stats()
    print(f"Study '{study.name}' aggregate across {len([0.1,0.5,1.0]) + 3} runs:")
    for obs_name, s in stats.items():
        print(f"  {obs_name}: n={s['n']}  mean={s['mean']:.3f}  "
              f"min={s['min']:.3f}  max={s['max']:.3f}")


if __name__ == "__main__":
    main()
