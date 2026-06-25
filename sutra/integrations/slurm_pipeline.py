"""
Sutra ↔ slurm-pipeline integration adapter.

Background: what is slurm-pipeline?
------------------------------------
slurm-pipeline (https://github.com/buttenschoen-lab-umass/slurm-pipeline) runs
**ensemble** simulations on a Slurm cluster.  For each point in a parameter
grid it launches N independent realisations (e.g. 50 stochastic runs of the
same ODE), collects their output into ``SimulationResult`` objects, and then
calls registered **ensemble_analysis_functions** once per parameter point with
the full list of results.

A ``SimulationResult`` carries:

    result.time        — time points (numpy array)
    result.solution    — state trajectory (numpy array)
    result.params      — parameter dict for this realisation
    result.analysis    — dict of per-realisation scalar/array quantities
                         computed by your analysis_functions
    result.output_dir  — NFS directory where the job wrote its output files

Sutra's role in this workflow:
    * Pre-declare observables and create pending Run records before submission.
    * On the compute node, receive the ensemble results and record observables
      (and optionally auto-attach output files) back into the catalogue.
    * On the login node, browse results in the Sutra UI as jobs complete.

Minimal usage
-------------
On the login node, before submitting:

    from sutra import Catalogue, Observable
    from sutra.integrations.slurm_pipeline import make_sutra_ensemble_recorder
    from slurm_pipeline import ParameterScan, SlurmPipeline, SlurmConfig
    import itertools, statistics

    cat = Catalogue.open("/nfs/results/my_project")
    sweep = cat.create_sweep(
        "Re_aoa",
        parameters={"Re": [1e4, 1e5], "aoa": [0, 5]},
        observables=[
            Observable("result.mean_Cd", dtype="scalar"),
            Observable("result.std_Cd",  dtype="scalar"),
        ],
    )
    configs = [{"Re": Re, "aoa": aoa}
               for Re, aoa in itertools.product([1e4, 1e5], [0, 5])]
    runs = sweep.plan(configs)
    sweep.write_run_map("/nfs/results/run_map.json", runs)

    record_to_sutra = make_sutra_ensemble_recorder(
        catalogue_path="/nfs/results/my_project",
        run_map_path="/nfs/results/run_map.json",
        extractors={
            "result.mean_Cd": lambda res: statistics.mean(r.analysis["Cd"] for r in res),
            "result.std_Cd":  lambda res: statistics.stdev(r.analysis["Cd"] for r in res),
        },
    )

    scan = ParameterScan(
        MyModel,
        base_params={},
        integrator_params={"dt": 0.01, "t_end": 100.0},
        scan_params={"Re": [1e4, 1e5], "aoa": [0, 5]},
        analysis_functions={"Cd": lambda t, sol, m: compute_Cd(t, sol, m)},
        ensemble_analysis_functions={"sutra": record_to_sutra},
    )

    config = SlurmConfig.for_cpu_intensive(
        job_name="Re_aoa_scan", partition="general", cpus_per_task=4
    )
    pipeline = SlurmPipeline(nfs_workdir="/nfs/results/slurm_workdir")
    pipeline.submit_parameter_scan(scan, config, n_simulations_per_point=50)

With automatic output-file tracking
------------------------------------
Pass ``output_patterns`` to have Sutra automatically attach all files from
``result.output_dir`` (populated by slurm-pipeline) that match the given glob
patterns.  No extra ``resource_map_fn`` needed:

    record_to_sutra = make_sutra_ensemble_recorder(
        catalogue_path="/nfs/results/my_project",
        run_map_path="/nfs/results/run_map.json",
        output_patterns=["*.h5", "run.log"],   # auto-attach from output_dir
        extractors={...},
    )

If your output directory follows a parametric naming scheme that differs from
``result.output_dir``, pass ``output_dir`` as a format-string template:

    output_dir="/nfs/scratch/Re{Re:.0f}_aoa{aoa:.0f}/results/"

How it works
------------
slurm-pipeline calls ``ensemble_analysis_functions`` on the compute node after
all N simulations for a parameter point complete.  The returned callable:

1. Reads the ``run_map_path`` JSON file from NFS.
2. Matches this task's parameter dict (taken from ``results[0].params``) against
   the run-map entries using tolerant float comparison — no reliance on
   ``$SLURM_ARRAY_TASK_ID`` ordering.
3. Opens a ``Run.resume_by_uuid()`` context (pending → running → completed/failed).
4. Auto-attaches output files from ``results[0].output_dir`` (or ``output_dir``
   template) matching ``output_patterns``.
5. Calls each extractor with the full ``results`` list and records the return
   value as a Sutra observable.
6. Returns a dict of ``{obs_name: value}`` which slurm-pipeline stores as its
   own ensemble-analysis output.

The catalogue must be accessible from the compute nodes via an NFS mount at the
same path used on the login node.  ``catalogue_path`` and ``run_map_path`` are
both passed as literal strings — no env-var magic is needed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable


# ── parameter matching ────────────────────────────────────────────────────────

def _params_match(a: dict, b: dict, rtol: float = 1e-6) -> bool:
    """Return True if every key-value pair in *a* matches *b* within tolerance.

    Floats are compared with relative tolerance *rtol*.  All other types use
    equality.  Keys present in *b* but absent in *a* are ignored — the run-map
    entry may carry extra fields (e.g. tags) without breaking the match.
    """
    for key, va in a.items():
        if key not in b:
            return False
        vb = b[key]
        if isinstance(va, float) or isinstance(vb, float):
            fa, fb = float(va), float(vb)
            if math.isnan(fa) or math.isnan(fb):
                if not (math.isnan(fa) and math.isnan(fb)):
                    return False
            elif abs(fa - fb) > rtol * max(abs(fa), abs(fb), 1e-300):
                return False
        else:
            if va != vb:
                return False
    return True


def _find_run_uuid(run_map: list[dict], task_params: dict) -> str:
    """Return the UUID of the run whose params match *task_params*.

    Raises ``RuntimeError`` if no entry matches or more than one entry matches
    (which would indicate a badly constructed run map).
    """
    matches = [e for e in run_map if _params_match(task_params, e["params"])]
    if not matches:
        formatted = json.dumps(task_params, default=str)
        raise RuntimeError(
            f"No Sutra run found matching params {formatted}.\n"
            "Ensure sweep.write_run_map() was called with the same configs "
            "passed to sweep.plan(), and that the run-map file is readable "
            "from the compute node."
        )
    if len(matches) > 1:
        uuids = [m["run_uuid"] for m in matches]
        raise RuntimeError(
            f"Ambiguous run map: {len(matches)} runs match params "
            f"{json.dumps(task_params, default=str)}.\n"
            f"Matching UUIDs: {uuids}\n"
            "Each parameter combination in the sweep must be unique."
        )
    return matches[0]["run_uuid"]


# ── output file helpers ───────────────────────────────────────────────────────

def output_glob(
    dir_template: str,
    patterns: list[str] | str = "*",
) -> Callable[[dict, list[Any]], dict[str, Path]]:
    """Return a ``resource_map_fn`` that globs a parametric output directory.

    Use this when output files live in a directory whose path is determined by
    the simulation parameters (e.g. ``/nfs/scratch/Re10000_aoa5/``).

    ``dir_template`` is a Python format string with ``{param_name}``
    placeholders::

        output_glob("/nfs/scratch/Re{Re:.0f}_aoa{aoa:.0f}/", patterns=["*.h5"])

    The returned function has the signature expected by ``resource_map_fn``::

        fn(params: dict, results: list) -> dict[str, Path]

    Each matching file is keyed by its stem (``path.stem``).  If two files share
    a stem across different patterns, the later match uses the full filename
    (``path.name``) to avoid collisions.

    For most slurm-pipeline workflows, prefer passing ``output_patterns``
    directly to ``make_sutra_ensemble_recorder`` instead — it reads
    ``results[0].output_dir`` automatically, so no template is needed.
    """
    if isinstance(patterns, str):
        patterns = [patterns]

    def _map(params: dict, results: list) -> dict[str, Path]:
        out_dir = Path(dir_template.format(**params))
        found: dict[str, Path] = {}
        for pattern in patterns:
            for p in sorted(out_dir.glob(pattern)):
                if p.is_file():
                    key = p.stem if p.stem not in found else p.name
                    found[key] = p
        return found

    return _map


# ── adapter factory ───────────────────────────────────────────────────────────

def make_sutra_ensemble_recorder(
    catalogue_path: str | Path,
    run_map_path: str | Path,
    extractors: dict[str, Callable[[list[Any]], Any]],
    *,
    output_patterns: list[str] | str | None = None,
    output_dir: str | None = None,
    resource_map_fn: Callable[[dict, list[Any]], dict[str, Any]] | None = None,
    skip_if_completed: bool = True,
) -> Callable[[list[Any]], dict[str, Any]]:
    """Return an ``ensemble_analysis_function`` that records results into Sutra.

    Pass the returned callable as a value in slurm-pipeline's
    ``ensemble_analysis_functions`` dict::

        scan = ParameterScan(
            ...,
            ensemble_analysis_functions={"sutra": record_fn},
        )

    Args:
        catalogue_path:
            Absolute NFS path to the Sutra catalogue root (the directory that
            contains ``.sutra/``).  Must be accessible from compute nodes.
        run_map_path:
            Path to the JSON file written by ``sweep.write_run_map()``.  Must
            be accessible from compute nodes.
        extractors:
            Mapping of ``observable_name → fn(results)``.  Each function
            receives the full ``list[SimulationResult]`` for this parameter
            point and must return a scalar (``float``/``int``) or a NumPy array
            matching the observable's declared dtype.
        output_patterns:
            Glob pattern(s) — e.g. ``["*.h5", "run.log"]`` — for output files
            to automatically attach as Sutra resources.  Files are discovered
            from ``results[0].output_dir`` (populated by slurm-pipeline) unless
            ``output_dir`` is also given.  Each matching file is stored under
            its stem as the resource name.  This is the recommended way to
            capture solver output files without writing a custom
            ``resource_map_fn``.
        output_dir:
            Python format-string template for the output directory, with
            ``{param_name}`` placeholders — e.g.
            ``"/nfs/scratch/Re{Re:.0f}_aoa{aoa:.0f}/"``.  Overrides
            ``results[0].output_dir`` when set.  Only used when
            ``output_patterns`` is also set.
        resource_map_fn:
            Escape hatch: ``fn(params, results) -> dict[str, Path | str]``.
            Called inside the ``Run.resume_by_uuid()`` context before
            extractors.  The returned dict maps resource names to file paths.
            Use when ``output_patterns`` does not cover your layout.
        skip_if_completed:
            If ``True`` (default), silently skip recording if the Sutra run is
            already ``completed`` or ``harvested``.  Set to ``False`` to raise
            if the run was already recorded (guards against accidental replays).

    Returns:
        A function ``record(results) -> dict`` compatible with slurm-pipeline's
        ``ensemble_analysis_functions`` interface.
    """
    _cat_path = Path(catalogue_path)
    _map_path = Path(run_map_path)
    _patterns: list[str] | None = (
        [output_patterns] if isinstance(output_patterns, str)
        else output_patterns
    )

    def record(results: list[Any]) -> dict[str, Any]:
        from pathlib import Path as _Path
        from sutra.core.models import RunStatus
        from sutra.sdk import Run

        if not results:
            raise RuntimeError("make_sutra_ensemble_recorder: received empty results list.")

        # ── 1. identify this task's parameters ────────────────────────────
        task_params: dict = results[0].params

        # ── 2. load the run map and find the matching run UUID ─────────────
        run_map: list[dict] = json.loads(_map_path.read_text())
        run_uuid = _find_run_uuid(run_map, task_params)

        # ── 3. check whether to skip (already recorded) ───────────────────
        if skip_if_completed:
            from sutra.core.store import Store
            store = Store(_cat_path / ".sutra" / "catalogue.db")
            db_run = store.get_run_by_uuid(run_uuid)
            if db_run is not None and db_run.status in (
                RunStatus.completed, RunStatus.harvested
            ):
                return {}

        # ── 4. record via Run.resume_by_uuid() ────────────────────────────
        recorded: dict[str, Any] = {}
        with Run.resume_by_uuid(_cat_path, run_uuid) as run:

            # Auto-attach output files via glob patterns
            if _patterns:
                if output_dir is not None:
                    eff_dir = _Path(output_dir.format(**task_params))
                else:
                    raw = getattr(results[0], "output_dir", None)
                    eff_dir = _Path(raw) if raw else None

                if eff_dir is not None and eff_dir.exists():
                    seen: set[str] = set()
                    for pattern in _patterns:
                        for p in sorted(eff_dir.glob(pattern)):
                            if p.is_file():
                                key = p.stem if p.stem not in seen else p.name
                                seen.add(key)
                                run.attach_resource(key, p)

            # Custom resource map (escape hatch)
            if resource_map_fn is not None:
                for res_name, res_path in resource_map_fn(task_params, results).items():
                    run.attach_resource(res_name, _Path(res_path))

            for obs_name, extractor in extractors.items():
                value = extractor(results)
                run.record(obs_name, value)
                recorded[obs_name] = value

        return recorded

    return record


# ── status-sync bridge ────────────────────────────────────────────────────────

# Slurm states that mean "the task is over" — used by the bridge to decide
# which Sutra status to flip a run to. Anything not in either set is left
# alone (still running / pending / unknown).
_SLURM_TERMINAL_OK   = {"COMPLETED", "CD"}
_SLURM_TERMINAL_FAIL = {"FAILED", "F", "TIMEOUT", "TO",
                        "CANCELLED", "CA", "CANCELLED+", "OUT_OF_MEMORY", "OOM",
                        "NODE_FAIL", "NF", "BOOT_FAIL", "BF",
                        "PREEMPTED", "PR", "DEADLINE", "DL"}


class SutraMonitorBridge:
    """Sync Slurm task states into Sutra runs.

    Solves the "job died, Sutra Run is stuck on `submitted` forever" problem.
    Polls ``squeue``/``sacct`` (via slurm-pipeline's ``SlurmMonitor`` when
    present, otherwise via the stdlib helper ``sutra.slurm.query_job_status``)
    and applies terminal-state transitions to the catalogue.

    The mapping ``task_index → run`` works because ``submit_slurm()`` stamps
    each run with a ``slurm_array_task_id`` tag at submission time. Pre-build
    the lookup once per bridge instance — the run set is fixed for a sweep.

    Typical usage from the login node:

        from sutra.integrations.slurm_pipeline import SutraMonitorBridge

        bridge = SutraMonitorBridge(cat, sweep.id, job_id=job_id)
        bridge.sync_loop(interval=30, harvest_on_complete=True)
    """

    def __init__(self, catalogue, sweep_id: int, job_id: str,
                 monitor: object | None = None) -> None:
        self._cat       = catalogue
        self._store     = catalogue._store
        self._sweep_id  = sweep_id
        self._job_id    = job_id
        self._monitor   = monitor              # slurm_pipeline.SlurmMonitor or None
        # Pre-build (task_index → run row) once. The set is fixed for the
        # sweep's submitted runs, so re-scanning on every poll is waste.
        self._by_task = self._build_task_index()

    def _build_task_index(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for r in self._store.list_runs(self._sweep_id):
            tag = (r.tags or {}).get("slurm_array_task_id")
            if tag is not None:
                out[str(tag)] = r
        return out

    # ── state lookup ─────────────────────────────────────────────────────

    def _task_states(self) -> dict[str, str]:
        """Return {task_index: slurm_state}. Prefer the injected monitor; fall
        back to Sutra's own squeue parser for users without slurm-pipeline."""
        if self._monitor is not None and hasattr(self._monitor, "task_states"):
            return {str(k): str(v) for k, v in self._monitor.task_states().items()}
        from ..slurm import query_job_status
        return query_job_status(self._job_id)

    # ── one-shot + loop ──────────────────────────────────────────────────

    def sync_once(self) -> dict[str, int]:
        """Apply terminal-state transitions; return per-state counts of
        what changed this call. Idempotent — re-flipping an already-terminal
        run is a no-op."""
        from ..core.models import RunStatus
        counts = {"completed": 0, "failed": 0, "skipped": 0}
        states = self._task_states()
        for task_index, state in states.items():
            run = self._by_task.get(str(task_index))
            if run is None:
                counts["skipped"] += 1
                continue
            terminal: RunStatus | None = None
            up = state.upper()
            if up in _SLURM_TERMINAL_OK:
                terminal = RunStatus.completed
            elif up in _SLURM_TERMINAL_FAIL:
                terminal = RunStatus.failed
            if terminal is None:
                continue
            # Re-read to avoid clobbering a recorder that already flipped this
            # run during the compute-side recording step.
            fresh = self._store.get_run(run.id)
            if fresh is None or fresh.status in (
                RunStatus.completed, RunStatus.harvested, RunStatus.failed
            ):
                continue
            self._store.update_run_status(run.id, terminal)
            counts[terminal.value] += 1
        return counts

    def all_terminal(self) -> bool:
        """True when every tracked run has reached a terminal Sutra status."""
        from ..core.models import RunStatus
        TERMINAL = (RunStatus.completed, RunStatus.harvested, RunStatus.failed)
        for r in self._by_task.values():
            fresh = self._store.get_run(r.id)
            if fresh is None or fresh.status not in TERMINAL:
                return False
        return True

    def sync_loop(
        self,
        interval: float = 30.0,
        harvest_on_complete: bool = True,
        timeout: float | None = None,
    ) -> dict[str, int]:
        """Block until every tracked run is terminal, then optionally harvest.

        Returns cumulative per-state counts. Raises TimeoutError if *timeout*
        is set and elapses before all runs reach terminal."""
        import time
        totals = {"completed": 0, "failed": 0, "skipped": 0}
        deadline = (time.monotonic() + timeout) if timeout else None
        while True:
            delta = self.sync_once()
            for k, v in delta.items():
                totals[k] = totals.get(k, 0) + v
            if self.all_terminal():
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(
                    f"SutraMonitorBridge.sync_loop: not all tasks terminal "
                    f"after {timeout:.0f}s — {totals}"
                )
            time.sleep(interval)
        if harvest_on_complete:
            self._cat.get_sweep(self._sweep_id).harvest()
        return totals


