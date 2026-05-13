# sutra

Research catalogue and parameter sweep management for computational experiments.

Sutra tracks runs, records observables (scalars and arrays), stores output artifacts,
and provides a live web UI for browsing, comparing, and plotting results as experiments run.

---

## Installation

```bash
# from the project root
uv sync
```

---

## Concepts

| Concept | What it is |
|---|---|
| **Catalogue** | Root directory; holds all sweeps and their data |
| **Sweep** | A named study over a parameter grid; declares observables up front |
| **Observable** | A named, typed quantity tracked across every run (`scalar`, `array_1d`, `array_2d`, `array_3d`) |
| **Run** | One execution at a specific parameter point; records observable values and resources |
| **Resource** | A file artifact attached to a run (mesh, input deck, output file); deduplicated by SHA-256 |
| **Named plot** | A saved plot configuration that can reference data from multiple sweeps or run sets |

---

## Quick start

```python
from sutra import Catalogue, Observable

cat = Catalogue.open("./my_project", name="My study")

sweep = cat.create_sweep(
    name="Re_sweep",
    parameters={"Re": [1e4, 1e5, 1e6]},
    observables=[
        Observable("result.Cd", dtype="scalar", unit="-"),
        Observable("result.convergence", dtype="array_1d", unit="residual"),
    ],
)

import numpy as np
for Re in [1e4, 1e5, 1e6]:
    with sweep.run(Re=Re) as run:
        run.record("result.Cd", 1.328 / Re**0.5)
        run.record("result.convergence", np.geomspace(1.0, 1e-5, 60))
```

See [`examples/`](examples/) for runnable scripts.

---

## Execution patterns

### 1. Synchronous — `sweep.run()`

Runs execute inside a context manager. Status is set to `running` on enter
and `completed` on exit (or `failed` if an exception propagates).

```python
with sweep.run(Re=1e5, aoa=5) as run:
    run.attach_resource("mesh", "/path/to/mesh.stl", resource_type="surface_mesh")
    run.record("setup.mesh_quality", 0.97)
    # ... call solver ...
    run.record("result.Cd", 0.023)
```

### 2. Batch / harvest — `sweep.plan()` + `sweep.harvest()`

Use this when the solver runs **outside Python** — a compiled binary or MPI
job.  The core idea is to separate three things that happen at different times:

1. **Plan** — create run records up front, so the UI shows the full grid immediately
2. **Execute** — each job runs the solver and attaches its output file to its run record
3. **Harvest** — after all jobs finish, parse the output files to populate observables

```python
# ── Step 1: declare what to extract, then plan the runs ──────────────────────
sweep.add_extractor("result.Cd", "solver_output", lambda p: parse_Cd(p))
# ^ "when you see a resource named 'solver_output', call this function on it"

runs = sweep.plan([{"Re": 1e4}, {"Re": 1e5}, {"Re": 1e6}])
# ^ writes pending Run records to the DB; does not run anything

# ── Step 2: execute each run and attach its output file ──────────────────────
# Option A — Python drives a subprocess, then attaches the result
for run in runs:
    subprocess.run(["./solver", f"--Re={run.parameters['Re']}",
                    "--output=out.dat"], check=True)
    with Run.resume("./my_project", run.id) as r:
        r.attach_resource("solver_output", "out.dat")
    # context-manager exit sets status → completed (or failed on exception)

# Option B — Slurm: each array task attaches its own output
# (use `sutra submit` to generate the wrapper; see Slurm section in CLI)

# ── Step 3: extract observables from the attached files ──────────────────────
sweep.harvest()
# ^ calls your extractor function on every completed run that has 'solver_output'
#   and stores the return value as result.Cd
```

`harvest()` only processes runs that do not already have values for the
observable, so it is safe to run repeatedly as jobs finish.  Pass
`force=True` to re-extract everything.

---

## Recording

### Scalars

```python
run.record("result.Cd", 0.023)      # float
run.record("setup.cell_count", 5000) # int, stored as float
```

### Arrays

