from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import click


@click.group()
def main() -> None:
    """Sutra – research catalogue CLI."""


# ── serve ──────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8000, show_default=True)
@click.option("--reload", is_flag=True, default=False, help="Auto-reload on code changes.")
def serve(path: str, host: str, port: int, reload: bool) -> None:
    """Start the Sutra API + web UI server.

    Auto-loads environment variables from `.env` files in (cwd, catalogue
    root, $HOME) so OpenAI / Anthropic / OpenRouter API keys can be set
    once and forgotten. Variables already in the environment win over
    `.env` values (standard precedence).
    """
    import uvicorn
    from .api.app import create_app

    # Walk up from the catalogue path and from cwd; first hit wins for any
    # given key (default `load_dotenv` semantics).
    try:
        from dotenv import load_dotenv
        for candidate in (
            Path(path) / ".env",
            Path(".env"),
            Path.home() / ".sutra" / ".env",
        ):
            if candidate.exists():
                load_dotenv(candidate, override=False)
    except ImportError:
        pass

    app = create_app(path)
    click.echo(f"Sutra running at http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, reload=reload)


# ── docs ───────────────────────────────────────────────────────────────────

@main.command("docs")
def docs_cmd() -> None:
    """(Re)generate the API reference docs under `docs/api/`.

    Runs `pdoc sutra sutra.sdk` and writes the HTML. The `serve` command
    auto-mounts the result at /docs/api when the directory exists.
    """
    import subprocess
    from pathlib import Path as _P

    repo_root = _P(__file__).resolve().parents[1]
    out_dir = repo_root / "docs" / "api"
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["pdoc", "sutra", "sutra.sdk", "--output-directory", str(out_dir)]
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        click.echo(
            "pdoc not found. Install the dev group:\n"
            "    uv sync --group dev",
            err=True,
        )
        sys.exit(1)
    click.echo(f"API docs written to {out_dir}/")
    click.echo("Browse at http://<sutra-server>/docs/api/ once `sutra serve` is running.")


# ── demo ───────────────────────────────────────────────────────────────────

_DEMO_SIMS = ["heat", "ising", "cpm", "sir", "lorenz"]


@main.command("demo")
@click.option("--path", default="./sutra_demo", show_default=True,
              help="Catalogue directory (created if absent).")
@click.option("--full", is_flag=True,
              help="Use full parameter grids (~10 min) instead of quick (~30 s).")
@click.option("--no-serve", is_flag=True,
              help="Only populate; don't start the web server.")
@click.option("--port", default=8000, show_default=True)
@click.option("--reset", is_flag=True,
              help="Delete existing catalogue before populating.")
@click.option("--only", default=",".join(_DEMO_SIMS), show_default=True,
              help=f"Comma-separated sim subset. Choices: {_DEMO_SIMS}")
def demo_cmd(path: str, full: bool, no_serve: bool, port: int,
             reset: bool, only: str) -> None:
    """Populate a demo catalogue with five physics sims and serve it.

    Bundled sims: heat, ising, cpm, sir, lorenz — each demonstrates a
    different Sutra surface (scalars, arrays, image_sets, resources,
    studies). Requires examples/ at the repo root, so this command
    works from a cloned + editable-installed checkout.
    """
    import shutil

    repo_root = Path(__file__).resolve().parents[1]
    examples_dir = repo_root / "examples"
    if not examples_dir.exists():
        click.echo(
            "Error: examples/ not found next to the sutra package. "
            "`sutra demo` only works from a cloned repo with an editable "
            "install (`uv sync` from the repo root). For a non-editable "
            "install, write your own launch script.",
            err=True,
        )
        sys.exit(1)
    # examples/ is at the repo root, not a package on sys.path by default.
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    # Lazy imports — examples pull in matplotlib / h5py / numpy which
    # we don't want loading for unrelated CLI commands.
    from sutra import Catalogue
    import examples.heat   as heat
    import examples.ising  as ising
    import examples.cpm    as cpm
    import examples.sir    as sir
    import examples.lorenz as lorenz
    sims = {"heat": heat, "ising": ising, "cpm": cpm, "sir": sir, "lorenz": lorenz}

    selected = [s.strip() for s in only.split(",") if s.strip()]
    unknown = set(selected) - set(_DEMO_SIMS)
    if unknown:
        click.echo(f"Error: unknown sim(s): {sorted(unknown)}; "
                   f"choose from {_DEMO_SIMS}", err=True)
        sys.exit(1)

    cat_path = Path(path)
    if reset and cat_path.exists():
        shutil.rmtree(cat_path)
        click.echo(f"Removed {cat_path}")

    if not (cat_path / ".sutra" / "catalogue.db").exists():
        cat = Catalogue.open(cat_path, name="Sutra physics demo")
        mode = "full" if full else "quick"
        click.echo(f"Populating {cat_path} ({mode} mode, sims: {', '.join(selected)})")
        for name in selected:
            click.echo(f"\n── {name} ──")
            sims[name].populate(cat, quick=not full)
        click.echo("\nDone.")
    else:
        click.echo(f"Catalogue already exists at {cat_path} (use --reset to repopulate)")

    if not no_serve:
        import uvicorn
        from .api.app import create_app
        click.echo(f"\nOpen http://localhost:{port} in your browser\n")
        uvicorn.run(create_app(cat_path), host="127.0.0.1", port=port)


# ── ls ─────────────────────────────────────────────────────────────────────

@main.command("ls")
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
def list_sweeps(path: str) -> None:
    """List sweeps in a catalogue."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    sweeps = cat.list_sweeps()
    if not sweeps:
        click.echo("No sweeps found.")
        return
    for s in sweeps:
        runs = cat._store.list_runs(s.id)
        counts: dict[str, int] = {}
        for r in runs:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
        parts = "  ".join(
            f"{k}={v}"
            for k, v in sorted(counts.items())
            if v > 0
        )
        click.echo(f"  [{s.id:4d}]  {s.name:<40}  {len(runs):>4} runs  {parts}")


# ── runs ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("sweep_id", type=int)
def runs(path: str, sweep_id: int) -> None:
    """List runs for a sweep."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    run_list = cat._store.list_runs(sweep_id)
    if not run_list:
        click.echo("No runs found.")
        return
    for r in run_list:
        params_str = ", ".join(f"{k}={v}" for k, v in r.parameters.items())
        click.echo(f"  [{r.id:4d}]  {r.status.value:<12}  {params_str}")


# ── status ─────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.option("--sweep", "sweep_id", type=int, default=None, help="Filter to one sweep.")
@click.option("--slurm", is_flag=True, help="Also query squeue for live Slurm task states.")
def status(path: str, sweep_id: int | None, slurm: bool) -> None:
    """Show run status breakdown for all (or one) sweep."""
    from .sdk import Catalogue
    from .slurm import query_job_status

    cat = Catalogue.open(path)
    sweeps = cat.list_sweeps()
    if sweep_id is not None:
        sweeps = [s for s in sweeps if s.id == sweep_id]

    for s in sweeps:
        runs = cat._store.list_runs(s.id)
        counts: dict[str, int] = {}
        for r in runs:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1

        click.echo(f"\nSweep [{s.id}]  {s.name}")
        for st, n in sorted(counts.items()):
            click.echo(f"    {st:<14} {n}")

        if slurm:
            job_ids = {
                r.tags.get("slurm_job_id")
                for r in runs
                if r.tags.get("slurm_job_id")
            }
            for jid in job_ids:
                states = query_job_status(jid)
                if states:
                    click.echo(f"  Slurm job {jid}:")
                    for task, state in sorted(states.items()):
                        click.echo(f"    task {task}: {state}")
                else:
                    click.echo(f"  Slurm job {jid}: not found in squeue (may have completed)")


# ── record ─────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
@click.argument("file_path", metavar="FILE")
@click.option("--name", default="", help="Resource name (defaults to filename).")
@click.option("--type", "resource_type", default="custom", help="Resource type tag.")
@click.option("--no-complete", is_flag=True, default=False,
              help="Attach the file but do NOT mark the run as completed.")
def record(path: str, run_id: int, file_path: str,
           name: str, resource_type: str, no_complete: bool) -> None:
    """Attach an output file to a run (called from within a Slurm job).

    \b
    Example in your job script:
        sutra record $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID ./output.dat --name solver_output
    """
    from .sdk import Catalogue
    from .core.models import RunStatus

    cat = Catalogue.open(path)
    run = cat._store.get_run(run_id)
    if run is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)

    src = Path(file_path)
    if not src.exists():
        click.echo(f"Error: file not found: {file_path}", err=True)
        sys.exit(1)

    file_hash, rel_path, file_size = cat._resource_store.store(src)
    cat._store.create_resource(
        run_id=run_id,
        name=name or src.name,
        resource_type=resource_type,
        file_hash=file_hash,
        rel_path=rel_path,
        file_size=file_size,
        mime_type=None,
        metadata={},
    )

    if not no_complete:
        cat._store.update_run_status(
            run_id, RunStatus.completed, completed_at=datetime.now(timezone.utc)
        )
        click.echo(f"Attached {src.name} to run {run_id}  →  status: completed")
    else:
        click.echo(f"Attached {src.name} to run {run_id}")