# ── sweep_from_scan adapter ───────────────────────────────────────────────────

def sweep_from_scan(
    catalogue,
    scan,
    *,
    name: str,
    observables,
    description: str | None = None,
    tags: dict | None = None,
    extractors: dict | None = None,
    plan: bool = True,
):
    """Create a Sutra Sweep that mirrors a slurm-pipeline ParameterScan.

    Builds the parameter grid from the scan's configs, calls
    ``catalogue.create_sweep`` with the supplied observables (+ optional
    ``extractors``), and — when ``plan=True`` — pre-creates pending runs in
    the SAME ORDER as ``scan.configs()`` so ``SLURM_ARRAY_TASK_ID`` aligns
    with run order. That alignment is what lets
    :class:`SutraMonitorBridge` map task index → run via the
    ``slurm_array_task_id`` tag.

    Args:
        catalogue:  open ``sutra.Catalogue``.
        scan:       a ``slurm_pipeline.ParameterScan`` (duck-typed —
                    anything with ``parameter_names()`` + ``configs()``).
        name:       sweep name.
        observables: same list shape as ``catalogue.create_sweep``.
        description / tags / extractors: forwarded to ``create_sweep``.
        plan:       if True (default), call ``sweep.plan(scan.configs())``
                    immediately so the runs exist before submission.

    Returns the created ``Sweep`` (with planned runs if ``plan=True``).
    """
    configs = list(scan.configs())
    if not configs:
        raise ValueError("scan.configs() is empty — nothing to sweep over.")

    keys = list(scan.parameter_names()) if hasattr(scan, "parameter_names") \
           else list(configs[0].keys())
    params: dict[str, list] = {}
    for k in keys:
        seen: dict[Any, None] = {}
        for cfg in configs:
            v = cfg.get(k)
            seen.setdefault(v, None)
        params[k] = list(seen)

    kwargs: dict[str, Any] = {
        "name": name, "parameters": params, "observables": observables,
    }
    if description is not None: kwargs["description"] = description
    if tags is not None:        kwargs["tags"] = tags
    if extractors is not None:  kwargs["extractors"] = extractors
    sweep = catalogue.create_sweep(**kwargs)
    if plan:
        sweep.plan(configs)
    return sweep


# ── marker-file auto-harvest ──────────────────────────────────────────────────

def wait_and_harvest_on_marker(
    catalogue,
    sweep_id: int,
    marker_path: str | Path,
    *,
    poll: float = 30.0,
    timeout: float | None = None,
    force: bool = False,
) -> int:
    """Block until ``marker_path`` appears, then run ``sweep.harvest()``.

    slurm-pipeline writes a ``completed.marker`` file when every task in
    its run has finished. This is a lower-overhead alternative to the
    polling bridge for fully unattended pipelines: no squeue calls, just
    one stat per poll.

    Returns the number of harvested runs. Raises ``TimeoutError`` if
    ``timeout`` elapses before the marker appears.
    """
    import time
    marker = Path(marker_path)
    deadline = (time.monotonic() + timeout) if timeout else None
    while not marker.exists():
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError(
                f"wait_and_harvest_on_marker: {marker_path!s} did not appear "
                f"within {timeout:.0f}s"
            )
        time.sleep(poll)
    sweep = catalogue.get_sweep(sweep_id)
    return sweep.harvest(force=force)