```python
run.record("result.convergence", np.array([...]))   # array_1d
run.record("result.pressure",    pressure_2d_array)  # array_2d
```

Arrays are stored in a per-catalogue HDF5 file (`arrays.h5`).

### Resources

```python
run.attach_resource(
    name="mesh",
    source_path="/path/to/mesh.stl",
    resource_type="surface_mesh",  # arbitrary string label
    mime_type="model/stl",
    copy=True,   # default: copy into content store (deduplicated)
)
run.attach_resource("large_field", "/data/field.bin", copy=False)  # reference only
```

Files are stored by SHA-256 hash; attaching the same file across multiple runs
costs zero extra disk space.

### Provenance

```python
run.record_command("solver --Re 1e5 --mesh mesh.stl")
```

Commands are stored in a JSON provenance record alongside git commit info
(captured automatically when inside a git repository).

---

## Run metadata

Run-level notes and tags can be set from Python or edited in the web UI.

```python
# via store directly
cat._store.update_run_notes(run.id, "outlier — mesh singularity at leading edge")
cat._store.update_run_tags(run.id, {"mesh": "fine", "solver": "v2.3"})
```

Tags format in the web UI: `key=val, key2=val2`.

---

## Web UI

```bash
uv run sutra serve ./my_project          # default port 8000
uv run sutra serve ./my_project --port 9000
```

Or from Python:

```python
import uvicorn
from sutra.api.app import create_app
uvicorn.run(create_app("./my_project"), host="127.0.0.1", port=8000)
```

### Runs table

- Filter columns by value (floating filter row); number columns default to range filter
- Toggle **Bookmarks** to show only bookmarked runs
- Toggle **Notes** to show only runs with notes
- Toggle **Selected** to show only the rows currently selected
- Multi-select with click / Shift+click / Cmd+click
- **⊞ Columns** to choose which columns are visible

### Plots

Each sweep has a plot canvas (scatter, heatmap, dual-Y, subplots). Plots can be
pinned as **Named plots** — first-class objects that persist independently of any
sweep and can draw from multiple sweeps or explicit run sets.

Named plots are accessible at `/plots` (index) and `/plots/<uuid>` (detail with
full controls). Changes to controls auto-save.

---

## Observable dtypes

| dtype | Storage | Typical use |
|---|---|---|
| `scalar` | SQLite float column | Cd, Cl, residual norm, timing |
| `array_1d` | HDF5 dataset | Convergence history, 1-D profile |
| `array_2d` | HDF5 dataset | Surface field, 2-D slice |
| `array_3d` | HDF5 dataset | Volumetric field |

---

## On-disk layout

```
./my_project/
└── .sutra/
    ├── catalogue.db        SQLite — metadata, parameters, scalar values
    ├── arrays.h5           HDF5 — all array observables
    └── resources/
        ├── ab/abcdef...    content-addressed files (first 2 chars = subdir)
        └── ...
```

---

## SDK reference

### `Catalogue`

```python
Catalogue.open(path, name=None)          # open or create
cat.create_sweep(name, parameters, observables, description=None, tags=None)
cat.get_sweep(sweep_id)
cat.list_sweeps()
cat.delete_run(run_id)
cat.delete_sweep(sweep_id)
cat.delete_resource(resource_id)
```

### `Sweep`

```python
sweep.run(**parameters)                  # context manager → Run
sweep.plan(configs)                      # list[dict] → list[Run] (all pending)
sweep.add_extractor(observable, resource, fn)
sweep.harvest(force=False)               # run extractors → int (count)
```

### `Run`

```python
run.id, run.uuid, run.parameters
run.record(observable_name, value)
run.attach_resource(name, source_path, resource_type, mime_type, metadata, copy)
run.record_command(cmd)
run.extract_observables()
Run.resume(catalogue_path, run_id)       # classmethod, context manager
Run.resume_from_env()                    # reads SUTRA_CATALOGUE_PATH and SUTRA_RUN_ID
```

### `Observable`

```python
Observable(name, dtype="scalar", unit=None, description=None, stage="result")
```

