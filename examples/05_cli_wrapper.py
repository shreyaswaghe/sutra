"""
CLI wrapper — record runs from any external script without touching its source.

Demonstrates:
  - sutra run  : wrap solver.py, capture stdout/stderr, fingerprint input files
  - sutra rerun: replay a completed run, creating a new record from its provenance
  - Coverage tab: a 3×3 parameter grid gives a meaningful coverage heatmap
  - Bulk ops   : after running, select rows in the UI to delete / tag / re-mark

The solver (examples/solver.py) is a plain script that knows nothing about
Sutra.  All recording is done by the `sutra run` wrapper.

    uv run python examples/05_cli_wrapper.py [--serve] [--reset]

After the script finishes, open the UI, go to the sweep's Coverage tab,
choose "k" and "nx" as axes, and you will see the 3×3 completion heatmap.
Select several rows in the Runs tab to try out the bulk-action panel.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from sutra import Catalogue, Observable


# ── Sweep declaration (SDK) ───────────────────────────────────────────────────

def setup_catalogue(cat_path: Path) -> tuple:
    cat = Catalogue.open(cat_path, name="CLI wrapper demo")
    sweep = cat.create_sweep(
        name="heat_equation_cli",
        description="1-D heat equation solved by an external script tracked via sutra run.",
        parameters={
            "k":  [0.05, 0.1, 0.2],
            "nx": [60,   80,  120],
        },
        observables=[
            Observable("result.max_value",      dtype="scalar", unit="K"),
            Observable("result.final_residual", dtype="scalar", unit="-"),
        ],
    )
    return cat, sweep


# ── Parameter grid ────────────────────────────────────────────────────────────

CONFIGS = [
    {"k": k, "nx": nx, "dt": 0.0005, "n_steps": 300, "source": 1.0}
    for k in [0.05, 0.1, 0.2]
    for nx in [60, 80, 120]
]


# ── sutra run wrapper ─────────────────────────────────────────────────────────

def run_via_cli(cat_path: Path, sweep_id: int, params: dict, index: int) -> int:
    """Write a params JSON and invoke `sutra run -- python solver.py params.json`.

    stdout and stderr from solver.py are captured automatically and stored as
    resources on the run record.  The params file is fingerprinted and attached
    as a 'params' resource so it can be located on rerun.
    """
    params_file = cat_path / f"params_{index:02d}.json"
    params_file.write_text(json.dumps(params, indent=2))

    cmd = [
        sys.executable, "-m", "sutra", "run",
        str(cat_path),
        "--sweep",  str(sweep_id),
        "--params", str(params_file),
        "--reason", f"grid point {index}: k={params['k']} nx={params['nx']}",
        "--allow-dirty",
        "--",
        sys.executable, "examples/solver.py", str(params_file),
    ]
    result = subprocess.run(cmd)
    return result.returncode


# ── Post-run: harvest observables from the stored stats.json ─────────────────

def harvest_results(cat_path: Path, sweep_id: int) -> None:
    """Read back each run's stats.json output file and record the observables.

    In a real workflow you would use sweep.add_extractor() + sweep.harvest().
    Here we do it inline to keep the example self-contained.
    """
    import json as _json
    from sutra.sdk import Run

    cat = Catalogue.open(cat_path)
    store = cat._store

    for run_db in store.list_runs(sweep_id):
        if run_db.status.value not in ("completed", "harvested"):
            continue

        stats_path = Path("output") / "stats.json"
        if not stats_path.exists():
            continue

        stats = _json.loads(stats_path.read_text())
        obs_map = {o.name: o for o in store.list_observables(sweep_id)}

        for obs_name, key in [
            ("result.max_value",      "max_value"),
            ("result.final_residual", "final_residual"),
        ]:
            if obs_name in obs_map and key in stats:
                existing = store.list_values_for_run(run_db.id)
                already = any(v.observable_id == obs_map[obs_name].id for v in existing)
                if not already:
                    store.create_observable_value(
                        run_id=run_db.id,
                        observable_id=obs_map[obs_name].id,
                        scalar_value=float(stats[key]),
                    )


# ── Demonstrate rerun ─────────────────────────────────────────────────────────

def demo_rerun(cat_path: Path, run_id: int) -> None:
    """Re-execute run_id, creating a fresh run record from stored provenance."""
    print(f"\n── Rerunning run {run_id} via `sutra rerun` ──")
    cmd = [
        sys.executable, "-m", "sutra", "rerun",
        str(cat_path),
        str(run_id),
        "--allow-dirty",
    ]
    subprocess.run(cmd)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path",   default="./cli_wrap_cat")
    ap.add_argument("--reset",  action="store_true", help="Delete and recreate catalogue.")
    ap.add_argument("--serve",  action="store_true")
    ap.add_argument("--port",   type=int, default=8000)
    ap.add_argument("--rerun-first", action="store_true",
                    help="After the sweep, rerun the first completed run.")
    args = ap.parse_args()

    cat_path = Path(args.path)
    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)

    cat, sweep = setup_catalogue(cat_path)
    print(f"Catalogue : {cat_path}")
    print(f"Sweep     : [{sweep.id}]  {sweep.name}")
    print(f"Runs      : {len(CONFIGS)} configurations (3 k values × 3 nx values)\n")

    # ── Record each run via `sutra run` ──────────────────────────────────────
    first_run_id = None
    for i, params in enumerate(CONFIGS):
        print(f"[{i+1}/{len(CONFIGS)}]  k={params['k']}  nx={params['nx']}")
        returncode = run_via_cli(cat_path, sweep.id, params, i)
        if returncode == 0 and first_run_id is None:
            runs = cat._store.list_runs(sweep.id)
            first_run_id = runs[0].id if runs else None
        print()

    # ── Show run summary ─────────────────────────────────────────────────────
    runs = cat._store.list_runs(sweep.id)
    from collections import Counter
    counts = Counter(r.status.value for r in runs)
    print(f"\nSweep complete: {dict(counts)}")

    # ── Verify captured stdout is stored ─────────────────────────────────────
    if runs:
        sample_run = runs[0]
        resources = cat._store.list_resources_for_run(sample_run.id)
        rtypes = [r.resource_type for r in resources]
        print(f"\nRun {sample_run.id} resources: {rtypes}")
        stdout_res = next((r for r in resources if r.resource_type == "stdout"), None)
        if stdout_res:
            rs_root = cat_path / ".sutra" / "resources"
            content = (rs_root / stdout_res.rel_path).read_bytes().decode(errors="replace")
            print(f"  Captured stdout ({len(content)} chars):")
            for line in content.splitlines()[:4]:
                print(f"    {line}")
            if content.count("\n") > 4:
                print(f"    … ({content.count(chr(10))} lines total)")

    # ── Rerun demo ───────────────────────────────────────────────────────────
    if args.rerun_first and first_run_id is not None:
        demo_rerun(cat_path, first_run_id)

    # ── UI hints ─────────────────────────────────────────────────────────────
    print("\n── What to explore in the UI ──")
    print(f"  Coverage tab  →  select 'k' (X) and 'nx' (Y) to see the 3×3 heatmap")
    print(f"  Runs tab      →  select multiple rows, use the bulk-action bar to")
    print(f"                   delete, tag, or re-mark status")
    print(f"  Run detail    →  open any run; click 'stdout' or 'stderr' resource")
    print(f"                   to see the captured solver output")

    if args.serve:
        import uvicorn
        from sutra.api.app import create_app
        print(f"\nOpen http://localhost:{args.port}\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
