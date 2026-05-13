"""
Slurm integration helpers.

Sutra is responsible for:
  - mapping array task indices to run IDs (SUTRA_RUN_ID env var)
  - recording the job ID in run provenance / tags
  - querying squeue for live task states (sutra status --slurm)

Resource allocation (#SBATCH --partition / --time / --mem) belongs in the
user's own worker script, not in Sutra.  Pass extra directives via sbatch
flags when submitting:

    sbatch --partition=gpu --time=4:00:00 .sutra/slurm/wrapper.sh
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def generate_array_script(
    run_ids: list[int],
    catalogue_path: Path,
    user_script: str | Path,
) -> str:
    """Return a bash script that maps Slurm array task indices to Sutra run IDs.

    The generated script exports SUTRA_RUN_ID and SUTRA_CATALOGUE_PATH, then
    execs the user's worker script.  All #SBATCH resource directives
    (--partition, --time, --mem-per-cpu, etc.) should live in the user script
    or be passed as sbatch command-line flags.
    """
    n = len(run_ids)
    lines = [
        "#!/bin/bash",
        f"#SBATCH --job-name=sutra",
        f"#SBATCH --array=0-{n - 1}",
        "",
        "# ── Sutra run-ID mapping ──────────────────────────────────────────────",
        "declare -A __SUTRA_IDS",
    ]
    for i, rid in enumerate(run_ids):
        lines.append(f'__SUTRA_IDS[{i}]="{rid}"')

    lines += [
        "",
        'export SUTRA_RUN_ID="${__SUTRA_IDS[$SLURM_ARRAY_TASK_ID]}"',
        f'export SUTRA_CATALOGUE_PATH="{catalogue_path.resolve()}"',
        "",
        f'exec bash "{Path(user_script).resolve()}"',
    ]
    return "\n".join(lines) + "\n"


def submit(script_path: Path) -> str:
    """Submit *script_path* via sbatch and return the job ID string."""
    result = subprocess.run(
        ["sbatch", "--parsable", str(script_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip().split(";")[0]


def query_job_status(job_id: str) -> dict[str, str]:
    """Return {task_id: state} for every task in *job_id* via squeue.

    Returns an empty dict if the job is not found (e.g. already completed and
    purged from the scheduler's memory).
    """
    try:
        result = subprocess.run(
            [
                "squeue",
                "--job", job_id,
                "--format=%i %t",
                "--noheader",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError:
        return {}

    states: dict[str, str] = {}
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2:
            task, state = parts
            # strip the job-id prefix from array task notation (12345_0 → 0)
            task_idx = task.split("_")[-1] if "_" in task else task
            states[task_idx] = state
    return states