### `ExtractorDef`

```python
ExtractorDef(observable, resource_name, fn)  # fn: Path -> scalar | np.ndarray
```

---

## Examples

| File | What it shows |
|---|---|
| [`examples/01_quickstart.py`](examples/01_quickstart.py) | Open a catalogue, one sweep, one run, read back results |
| [`examples/02_parameter_sweep.py`](examples/02_parameter_sweep.py) | Full 2-D parameter grid, multiple observables, resource attachment |
| [`examples/03_batch_harvest.py`](examples/03_batch_harvest.py) | plan / external execution / harvest; Slurm dry-run |
| [`examples/04_parallel_harvest.py`](examples/04_parallel_harvest.py) | `harvest(workers=N)` — parallel extractor execution with timing comparison |
| [`examples/05_cli_wrapper.py`](examples/05_cli_wrapper.py) | Wrap any external script with `sutra run`; Coverage tab heatmap; bulk-action panel |
| [`examples/06_capture_output.py`](examples/06_capture_output.py) | `capture_output=True` — mirror and store stdout/stderr automatically |
| [`demo.py`](demo.py) | Comprehensive demo that populates the UI with three sweeps |

```bash
uv run python examples/01_quickstart.py
uv run python examples/02_parameter_sweep.py --serve
uv run python examples/03_batch_harvest.py --serve
uv run python examples/04_parallel_harvest.py
uv run python examples/05_cli_wrapper.py --serve
uv run python examples/06_capture_output.py --serve
uv run python demo.py --reset            # full demo + open browser
```

---

## Web UI — additional features

### Compare page (`/compare`)

Select runs across **multiple sweeps** to overlay them on a single plot. Each
row in the run selector shows the sweep name, run UUID, parameters, and any
scalar observables. Useful for comparing a production run against a sweep or
mixing results from different parameter studies.

### Named plots (`/plots`)

Named plots are reusable, auto-saving plot configurations. Once saved, they:

- Live at a stable URL (`/plots/<uuid>`) independent of any sweep
- Can draw data from multiple sweeps or explicit run lists
- Appear in the AI assistant's tool inventory so the LLM can describe them

Create a named plot from the sweep detail page (pin icon in the plot panel),
then edit it further at `/plots/<uuid>`.

### Derived variables (user-defined columns)

In the sweep detail page, open **Variables** to define expressions evaluated
over the runs table:

```
efficiency = result.Cd / result.Cl
reynolds_sqrt = Re ** 0.5
```

Expressions use [pandas `eval` syntax](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.eval.html).
Derived columns appear in the plot axis selectors, filters, and the AI
assistant's `query_runs` tool.

---

## LLM assistant

The web UI includes a chat assistant that queries your catalogue using tools.
It never invents values — every number it reports comes verbatim from a tool
result.

### Setup with Ollama (local, free)

```bash
# Install Ollama: https://ollama.com/download
ollama pull qwen2.5:3b        # fast, ~2 GB, works for simple queries
ollama pull qwen2.5:14b       # more reliable tool use, ~9 GB
ollama pull qwen2.5:32b       # best local option for complex queries
ollama serve                  # must be running before you start sutra serve
```

No configuration needed — Sutra connects to `http://localhost:11434/v1` by
default.

### Setup with a remote or cloud model

Set environment variables before starting the server:

```bash
export SUTRA_LLM_BASE_URL="https://api.openai.com/v1"
export SUTRA_LLM_MODEL="gpt-4o"
export SUTRA_LLM_API_KEY="sk-..."
uv run sutra serve ./my_project
```

Or write a config file at `.sutra/llm.json` in your catalogue root:

```json
{
  "base_url":    "https://api.openai.com/v1",
  "model":       "gpt-4o",
  "temperature": 0.0,
  "max_tokens":  512,
  "num_ctx":     2048
}
```

`num_ctx` is Ollama-specific (context window size); it is ignored by
OpenAI-compatible endpoints.

### Model recommendations

