"""Tutorial 07 — slurm-pipeline integration (workflow walkthrough).

This is the only tutorial that exercises the slurm-pipeline integration.
It can't actually submit to a cluster — your machine doesn't run Slurm —
but it demonstrates every piece of the API using synthetic fakes for the
parts that talk to the scheduler.

The real-world story on a Slurm cluster:

    1. Login node: create the catalogue, declare observables, mirror
       a slurm-pipeline ParameterScan into a Sutra sweep, plan runs.
    2. Login node: wire a recorder into the ParameterScan's
       ensemble_analysis_functions so each compute node calls back into
       Sutra when its task finishes.
    3. Login node: submit_slurm() with the slurm-pipeline SlurmConfig.
       The wrapper script picks up modules + conda_env + setup_commands.
    4. Login node: SutraMonitorBridge polls squeue/sacct and flips
       terminal states into Sutra so the UI stays truthful even when a
       node dies without calling the recorder.

This script walks the same steps but the scan, the monitor, and the
marker file are all faked — no Slurm required.

Run:  python tutorial/07_slurm_pipeline.py
"""
from __future__ import annotations

import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path
from threading import Thread

from sutra import Catalogue, Observable
from sutra.core.models import RunStatus
from sutra.integrations.slurm_pipeline import (
    SutraMonitorBridge,
    sweep_from_scan,
    wait_and_harvest_on_marker,
)


CAT_PATH = Path("./tutorial_catalogues/07_slurm_pipeline")


# ── Step 1: fake the slurm-pipeline ParameterScan ─────────────────────────────
# Real users pass an actual slurm_pipeline.ParameterScan here. The integration
# only needs two methods: parameter_names() and configs().

class FakeScan:
    """Stand-in for slurm_pipeline.ParameterScan — minimal duck-typed shape."""
    def parameter_names(self):
        return ["Re", "aoa"]

    def configs(self):
        return [
            {"Re": Re, "aoa": aoa}
            for Re in [1e4, 1e5]
            for aoa in [0, 5, 10]
        ]


# ── Step 2: fake the SlurmConfig the user would normally import ───────────────
# Real users pass slurm_pipeline.SlurmConfig — anything with the duck-typed
# attributes below works. Sutra's generate_array_script honours each one.

class FakeSlurmConfig:
    job_name       = "Re_aoa_tutorial"
    modules        = ["python/3.13"]
    conda_env      = "sutra"
    setup_commands = ["export OMP_NUM_THREADS=4"]

    def to_sbatch_args(self):
        return {"partition": "general", "cpus-per-task": 4, "time": "1:00:00"}


# ── Step 3: fake the SlurmMonitor the bridge would poll ──────────────────────
# Real users pass slurm_pipeline.SlurmMonitor(job_id). SutraMonitorBridge
# accepts anything with task_states() returning {task_index: slurm_state}.

class FakeMonitor:
    """Walks the array through two rounds: half-done then all-done."""
    def __init__(self):
        self._calls = 0

    def task_states(self):
        self._calls += 1
        if self._calls == 1:
            # Round 1: some tasks finished, one timed out, one failed,
            # the rest are still running.
            return {
                "0": "COMPLETED",
                "1": "FAILED",
                "2": "RUNNING",
                "3": "COMPLETED",
                "4": "RUNNING",
                "5": "TIMEOUT",
            }
        return {str(i): "COMPLETED" for i in range(6)}


def main() -> None:
    cat = Catalogue.open(CAT_PATH, name="Tutorial 07", reset=True)
    cat.declare_observables([
        Observable("result.Cd", dtype="scalar"),
        Observable("result.Cl", dtype="scalar"),
    ])

    # ── 1. mirror the scan into a Sweep + plan runs in scan order ───────
    # sweep_from_scan reads parameter_names() + configs() off the scan and
    # creates a sweep whose run order matches scan.configs() exactly. That's
    # what lets SutraMonitorBridge map SLURM_ARRAY_TASK_ID → Sutra run.
    sweep = sweep_from_scan(
        cat,
        FakeScan(),
        name="Re_aoa",
        observables=["result.Cd", "result.Cl"],
    )
    print(f"[1] sweep_from_scan: {len(sweep.runs())} runs planned")

    # ── 2. dry-render the sbatch script ────────────────────────────────
    # Pass a slurm-pipeline-shaped config; submit_slurm with dry_run=True
    # returns the generated script as a string instead of shelling sbatch.
    script = sweep.submit_slurm(
        user_script="my_worker.sh",
        config=FakeSlurmConfig(),
        dry_run=True,
    )
    print("\n[2] generated sbatch wrapper (dry run):")
    print("    " + script.replace("\n", "\n    ").rstrip())

    # On a real cluster we'd drop dry_run, sbatch would run, and the runs
    # would land in 'submitted' state with slurm_job_id + slurm_array_task_id
    # tags. We fake that here by stamping the tags ourselves:
    for i, r in enumerate(sweep.runs()):
        cat._store.update_run_tags(r.id, {
            **(r.tags or {}),
            "slurm_job_id":        "999",
            "slurm_array_task_id": str(i),
        })
        cat._store.update_run_status(r.id, RunStatus.submitted)
    print("\n[3] simulated submit_slurm side-effects — runs marked 'submitted'")

    # ── 3. SutraMonitorBridge — terminal-state sync ────────────────────
    # The bridge maps slurm states to Sutra status. RUNNING/PENDING are
    # passed through unchanged; COMPLETED → completed; FAILED/TIMEOUT/
    # CANCELLED/OUT_OF_MEMORY/NODE_FAIL/etc → failed.
    bridge = SutraMonitorBridge(cat, sweep.id, job_id="999",
                                monitor=FakeMonitor())
    print("\n[4] SutraMonitorBridge sync:")
    print("    round 1:", bridge.sync_once())
    print("    all terminal?", bridge.all_terminal())
    print("    round 2:", bridge.sync_once())
    print("    all terminal?", bridge.all_terminal())

    states = Counter(r.status.value for r in cat._store.list_runs(sweep.id))
    print(f"    final status distribution: {dict(states)}")

    # ── 4. marker-file auto-harvest (alternative to the polling bridge) ─
    # For unattended pipelines: skip the bridge, just wait for the marker
    # file slurm-pipeline drops when every task finishes. One stat per poll
    # instead of one squeue per poll.
    marker = Path(tempfile.mktemp(suffix=".marker"))
    # Spawn a background thread that creates the marker after a beat,
    # simulating slurm-pipeline's final teardown step.
    Thread(target=lambda: (time.sleep(0.5), marker.write_text("done"))).start()
    n = wait_and_harvest_on_marker(cat, sweep.id, marker, poll=0.1, timeout=5)
    marker.unlink(missing_ok=True)
    print(f"\n[5] wait_and_harvest_on_marker → harvested {n} run(s)")
    print("    (0 is expected here — these synthetic runs have no extractors)")

    print(f"\nCatalogue at {CAT_PATH}. Useful next steps:")
    print(f"    uv run sutra serve {CAT_PATH}   # browse the sweep")
    shutil.rmtree(  # leave the catalogue around so users can poke at it; uncomment
        CAT_PATH    # the rmtree if you'd rather have a clean slate every run.
    ) if False else None


if __name__ == "__main__":
    main()