# ── mark ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
@click.argument("status_value",
                metavar="STATUS",
                type=click.Choice(["running", "completed", "failed", "pending"],
                                  case_sensitive=False))
def mark(path: str, run_id: int, status_value: str) -> None:
    """Update the status of a run.

    \b
    Typical use inside a job script:
        sutra mark $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID running   # job begins
        sutra mark $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID failed    # on error
    """
    from .core.models import RunStatus
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    run = cat._store.get_run(run_id)
    if run is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)

    now = datetime.now(timezone.utc)
    st  = RunStatus(status_value.lower())
    cat._store.update_run_status(
        run_id, st,
        started_at=now   if st == RunStatus.running   else None,
        completed_at=now if st in (RunStatus.completed, RunStatus.failed) else None,
    )
    click.echo(f"Run {run_id}  →  {status_value}")


# ── harvest ─────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("sweep_id", type=int)
@click.option("--extractors", "extractors_path", default=None, metavar="FILE",
              help="Python file that defines a register(sweep) function which "
                   "calls sweep.add_extractor(...).  Required unless extractors "
                   "are registered programmatically before calling harvest.")
@click.option("--force", is_flag=True,
              help="Re-harvest runs that are already marked harvested.")
@click.option("--workers", type=int, default=1, show_default=True, metavar="N",
              help="Number of runs to process in parallel.  Default 1 (sequential). "
                   "Increase only when the machine has spare capacity — parallel "
                   "extractors compete with active simulation runs for CPU and disk.")
