# Cookbook

Practical recipes for things you'll actually do. Skim the table of
contents; jump to the one that matches your problem.

- [Wrap an external solver](#wrap-an-external-solver)
- [Capture stdout / stderr](#capture-stdout--stderr)
- [Record arrays and images](#record-arrays-and-images)
- [Attach large files without copying](#attach-large-files-without-copying)
- [Batch with `plan()` + `harvest()`](#batch-with-plan--harvest)
- [Submit to Slurm](#submit-to-slurm)
- [Extractors and visualizers](#extractors-and-visualizers)
- [Plots from the launch script](#plots-from-the-launch-script)
- [Per-run code plots → image observable](#per-run-code-plots--image-observable)
- [Studies for cross-sweep dashboards](#studies-for-cross-sweep-dashboards)
- [Bypass the dirty-git check](#bypass-the-dirty-git-check)
- [LLM assistant setup](#llm-assistant-setup)
- [Re-harvesting after a parser bugfix](#re-harvesting-after-a-parser-bugfix)
- [Mark runs stale](#mark-runs-stale)

---

## Wrap an external solver

Your solver is a compiled binary. You want Sutra to track each
invocation and pull scalars out of the output.

```python
import subprocess
from sutra import Catalogue, Observable

cat = Catalogue.open("./project")
cat.declare_observables([
    Observable("result.Cd", dtype="scalar"),
    Observable("result.profile", dtype="array_1d"),
])
sweep = cat.create_sweep(
    name="re_scan",
    parameters={"Re": [1e4, 1e5, 1e6]},
    observables=["result.Cd", "result.profile"],
)

for Re in [1e4, 1e5, 1e6]:
    with sweep.run(Re=Re) as run:
        subprocess.run(["./solver", f"--Re={Re}", "--out=out.dat"], check=True)
        run.attach_resource("solver_output", "out.dat",
                            resource_type="trajectory")
        # extract inline if you want, or use harvest() later
```

For "extract inline" vs "extract later", see
[Batch with plan + harvest](#batch-with-plan--harvest).

---

## Capture stdout / stderr

```python
with sweep.run(Re=1e5, capture_output=True) as run:
    print("starting")               # mirrored to terminal + stored
    subprocess.run(["./solver"], check=True)
```

After exit, two resources land on the run: `stdout` and `stderr`. View
them on the run detail page or via the LLM (`read_run_log` tool,
`grep_run_logs` across all runs).

---

## Record arrays and images

```python
import numpy as np
from PIL import Image

with sweep.run(Re=1e5) as run:
    run.record("result.profile", np.arange(100, dtype=float))
    run.record("result.field",   np.random.randn(64, 64))
    run.record("result.snapshot", Image.open("plot.png"))
    run.record("result.snapshot", np.zeros((128, 128, 3), dtype=np.uint8))
    run.record("result.snapshot", b"\x89PNG\r\n\x1a\n...")
    run.record("result.timelapse", [
        (frame_0, "t=0"),
        (frame_1, "t=1"),
        # bare images without labels also OK
    ])
```

Arrays land in `arrays.h5`. Images get encoded to PNG and dedup'd in the
resource store. Image-sets become multi-frame scrubbers in the UI.

---

## Attach large files without copying

```python
run.attach_resource("dataset", "/huge/file.h5", copy=False)
```

Stores the absolute path only. The file must stay accessible — moving
it later breaks the reference. Use when copying would waste disk; the
file is on a shared filesystem or read-only mount.

---

## Batch with `plan()` + `harvest()`

Use this when the solver runs **outside Python** — a Slurm array, an
MPI job, or any case where you want to commit to a grid before any of
it executes.

```python
# 1. Register extractors so harvest knows what to pull
sweep.add_extractor("result.Cd", "trajectory",
                    lambda p: parse_Cd(p))

# 2. Plan: write pending Run records for every config
configs = [{"Re": 1e4}, {"Re": 1e5}, {"Re": 1e6}]
runs = sweep.plan(configs)        # all pending; UI shows the full grid

# 3. Execute (outside Python or in another process)
# Each job:
#   resume the run, attach its output, exit cleanly
from sutra import Run
for run in runs:
    subprocess.run(["./solver", f"--Re={run.parameters['Re']}",
                    "--out=out.dat"], check=True)
    with Run.resume("./project", run.id) as r:
        r.attach_resource("solver_output", "out.dat",
                          resource_type="trajectory")

# 4. Harvest: extractors run on every completed run that hasn't been
#    harvested yet. Safe to call repeatedly as jobs finish.
sweep.harvest()
```

`harvest()` is idempotent (skips already-extracted observables) and
parallelizable (`workers=N`).

See `tutorial/04_plan_harvest.py` for the full walkthrough.

---

## Submit to Slurm

`sutra submit` generates a wrapper that exports `SUTRA_RUN_ID` +
`SUTRA_CATALOGUE_PATH` for each array task, then execs your worker
script:

```bash
sutra submit ./project 1 --script worker.sh         # actually submits
sutra submit ./project 1 --script worker.sh --show  # dry-run
```

Your worker reads the env vars:

```bash
#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --time=01:00:00

# inside the wrapper:
python -c "
from sutra import Run
with Run.resume_from_env() as run:
    # do stuff using run.parameters, run.attach_resource, etc.
    ...
"
```

After jobs finish, run `sutra harvest ./project 1 --extractors
extractors.py` (or call `sweep.harvest()` from Python) to populate
observables from the attached output files.

For a richer wrapper that integrates with slurm-pipeline, see
`tutorial/07_slurm_pipeline.py`.

---

## Extractors and visualizers

Pull observables out of attached resource files. Two flavours, same
shape:

```python
@sweep.extractor(observable="result.Cd", resource="trajectory")
def final_Cd(path):
    import h5py
    with h5py.File(path) as f:
        return float(f["Cd"][-1])

@sweep.visualizer(observable="result.attractor", resource="trajectory")
def attractor_png(path):
    # any of: PIL.Image, ndarray (H×W or H×W×3), Path, bytes
    import h5py, matplotlib.pyplot as plt, io
    with h5py.File(path) as f:
        xs, ys = f["x"][:], f["y"][:]
    fig, ax = plt.subplots(figsize=(4, 4), dpi=120)
    ax.plot(xs, ys, lw=0.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
```

Both run during `sweep.harvest()`. Decorators are sugar over
`add_extractor` / `add_visualizer` — they capture the function by
reference (no source-string magic).

---

## Plots from the launch script

Three shapes, same target schema:

```python
# imperative — source as a string
sweep.add_plot(name="Cd vs Re", source="""
    sub = df.dropna(subset=["Re", "result.Cd"])
    ax.scatter(sub["Re"], sub["result.Cd"])
    ax.set_xscale("log"); ax.set_xlabel("Re"); ax.set_ylabel("Cd")
""")

# decorator — function body becomes the source
@sweep.plot(name="profile peak", scope="sweep")
def _(df, ax, load_array):
    peaks = [load_array("result.profile")[i].max()
             for i in range(len(df))]
    ax.scatter(df["Re"], peaks)

# bare decorator — function name is the plot name
@cat.plot
def run_counts(df, ax):
    ax.barh(df["sweep_name"].value_counts().index,
            df["sweep_name"].value_counts().values)
```

Upsert key is `(catalogue, name)` — re-running the script updates the
source. The UI editor opens the same row; whichever wrote last wins.

Available ambient names in the script body: `df` (run table),
`ax`, `fig`, `plt`, `np`, `pd`, `sns`, `load_array(name)` and (in
per_run scope) `row`.

---

## Per-run code plots → image observable

A `scope="per_run"` code_plot renders once per run instead of once per
sweep. Use the "Promote" button in the editor to attach the rendered
PNGs as a real image observable on the sweep — they then appear in run
detail pages, visual-comparison grids, etc.

```python
@sweep.plot(name="trajectory_thumb", scope="per_run")
def _(df, ax, load_array, row):
    xs = load_array("result.x_trace")[0]
    ys = load_array("result.y_trace")[0]
    ax.plot(xs, ys, lw=0.4)
    ax.set_title(f"Re={row.Re}")
```

Render in the UI, then click **Promote** to bake the renders as
`result.trajectory_thumb` (image observable, sweep-scoped).

---

## Studies for cross-sweep dashboards

```python
study = cat.create_study(
    name="Reynolds scaling",
    sweeps=[sweep_low_res, sweep_high_res],
)

@study.plot(name="Cd vs Re by resolution")
def _(df, ax):
    for name, group in df.groupby("sweep_name"):
        ax.scatter(group["Re"], group["result.Cd"],
                   label=name, alpha=0.7)
    ax.set_xscale("log"); ax.legend()
```

Study-scoped plots capture sweep_uuids at registration time. Add a
sweep to the study later → re-run the launch script to refresh.
Catalogue-wide plots (`@cat.plot`) leave sweep_uuids null and pick up
new sweeps automatically.

---

## Bypass the dirty-git check

By default Sutra refuses to record runs when the working tree has
uncommitted changes — the git SHA goes into provenance and a "dirty"
SHA is meaningless. Three escape hatches:

```python
with sweep.run(Re=1e5, allow_dirty=True) as run:    # per-call
    ...
```

```bash
export SUTRA_ALLOW_DIRTY=1          # for one shell / one CI job
uv run python launch.py
```

The dirty check is scoped to the **catalogue path's repo**, not your
shell's CWD. Running tutorials from inside the sutra checkout doesn't
trip on sutra's own working tree.

---

## LLM assistant setup

Default: Ollama on `http://localhost:11434/v1`. Install Ollama, run
`ollama pull qwen2.5:14b && ollama serve`, then start sutra serve.
No config needed.

For OpenAI / Anthropic / OpenRouter, set env vars (or drop a `.env`
in your catalogue root or `$HOME`):

```bash
export SUTRA_LLM_PROVIDER=openai
export SUTRA_LLM_API_KEY="sk-..."
export SUTRA_LLM_MODEL="gpt-4o"
```

Providers `openai`, `anthropic`, `openrouter`, `ollama` preset the
right `base_url`. Override with `SUTRA_LLM_BASE_URL=…` for any
OpenAI-compatible endpoint.

A per-catalogue config file `.sutra/llm.json` also works:

```json
{
  "provider":    "anthropic",
  "model":       "claude-opus-4-7",
  "api_key":     "sk-...",
  "temperature": 0.0
}
```

Env vars beat the config file.

---

## Re-harvesting after a parser bugfix

You shipped runs, then noticed your extractor had a bug. Fix the
extractor and re-run with `force=True`:

```python
sweep.add_extractor("result.Cd", "trajectory", parse_Cd_v2)
sweep.harvest(force=True)
```

Or via CLI:

```bash
sutra harvest ./project 1 --extractors extractors.py --force
```

`force=True` re-extracts every completed run regardless of whether the
observable was already populated. Without `force`, harvest skips runs
that already have a value.

---

## Mark runs stale

You realized a sub-population of runs used the wrong inputs:

```python
from sutra.core.models import ArtifactKind
for run in bad_runs:
    cat._store.mark_stale(ArtifactKind.run, run.id, True)
```

Or via the LLM tool:

```
mark this run stale
```

Staleness propagates downstream — observables extracted from a stale
resource get the flag, plots reading those values get the flag, etc.
Re-run / re-harvest to clear.
