"""Sutra demo — populates a catalogue with five physics/agent simulations.

Each simulation lives in its own file under examples/. demo.py is a thin
orchestrator: it opens the catalogue, calls each example's populate(), then
optionally starts the web UI.

The five sims:
  - heat.py     1-D heat equation (FTCS) + grid-convergence sub-sweep.
                The heat solver is shelled via `sutra run` so each invocation
                captures stdout + params-file fingerprint (rerunnable).
  - ising.py    2-D Ising model — temperature scan + finite-size scan at T_c
  - cpm.py      Cellular Potts Model — two-population cell sorting
  - sir.py      SIR epidemic on a Watts-Strogatz small-world network
  - lorenz.py   Lorenz '63 chaos scan

Each example demonstrates a different Sutra surface:
  - heat:    CLI-wrap via `sutra run`, stdout extractors, study (main + grid_conv)
  - ising:   image_set filmstrip, in-process recording, study (T-scan + L-scan)
  - cpm:     image_set time-lapse, initial-condition resource (lineage), capture_output
  - sir:     external graphml resource, multi-curve array_1d, HDF5 per-node data
  - lorenz:  dense sweep with many small runs; twin image observables

Usage:
    uv run python demo.py                  # quick mode (~30s), serve
    uv run python demo.py --full           # full mode (~10min), serve
    uv run python demo.py --no-serve       # populate only
    uv run python demo.py --only heat,sir  # run only specific sims
    uv run python demo.py --reset          # wipe catalogue first
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

SIM_NAMES = ["heat", "ising", "cpm", "sir", "lorenz"]


def populate(catalogue_path: Path, *, quick: bool, only: list[str]) -> None:
    from sutra import Catalogue
    import examples.heat   as heat
    import examples.ising  as ising
    import examples.cpm    as cpm
    import examples.sir    as sir
    import examples.lorenz as lorenz

    sims = {"heat": heat, "ising": ising, "cpm": cpm, "sir": sir, "lorenz": lorenz}
    selected = [s for s in SIM_NAMES if s in only]

    cat = Catalogue.open(catalogue_path, name="Sutra physics demo")
    mode = "quick" if quick else "full"
    print(f"Populating {catalogue_path} ({mode} mode, sims: {', '.join(selected)})")

    for name in selected:
        print(f"\n── {name} ──")
        sims[name].populate(cat, quick=quick)

    print("\nDone.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--path", default="./demo_catalogue",
                        help="Catalogue directory (created if absent)")
    parser.add_argument("--full", action="store_true",
                        help="Use full parameter grids (slow, ~minutes)")
    parser.add_argument("--no-serve", action="store_true",
                        help="Only populate; do not start the web server")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reset", action="store_true",
                        help="Delete existing catalogue before populating")
    parser.add_argument("--only", default=",".join(SIM_NAMES),
                        help=f"Comma-separated sim subset (default: all). Choices: {SIM_NAMES}")
    args = parser.parse_args()

    cat_path = Path(args.path)
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    unknown = set(only) - set(SIM_NAMES)
    if unknown:
        parser.error(f"unknown sim(s): {sorted(unknown)}; choose from {SIM_NAMES}")

    if args.reset and cat_path.exists():
        shutil.rmtree(cat_path)
        print(f"Removed {cat_path}")

    if not (cat_path / ".sutra" / "catalogue.db").exists():
        populate(cat_path, quick=not args.full, only=only)
    else:
        print(f"Catalogue already exists at {cat_path}  (use --reset to repopulate)")

    if not args.no_serve:
        import uvicorn
        from sutra.api.app import create_app
        app = create_app(cat_path)
        print(f"\nOpen http://localhost:{args.port} in your browser\n")
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