def harvest(path: str, sweep_id: int, extractors_path: str | None, force: bool, workers: int) -> None:
    """Run extractors on completed runs, pulling observables from output files.

    \b
    Extractors are Python functions (Path -> scalar | np.ndarray) and must be
    registered on the sweep before harvest can do anything.  Supply them via a
    Python file that defines a register(sweep) function:

        # extractors.py
        def parse_Cd(p): ...
        def register(sweep):
            sweep.add_extractor("result.Cd", "solver_output", parse_Cd)

    Then call:
        sutra harvest ./results 1 --extractors extractors.py

    \b
    Without --extractors the command will warn and do nothing, because
    extractor functions are not stored in the catalogue — they live in
    your Python code.
    """
    import importlib.util
    from .sdk import Catalogue

    cat   = Catalogue.open(path)
    sweep = cat.get_sweep(sweep_id)
    if sweep is None:
        click.echo(f"Error: sweep {sweep_id} not found.", err=True)
        sys.exit(1)

    if extractors_path is not None:
        ep = Path(extractors_path)
        if not ep.exists():
            click.echo(f"Error: extractors file not found: {ep}", err=True)
            sys.exit(1)
        spec   = importlib.util.spec_from_file_location("_sutra_extractors", ep)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not hasattr(module, "register"):
            click.echo(
                f"Error: {ep} must define a register(sweep) function.", err=True
            )
            sys.exit(1)
        module.register(sweep)
    else:
        click.echo(
            "Warning: no --extractors file supplied.  "
            "Harvest will mark runs as harvested but extract no observable values.",
            err=True,
        )

    n = sweep.harvest(force=force, workers=workers)
    click.echo(f"Harvested {n} run(s) in sweep {sweep_id}.")


