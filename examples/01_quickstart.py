"""
Quickstart — minimal sutra example.

Open a catalogue, declare an observable vocabulary, run a single sweep,
record one result, and read it back.

    uv run python examples/01_quickstart.py
"""

from pathlib import Path
import numpy as np
from sutra import Catalogue, Observable

cat = Catalogue.open(Path("./quickstart_cat"), name="Quickstart")

# Declare observables at catalogue scope — shared across every sweep in this
# catalogue. (You can skip this step; create_sweep auto-promotes unknown names
# as scalars. Explicit declaration is preferred when you care about dtype/unit.)
cat.declare_observables([
    Observable("result.y",       dtype="scalar",   unit="-"),
    Observable("result.history", dtype="array_1d", unit="-"),
])

sweep = cat.create_sweep(
    name="hello_sweep",
    description="One run to verify the setup works.",
    parameters={"x": [1.0, 2.0, 4.0]},
    observables=["result.y", "result.history"],   # reference by name
)

with sweep.run(x=2.0) as run:
    run.record("result.y",       run.parameters["x"] ** 2)
    run.record("result.history", np.geomspace(1.0, 1e-4, 40))

# Read back
rows = cat._store.list_scalar_values_for_sweep(sweep.id)
print(f"Recorded {len(rows)} run(s).  result.y = {rows[0]['result.y']}")
print(f"Catalogue stored at {cat.root_path}")
