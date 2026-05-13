"""
Quickstart — minimal sutra example.

Open a catalogue, declare a sweep, execute one run, read the result back.

    uv run python examples/01_quickstart.py
"""

from pathlib import Path
import numpy as np
from sutra import Catalogue, Observable

cat = Catalogue.open(Path("./quickstart_cat"), name="Quickstart")

sweep = cat.create_sweep(
    name="hello_sweep",
    description="One run to verify the setup works.",
    parameters={"x": [1.0, 2.0, 4.0]},
    observables=[
        Observable("result.y",       dtype="scalar",   unit="-"),
        Observable("result.history", dtype="array_1d", unit="-"),
    ],
)

with sweep.run(x=2.0) as run:
    run.record("result.y",       run.parameters["x"] ** 2)
    run.record("result.history", np.geomspace(1.0, 1e-4, 40))

# Read back
rows = cat._store.list_scalar_values_for_sweep(sweep.id)
print(f"Recorded {len(rows)} run(s).  result.y = {rows[0]['result.y']}")
print(f"Catalogue stored at {cat.root_path}")