# ── note ────────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
@click.argument("text")
def note(path: str, run_id: int, text: str) -> None:
    """Set a free-text note on a run.

    \b
        sutra note $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID "converged at iter 42"
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    if cat._store.get_run(run_id) is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)
    cat._store.update_run_notes(run_id, text)
    click.echo(f"Run {run_id}: note saved.")


# ── tag ─────────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
@click.argument("pairs", nargs=-1, metavar="KEY=VALUE ...")
@click.option("--replace", is_flag=True,
              help="Replace all existing tags instead of merging.")
def tag(path: str, run_id: int, pairs: tuple[str, ...], replace: bool) -> None:
    """Set key=value tags on a run (merges with existing unless --replace).

    \b
        sutra tag $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID mesh=fine solver=v2
    """
    from .sdk import Catalogue

    if not pairs:
        click.echo("Error: supply at least one KEY=VALUE pair.", err=True)
        sys.exit(1)

    new_tags: dict[str, str] = {}
    for p in pairs:
        if "=" not in p:
            click.echo(f"Error: expected KEY=VALUE, got {p!r}", err=True)
            sys.exit(1)
        k, _, v = p.partition("=")
        new_tags[k.strip()] = v.strip()

    cat = Catalogue.open(path)
    run = cat._store.get_run(run_id)
    if run is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)

    merged = new_tags if replace else {**(run.tags or {}), **new_tags}
    cat._store.update_run_tags(run_id, merged)
    click.echo(f"Run {run_id}: tags updated → {merged}")


# ── init ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.option("--name", default=None, help="Catalogue name (defaults to directory name).")
def init(path: str, name: str | None) -> None:
    """Create a new catalogue at PATH.

    \b
        sutra init ./my_project --name "Turbulence study"
    """
    from .sdk import Catalogue

    p = Path(path)
    if (p / ".sutra" / "catalogue.db").exists():
        click.echo(f"Catalogue already exists at {p}")
        return
    cat = Catalogue.open(p, name=name or p.name)
    click.echo(f"Created catalogue '{cat._store.get_catalogue(cat.id).name}' at {p}")


# ── show ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
def show(path: str, run_id: int) -> None:
    """Print full details for a single run.

    \b
        sutra show $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    run = cat._store.get_run(run_id)
    if run is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)

    sweep = cat._store.get_sweep(run.sweep_id)

    # ── header ────────────────────────────────────────────────────────────
    click.echo(f"\nRun {run_id}  [{run.uuid}]")
    click.echo(f"  Sweep    : [{run.sweep_id}] {sweep.name if sweep else '?'}")
    click.echo(f"  Status   : {run.status.value}")
    if run.started_at:
        click.echo(f"  Started  : {run.started_at.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    if run.completed_at and run.started_at:
        secs = (run.completed_at - run.started_at).total_seconds()
        click.echo(f"  Duration : {_fmt_duration(secs)}")

    # ── parameters ────────────────────────────────────────────────────────
    click.echo("\n  Parameters")
    for k, v in (run.parameters or {}).items():
        click.echo(f"    {k:<24} {v}")

    # ── observable values ─────────────────────────────────────────────────
    values = cat._store.list_values_for_run(run_id)
    if values:
        obs_map = {o.id: o for o in cat._store.list_observables(run.sweep_id)}
        scalars = [(obs_map[v.observable_id].name, v.scalar_value)
                   for v in values if v.scalar_value is not None
                   and v.observable_id in obs_map]
        arrays  = [(obs_map[v.observable_id].name, obs_map[v.observable_id].dtype.value)
                   for v in values if v.array_key is not None
                   and v.observable_id in obs_map]
        if scalars:
            click.echo("\n  Scalars")
            for name, val in scalars:
                click.echo(f"    {name:<36} {val:.6g}")
        if arrays:
            click.echo("\n  Arrays")
            for name, dtype in arrays:
                click.echo(f"    {name:<36} ({dtype})")

    # ── resources ─────────────────────────────────────────────────────────
    resources = cat._store.list_resources_for_run(run_id)
    if resources:
        click.echo("\n  Resources")
        for r in resources:
            size_kb = r.file_size / 1024 if r.file_size else 0
            stored  = "stored" if r.stored else "ref"
            click.echo(f"    {r.name:<24} {r.resource_type:<18} "
                       f"{size_kb:>8.1f} KB  {r.file_hash[:12]}…  [{stored}]")

    # ── metadata ──────────────────────────────────────────────────────────
    if run.tags:
        click.echo("\n  Tags")
        for k, v in run.tags.items():
            click.echo(f"    {k}={v}")
    if run.notes:
        click.echo(f"\n  Notes\n    {run.notes}")
    click.echo()


# ── export ──────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("sweep_id", type=int)
@click.option("--output", "-o", default=None, metavar="FILE",
              help="Output file.  Extension determines format: .csv or .json.  "
                   "Defaults to stdout as CSV.")
@click.option("--format", "fmt", default=None, type=click.Choice(["csv", "json"]),
              help="Override format (inferred from --output extension if omitted).")
@click.option("--status", "status_filter", default=None,
              help="Only include runs with this status (e.g. completed).")
def export(path: str, sweep_id: int, output: str | None, fmt: str | None,
           status_filter: str | None) -> None:
    """Export sweep scalar data to CSV or JSON.

    \b
    Each row is one run; columns are parameters + scalar observables.

        sutra export ./results 1 -o results.csv
        sutra export ./results 1 -o results.json
        sutra export ./results 1                  # CSV to stdout
    """
    import csv
    import io
    import json

    from .sdk import Catalogue

    cat   = Catalogue.open(path)
    sweep = cat._store.get_sweep(sweep_id)
    if sweep is None:
        click.echo(f"Error: sweep {sweep_id} not found.", err=True)
        sys.exit(1)

    rows = cat._store.list_scalar_values_for_sweep(sweep_id)
    if status_filter:
        runs_by_id = {r.id: r for r in cat._store.list_runs(sweep_id)}
        rows = [r for r in rows if runs_by_id.get(r["run_id"], None)
                and runs_by_id[r["run_id"]].status.value == status_filter]

    if not rows:
        click.echo("No rows to export.", err=True)
        return

    # Determine format
    if fmt is None:
        if output and output.endswith(".json"):
            fmt = "json"
        else:
            fmt = "csv"

    if fmt == "json":
        text = json.dumps(rows, indent=2, default=str)
    else:
        buf = io.StringIO()
        cols = list(rows[0].keys())
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
        text = buf.getvalue()

    if output:
        Path(output).write_text(text)
        click.echo(f"Wrote {len(rows)} rows → {output}")
    else:
        click.echo(text, nl=False)


# ── watch ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.option("--sweep", "sweep_id", type=int, default=None,
              help="Filter to one sweep.")
