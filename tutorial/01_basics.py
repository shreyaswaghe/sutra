"""Tutorial 01 — basics.

The smallest possible Sutra program:
  - open (or create) a catalogue
  - declare one observable
  - create a sweep over one parameter
  - run the sweep, recording one scalar per run

Run:  python tutorial/01_basics.py
"""
from pathlib import Path
import shutil

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/01_basics")


def main() -> None:
    if CAT_PATH.exists():
        shutil.rmtree(CAT_PATH)

    cat = Catalogue.open(CAT_PATH, name="Tutorial 01")

    # Observables live at *catalogue* scope. Declare once, reference by name
    # in every sweep that records them.
    cat.declare_observables([
        Observable("result.squared", dtype="scalar", unit="-"),
    ])

    sw = cat.create_sweep(
        name="squares",
        description="y = x² for x ∈ {1, 2, 3, 4, 5}",
        parameters={"x": [1, 2, 3, 4, 5]},
        observables=["result.squared"],
    )

    # `allow_dirty=True` skips the git-clean check — fine for tutorials. In
    # research code, leave it False so every run's commit is reproducible.
    for x in [1, 2, 3, 4, 5]:
        with sw.run(allow_dirty=True, x=x) as run:
            run.record("result.squared", x * x)

    print(f"Catalogue created at {CAT_PATH} with {len([1,2,3,4,5])} runs.")
    print("To explore:  uv run sutra serve", CAT_PATH)


if __name__ == "__main__":
    main()