| Model | Quality | Notes |
|---|---|---|
| `qwen2.5:3b` | Basic | Default; fast; hallucinations on complex queries |
| `qwen2.5:14b` | Good | Reliable tool use; fits in ~16 GB VRAM |
| `qwen2.5:32b` | Very good | Best local tradeoff; needs ~24 GB VRAM |
| `gpt-4o` | Excellent | Via OpenAI API; best for complex multi-step queries |
| `claude-opus-4-7` | Excellent | Via Anthropic API (OpenAI-compat endpoint) |

The assistant always calls at least one tool before answering, so it cannot
fabricate data even on a small model.  Larger models improve query
interpretation but do not change the factual grounding.

### What the assistant can do

- List sweeps and describe their observables
- Query runs with filters (`Re > 1e5`), sorting (highest/lowest), and limits
- Look up scalar values for a specific run
- Read the log of a failed run
- List and describe named plots
- Apply user-defined derived variables in queries

---

## Best practices

**Name observables with dot notation.** Use a stage prefix
(`setup.`, `result.`, `diagnostic.`) so plots and the assistant can group
related quantities. Example: `result.drag_coefficient`, `setup.mesh_cells`.

**Declare all observables before running.** `create_sweep` registers the
observable schema; recording a value for an undeclared observable will raise
an error.

**Use `copy=False` for very large files.** By default `attach_resource`
copies the file into the content store. Pass `copy=False` to store only a
reference (absolute path). The file must remain accessible.

**Use `sweep.plan()` + `sweep.harvest()` for batch jobs.** Inline recording
(`run.record()`) is fine for short Python runs, but for external solvers the
plan → submit → harvest pattern keeps your Python code decoupled from the
solver.

**Keep extractors in a versioned Python file.** Extractor functions are not
stored in the catalogue — only the resource files are. Version-control your
`extractors.py` alongside your run scripts so you can re-harvest with
updated parsing logic.

**One catalogue per project, multiple sweeps.** All sweeps in a catalogue
share the same HDF5 file and resource store. Keeping a project in one
catalogue lets you use the Compare page across sweeps.

**Tag runs at submission time.** Node names, git SHAs, and job IDs are useful
to tag at submission so you can correlate catalogue records with HPC logs later.
`run.tags` accepts arbitrary key/value strings.

**Use named plots for recurring views.** If you always look at the same
observable vs. the same parameter, save it as a named plot. It loads
instantly and is accessible to the LLM assistant.

---

## CLI

```
sutra init     CATALOGUE_PATH                   create a new catalogue
sutra serve    CATALOGUE_PATH                   start web UI (--host, --port, --reload)
sutra ls       CATALOGUE_PATH                   list sweeps + run counts
sutra runs     CATALOGUE_PATH SWEEP_ID          list runs for a sweep
sutra status   CATALOGUE_PATH                   run status breakdown (--sweep, --slurm)
sutra watch    CATALOGUE_PATH                   live-poll status (--sweep, --interval)
sutra show     CATALOGUE_PATH RUN_ID            full run detail (params, scalars, arrays, resources)
sutra export   CATALOGUE_PATH SWEEP_ID          scalar pivot table → CSV/JSON (-o FILE, --status)

sutra mark     CATALOGUE_PATH RUN_ID STATUS     set run status (running|completed|failed|pending)
sutra record   CATALOGUE_PATH RUN_ID FILE       attach output file, mark completed (--no-complete)
sutra harvest  CATALOGUE_PATH SWEEP_ID          run extractors (--extractors FILE, --force)
sutra note     CATALOGUE_PATH RUN_ID TEXT       set free-text note
sutra tag      CATALOGUE_PATH RUN_ID KEY=VAL …  set tags, merges by default (--replace)

sutra submit   CATALOGUE_PATH SWEEP_ID --script SCRIPT   generate + submit Slurm array (--show for dry-run)

```

---

## Tests

```bash
uv run pytest                    # all tests
uv run pytest tests/test_sdk.py  # SDK-level
uv run pytest tests/test_store.py -v
```