@click.option("--interval", "-n", default=10, show_default=True,
              help="Refresh interval in seconds.")
def watch(path: str, sweep_id: int | None, interval: int) -> None:
    """Poll and redisplay run status until all runs are done.

    \b
        sutra watch ./results --sweep 1 --interval 5
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)

    def _render() -> tuple[str, bool]:
        sweeps = cat.list_sweeps()
        if sweep_id is not None:
            sweeps = [s for s in sweeps if s.id == sweep_id]
        lines = [f"  {datetime.now().strftime('%H:%M:%S')}  "
                 f"(refreshing every {interval}s — Ctrl+C to quit)\n"]
        all_done = True
        for s in sweeps:
            run_list = cat._store.list_runs(s.id)
            counts: dict[str, int] = {}
            for r in run_list:
                counts[r.status.value] = counts.get(r.status.value, 0) + 1
            parts = "  ".join(f"{k}={v}" for k, v in sorted(counts.items()) if v)
            lines.append(f"  [{s.id:4d}]  {s.name:<40}  {parts}")
            if counts.get("running", 0) or counts.get("pending", 0) or counts.get("submitted", 0):
                all_done = False
        return "\n".join(lines), all_done

    try:
        while True:
            text, done = _render()
            click.clear()
            click.echo(text)
            if done:
                click.echo("\n  All runs finished.")
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        pass


# ── run ─────────────────────────────────────────────────────────────────────

def _tee(src_pipe, *dest_writers):
    """Read lines from src_pipe and write to all dest_writers."""
    for line in iter(src_pipe.readline, b''):
        for d in dest_writers:
            d.write(line)
    for d in dest_writers:
        d.flush()


@main.command("run", context_settings=dict(allow_extra_args=True, ignore_unknown_options=True))
@click.argument("path", metavar="CATALOGUE_PATH")
@click.option("--sweep", "sweep_id", type=int, required=True, help="Sweep ID to attach this run to.")
@click.option("--params", "params_file", default=None, metavar="FILE",
              help="JSON file of parameters to pass to the run.")
@click.option("--param", "param_overrides", multiple=True, metavar="KEY=VAL",
              help="Individual parameter override (repeatable).")
@click.option("--reason", default=None, help="Free-text note / reason for this run.")
@click.option("--input", "input_files", multiple=True, metavar="FILE",
              help="Input file to fingerprint and attach (repeatable).")
@click.option("--allow-dirty", is_flag=True, default=False,
              help="Allow running with uncommitted git changes.")
@click.option("--json", "emit_json", is_flag=True, default=False,
              help="Print one JSON line on stdout with {run_uuid, exit_code, status} "
                   "so a caller can match the resulting run without parameter heuristics.")
@click.argument("command", nargs=-1, type=click.UNPROCESSED)
def run_cmd(
    path: str,
    sweep_id: int,
    params_file: str | None,
    param_overrides: tuple[str, ...],
    reason: str | None,
    input_files: tuple[str, ...],
    allow_dirty: bool,
    emit_json: bool,
    command: tuple[str, ...],
) -> None:
    """Wrap any command and record it as a run in the catalogue.

    \b
    The command and its arguments must come after '--':
        sutra run ./results --sweep 1 --reason "baseline" -- python train.py --lr 0.01
    """
    import json

    from .core.models import RunStatus
    from .sdk import Catalogue, _capture_env
    from .core.git_utils import check_clean

    if not command:
        click.echo("Error: no command supplied (add -- COMMAND [ARGS...]).", err=True)
        sys.exit(1)

    cat = Catalogue.open(path)

    # Verify sweep exists
    sweep_db = cat._store.get_sweep(sweep_id)
    if sweep_db is None:
        click.echo(f"Error: sweep {sweep_id} not found.", err=True)
        sys.exit(1)

    # ── Build parameters dict ─────────────────────────────────────────────
    parameters: dict = {}
    if params_file is not None:
        pf = Path(params_file)
        if not pf.exists():
            click.echo(f"Error: params file not found: {params_file}", err=True)
            sys.exit(1)
        parameters = json.loads(pf.read_text())

    for kv in param_overrides:
        if "=" not in kv:
            click.echo(f"Error: --param expects KEY=VAL, got {kv!r}", err=True)
            sys.exit(1)
        k, _, v = kv.partition("=")
        # Try to parse as JSON value; fall back to plain string
        try:
            parameters[k.strip()] = json.loads(v.strip())
        except json.JSONDecodeError:
            parameters[k.strip()] = v.strip()

    # ── Build provenance ──────────────────────────────────────────────────
    # Resolve git state against the catalogue's path (the user's project),
    # not the shell's CWD. Matches the SDK's behaviour.
    git_info = check_clean(cwd=Path(path).resolve(), allow_dirty=allow_dirty)
    provenance: dict = {
        "argv": sys.argv[:],
        "commands": [],
        "command": list(command),
        "params_file": params_file,
        "env": _capture_env(),
        **({
            "git_commit": git_info["commit"],
            "git_branch": git_info["branch"],
            "git_dirty":  git_info["dirty"],
            "git_remote": git_info.get("remote"),
        } if git_info else {}),
    }

    # ── Create run record ─────────────────────────────────────────────────
    db_run = cat._store.create_run(sweep_id, parameters, {})
    run_id = db_run.id
    cat._store.update_run_provenance(run_id, provenance)
    cat._store.update_run_status(
        run_id, RunStatus.running, started_at=datetime.now(timezone.utc)
    )
    if reason:
        cat._store.update_run_notes(run_id, reason)

    # ── Attach params_file as resource ────────────────────────────────────
    if params_file is not None:
        pf = Path(params_file)
        file_hash, rel_path, file_size = cat._resource_store.store(pf)
        cat._store.create_resource(
            run_id=run_id,
            name="params_file",
            resource_type="params",
            file_hash=file_hash,
            rel_path=rel_path,
            file_size=file_size,
            mime_type="application/json",
            metadata={},
        )

    # ── Attach input files as resources ───────────────────────────────────
    for inp in input_files:
        inp_path = Path(inp)
        if not inp_path.exists():
            click.echo(f"Warning: input file not found, skipping: {inp}", err=True)
            continue
        file_hash, rel_path, file_size = cat._resource_store.store(inp_path)
        cat._store.create_resource(
            run_id=run_id,
            name=inp_path.name,
            resource_type="input",
            file_hash=file_hash,
            rel_path=rel_path,
            file_size=file_size,
            mime_type=None,
            metadata={},
        )

    # ── Execute the command, tee-ing stdout + stderr ──────────────────────
    stdout_buf = io.BytesIO()
    stderr_buf = io.BytesIO()

    proc = subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    t_out = threading.Thread(
        target=_tee, args=(proc.stdout, sys.stdout.buffer, stdout_buf)
    )
    t_err = threading.Thread(
        target=_tee, args=(proc.stderr, sys.stderr.buffer, stderr_buf)
    )
    t_out.start()
    t_err.start()
    proc.wait()
    t_out.join()
    t_err.join()

    # ── Attach stdout / stderr as resources ───────────────────────────────
    for buf, name, rtype in (
        (stdout_buf, "stdout", "stdout"),
        (stderr_buf, "stderr", "stderr"),
    ):
        data = buf.getvalue()
        file_hash, rel_path, file_size = cat._resource_store.store_bytes(data)
        cat._store.create_resource(
            run_id=run_id,
            name=name,
            resource_type=rtype,
            file_hash=file_hash,
            rel_path=rel_path,
            file_size=file_size,
            mime_type="text/plain",
            metadata={},
        )

    # ── Finalise run ──────────────────────────────────────────────────────
    exit_code = proc.returncode
    cat._store.update_run_tags(run_id, {"exit_code": exit_code})

    final_status = RunStatus.completed if exit_code == 0 else RunStatus.failed
    cat._store.update_run_status(
        run_id, final_status, completed_at=datetime.now(timezone.utc)
    )
    click.echo(
        f"\nRun {run_id} → {final_status.value} (exit code {exit_code})",
        err=True,
    )
    if emit_json:
        run_row = cat._store.get_run(run_id)
        click.echo(json.dumps({
            "run_uuid": run_row.uuid if run_row else None,
            "run_id":   run_id,
            "exit_code": exit_code,
            "status":   final_status.value,
        }))
    if exit_code != 0:
        sys.exit(exit_code)


# ── rerun ────────────────────────────────────────────────────────────────────

@main.command("rerun")
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("run_id", type=int)
@click.option("--allow-dirty", is_flag=True, default=False,
              help="Allow re-running with uncommitted git changes.")
def rerun_cmd(path: str, run_id: int, allow_dirty: bool) -> None:
    """Re-execute a previously recorded run and create a new run record.

    \b
    The original command is read from the run's provenance.  If the run was
    created with the SDK (no stored command), instructions for manual re-run
    are printed instead.

        sutra rerun ./results 42
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    db_run = cat._store.get_run(run_id)
    if db_run is None:
        click.echo(f"Error: run {run_id} not found.", err=True)
        sys.exit(1)

    prov = db_run.provenance or {}
    stored_command = prov.get("command")

    if not stored_command:
        # SDK-only run — no command to replay
        click.echo(
            f"Run {run_id} was created via the SDK (no stored command).\n"
            "To reproduce it, call Sweep.run() with the following parameters:",
            err=False,
        )
        for k, v in (db_run.parameters or {}).items():
            click.echo(f"  {k} = {v!r}")
        return

    # Rebuild the params_file path from the stored resource if available
    resources = cat._store.list_resources_for_run(run_id)
    params_file_arg: list[str] = []
    for res in resources:
        if res.resource_type == "params" and res.name == "params_file":
            abs_p = res.abs_path
            if abs_p and Path(abs_p).exists():
                params_file_arg = ["--params", abs_p]
            break

    # Construct and invoke `sutra run` with the same sweep + parameters
    sweep_id = db_run.sweep_id
    param_args: list[str] = []
    import json
    for k, v in (db_run.parameters or {}).items():
        param_args += ["--param", f"{k}={json.dumps(v)}"]

    dirty_flag = ["--allow-dirty"] if allow_dirty else []

    new_argv = (
        [sys.argv[0], "run", path,
         "--sweep", str(sweep_id)]
        + dirty_flag
        + params_file_arg
        + param_args
        + ["--"]
        + list(stored_command)
    )

    click.echo(
        f"Re-running: {' '.join(new_argv[1:])}",
        err=True,
    )

    # Re-exec via subprocess to preserve tty behaviour and re-use all `run` logic
    result = subprocess.run(new_argv)
    sys.exit(result.returncode)


