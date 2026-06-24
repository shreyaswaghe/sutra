"""Tutorial 04 — plan / external solver / harvest.

The 'in-process' pattern (`with sweep.run(...)`) is great when your solver
is a Python function. But often the solver is a binary, a SLURM job, or
just lives in a separate process that knows nothing about Sutra.

The dispatch pattern:
  1. declare extractors at create_sweep time (one parser per output observable).
  2. `sweep.plan(configs)`  — pre-create Run rows in 'pending' status, without
                              executing anything.
  3. external solver runs   — outside Sutra. It writes output files; you
                              re-open the run via cat.resume_run() to attach
                              the output as a resource.
  4. `sweep.harvest()`      — Sutra runs each declared extractor against the
                              attached resources, records the extracted
                              values, and flips runs to 'harvested'.

Run:  python tutorial/04_plan_harvest.py
"""
from pathlib import Path
import shutil
import tempfile

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/04_plan_harvest")


def fake_external_solver(amplitude: float, n_steps: int, out_path: Path) -> None:
    """Stand-in for a real solver: writes a text file with one summary line."""
    final = amplitude * n_steps * 0.001
    out_path.write_text(
        f"# solver output\n"
        f"amplitude {amplitude}\n"
        f"n_steps   {n_steps}\n"
        f"final_value {final:.6f}\n"
    )


def parse_final_value(path: Path) -> float:
    for line in path.read_text().splitlines():
        if line.startswith("final_value"):
            return float(line.split()[1])
    raise ValueError(f"final_value not in {path}")


def main() -> None:
    cat = Catalogue.open(CAT_PATH, name="Tutorial 04", reset=True)
    cat.declare_observables([Observable("result.final_value", dtype="scalar")])

    # Declare extractors up-front via the create_sweep kwarg — one entry per
    # output observable: {obs_name: (resource_name_or_type, parser_fn)}.
    sw = cat.create_sweep(
        name="dispatch",
        parameters={"amplitude": [0.5, 1.0, 2.0], "n_steps": [100, 500]},
        observables=["result.final_value"],
        extractors={"result.final_value": ("solver_output", parse_final_value)},
    )

    # Plan: pre-create pending runs without executing them.
    configs = [{"amplitude": a, "n_steps": n}
               for a in [0.5, 1.0, 2.0] for n in [100, 500]]
    runs = sw.plan(configs, allow_dirty=True)
    print(f"Planned {len(runs)} pending runs.")

    # "External solver" — here, in-process for the demo. Each run is re-opened
    # via cat.resume_run() so we can attach the solver output as a resource.
    tmp = Path(tempfile.mkdtemp())
    for run_row, cfg in zip(runs, configs):
        out_file = tmp / f"out_{run_row.id}.txt"
        fake_external_solver(cfg["amplitude"], cfg["n_steps"], out_file)
        with cat.resume_run(run_row.id) as run:
            run.attach_resource("solver_output", out_file,
                                resource_type="solver_output")

    # Harvest — pull observables out of the resources.
    n = sw.harvest()
    print(f"Harvested {n} run(s); result.final_value is now recorded for each.")

    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