# ── submit ───────────────────────────────────────────────────────────────────

@main.command()
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("sweep_id", type=int)
@click.option("--script", "user_script", required=True,
              help="Path to the bash worker script to submit.")
@click.option("--show", is_flag=True,
              help="Print generated wrapper script instead of submitting.")
def submit(path: str, sweep_id: int, user_script: str, show: bool) -> None:
    """Submit all pending runs in a sweep to Slurm.

    \b
    Generates a wrapper that exports SUTRA_RUN_ID / SUTRA_CATALOGUE_PATH for
    each array task, then execs the user's worker script.  Resource directives
    (#SBATCH --partition / --time / --mem) belong in the worker script or as
    extra sbatch flags:

        sbatch --partition=gpu --time=4:00:00 .sutra/slurm/wrapper.sh
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    sweep = cat.get_sweep(sweep_id)
    result = sweep.submit_slurm(user_script, dry_run=show)

    if show:
        click.echo(result)
    else:
        click.echo(f"Submitted Slurm job array: {result}")


# ── lineage / stale ─────────────────────────────────────────────────────────

_UUID_PREFIX_TO_KIND = {
    "run-":      "run",
    "resource-": "resource",
    "obsval-":   "observable_value",
    "nplot-":    "named_plot",
}


def _kind_from_uuid(uid: str) -> str:
    for prefix, kind in _UUID_PREFIX_TO_KIND.items():
        if uid.startswith(prefix):
            return kind
    raise click.ClickException(
        f"UUID {uid!r} has no recognized prefix. "
        f"Expected one of: {', '.join(_UUID_PREFIX_TO_KIND)}"
    )


def _resolve_artifact(store, kind: str, uid: str) -> int:
    if kind == "run":
        row = store.get_run_by_uuid(uid)
    elif kind == "resource":
        row = store.get_resource_by_uuid(uid)
    elif kind == "observable_value":
        # No dedicated by-uuid lookup; fall back to a small scan.
        from sqlmodel import select
        from .core.models import ObservableValue
        with store.session() as s:
            row = s.exec(select(ObservableValue).where(ObservableValue.uuid == uid)).first()
    elif kind == "named_plot":
        row = store.get_named_plot(uid)
    else:
        raise click.ClickException(f"Unknown kind: {kind}")
    if row is None:
        raise click.ClickException(f"{kind} {uid} not found")
    return row.id


@main.command()
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.argument("uid", metavar="UUID")
@click.option("--depth", type=int, default=10, show_default=True,
              help="Maximum traversal depth.")
def lineage(path: str, uid: str, depth: int) -> None:
    """Show the lineage graph for a run, resource, observable value, or plot.

    \b
        sutra lineage ./my_cat run-abc123
        sutra lineage ./my_cat resource-mesh-001
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    kind = _kind_from_uuid(uid)
    artifact_id = _resolve_artifact(cat._store, kind, uid)

    click.echo(f"{kind} {uid} (id={artifact_id})")
    click.echo()

    up = cat.lineage(kind, artifact_id, direction="up", max_depth=depth)
    down = cat.lineage(kind, artifact_id, direction="down", max_depth=depth)

    click.echo(f"Upstream ({len(up)}):")
    for r in up:
        bullet = "  " * r["depth"] + f"↑ {r['kind']:>18} #{r['id']}  ({r['relation']})"
        if r.get("name"):
            bullet += f"  name={r['name']}"
        click.echo(bullet)
    if not up:
        click.echo("  (none)")
    click.echo()

    click.echo(f"Downstream ({len(down)}):")
    for r in down:
        bullet = "  " * r["depth"] + f"↓ {r['kind']:>18} #{r['id']}  ({r['relation']})"
        if r.get("name"):
            bullet += f"  name={r['name']}"
        click.echo(bullet)
    if not down:
        click.echo("  (none)")


@main.command()
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.option("--kind", "kinds", multiple=True,
              type=click.Choice(["run", "observable_value", "named_plot"]),
              help="Filter to these artifact kinds. Default: all.")
def stale(path: str, kinds: tuple[str, ...]) -> None:
    """List stale artifacts in the catalogue.

    \b
        sutra stale ./my_cat
        sutra stale ./my_cat --kind run --kind observable_value
    """
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    rows = cat.list_stale(kinds=list(kinds) if kinds else None)
    if not rows:
        click.echo("(no stale artifacts)")
        return
    by_kind: dict[str, list[dict]] = {}
    for r in rows:
        by_kind.setdefault(r["kind"], []).append(r)
    for kind, items in by_kind.items():
        click.echo(f"{kind} ({len(items)} stale):")
        for it in items:
            click.echo(f"  {it['uuid']}")


# ── studies ─────────────────────────────────────────────────────────────────

@main.group()
def studies() -> None:
    """Manage studies — coordinated groupings of sweeps."""


@studies.command("list")
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
def studies_list(path: str) -> None:
    """List studies in a catalogue."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    rows = cat.list_studies()
    if not rows:
        click.echo("(no studies)")
        return
    for st in rows:
        click.echo(f"{st.uuid}  {st.name}  ({st.description or '—'})")


@studies.command("create")
@click.argument("path", default=".", metavar="CATALOGUE_PATH")
@click.argument("name")
@click.option("--description", "-d", default=None)
def studies_create(path: str, name: str, description: str | None) -> None:
    """Create a new study."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    study = cat.create_study(name=name, description=description)
    click.echo(f"Created study {study.uuid}: {study.name}")


@studies.command("show")
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("study_uuid")
def studies_show(path: str, study_uuid: str) -> None:
    """Show a study with its member sweeps and aggregate stats."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    study = cat.get_study(study_uuid)
    if study is None:
        click.echo(f"Study {study_uuid} not found.", err=True)
        raise click.exceptions.Exit(1)
    row = cat._store.get_study(study.id)
    click.echo(f"{row.name}  ({row.uuid})")
    if row.description:
        click.echo(row.description)
    click.echo()
    sweeps = study.list_sweeps()
    click.echo(f"Sweeps ({len(sweeps)}):")
    for sw in sweeps:
        click.echo(f"  {sw.uuid}  {sw.name}")
    stats = study.aggregate_stats()
    if stats:
        click.echo()
        click.echo("Aggregate stats:")
        for name, st in stats.items():
            click.echo(
                f"  {name}: n={st['n']} min={st['min']:.4g} "
                f"max={st['max']:.4g} mean={st['mean']:.4g}"
            )


@studies.command("add-sweep")
@click.argument("path", metavar="CATALOGUE_PATH")
@click.argument("study_uuid")
@click.argument("sweep_uuid")
def studies_add_sweep(path: str, study_uuid: str, sweep_uuid: str) -> None:
    """Add a sweep to a study."""
    from .sdk import Catalogue

    cat = Catalogue.open(path)
    study = cat.get_study(study_uuid)
    if study is None:
        click.echo(f"Study {study_uuid} not found.", err=True)
        raise click.exceptions.Exit(1)
    sweep_row = cat._store.get_sweep_by_uuid(sweep_uuid)
    if sweep_row is None:
        click.echo(f"Sweep {sweep_uuid} not found.", err=True)
        raise click.exceptions.Exit(1)
    cat._store.add_sweep_to_study(study.id, sweep_row.id)
    click.echo(f"Added sweep {sweep_uuid} to study {study.uuid}")


# ── helpers ─────────────────────────────────────────────────────────────────

def _fmt_duration(secs: float) -> str:
    secs = int(secs)
    h, rem = divmod(secs, 3600)
    m, s   = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


