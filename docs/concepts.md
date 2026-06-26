# Concepts

Sutra has six core nouns. Once you grok them the rest of the system is
obvious. This page is the model; everything else (CLI, SDK, web UI) is
just a different way of poking at the same data.

```
Catalogue
├── Sweep ── Observable (declared schema)
│            Run ──────── ObservableValue (recorded data)
│                       │
│                       └── Resource (file artifact)
├── Study (groups sweeps)
└── NamedPlot (saved view)
```

---

## Catalogue

The root container. One directory on disk; one logical "project". Open
or create with:

```python
cat = Catalogue.open("./my_project", name="Turbulence study")
```

A catalogue holds many sweeps, optionally grouped into studies, and any
number of named plots. The on-disk layout:

```
my_project/
└── .sutra/
    ├── catalogue.db        SQLite — sweeps, runs, params, scalar values
    ├── arrays.h5           HDF5 — array_1d/2d/3d observable data
    ├── resources/
    │   └── ab/abcdef…      content-addressed files (SHA-256, first 2 chars = subdir)
    └── code_plots.log      audit log of code_plot script executions
```

You shouldn't reach into `.sutra/` directly — go through the SDK,
HTTP API, or CLI. The SQLite + HDF5 + resource-store split lets each
data shape live where it fits best: small numbers in SQLite, big arrays
in HDF5 (read-fast, slice-friendly), files content-deduplicated.

---

## Sweep

A named parameter scan. Three things define a sweep:

1. **Name** — human label, unique-ish in a catalogue
2. **Parameters** — `{param_name: [values]}`; the grid you're scanning
3. **Observables** — what you're going to record per run (declared up
   front)

```python
sweep = cat.create_sweep(
    name="Re_scan",
    parameters={"Re": [1e4, 1e5, 1e6], "aoa": [0, 5, 10]},
    observables=["result.Cd", "result.Cl"],   # must already be declared
    parameter_descriptions={                  # optional, hover tooltips + LLM search
        "Re":  "Reynolds number, chord-based",
        "aoa": "Angle of attack in degrees",
    },
)
```

A sweep's parameter list is the **declared** grid. Actual runs can use
any param values — the declared list is metadata for the UI (so it knows
the axes) and for `sweep.plan(configs)` (which expands the cartesian
product into pending runs). The descriptions surface as hover tooltips
on the runs-table column headers and are searchable by the LLM
assistant (so an analyst can ask "which sweep varies the angle of
attack?" and find the right sweep without inspecting code).

---

## Observable

A typed, named quantity that runs record. Declared at catalogue or
sweep scope:

```python
cat.declare_observables([
    Observable("result.Cd",       dtype="scalar", unit="-"),
    Observable("result.profile",  dtype="array_1d"),
    Observable("result.field",    dtype="image"),
    Observable("result.timelapse", dtype="image_set"),
    Observable("result.run_movie", dtype="video"),
])
```

Supported dtypes:

| dtype | Stored as | Typical use |
|---|---|---|
| `scalar` | SQLite float | Cd, energy, residual norm |
| `array_1d` | HDF5 dataset | Time series, 1-D profile |
| `array_2d` | HDF5 dataset | Spatial field, snapshot |
| `array_3d` | HDF5 dataset | Volumetric field |
| `image` | PNG bytes in resource store | Single figure / snapshot |
| `image_set` | Multiple PNGs | Filmstrip, scrubber |
| `video` | mp4/webm in resource store | Animations |

**Declare before recording.** Recording a value for an undeclared
observable raises — this catches typos at the source.

Observables can be **catalogue-scoped** (declared via
`cat.declare_observables`, visible to every sweep) or **sweep-scoped**
(declared inline in `create_sweep`). Catalogue-scoped is the default
when you want the same observable across many sweeps.

The `description` field shows up as a hover tooltip on the runs-table
column header and feeds the LLM's text search. Always worth filling in
for production observables — costs nothing at write time, helps every
future reader (human or LLM) understand what the column means.

Observables are **versioned**: redeclaring at a higher version creates
a new row; older versions stay queryable. dtype mismatches at the same
version raise — bump the version explicitly to redefine.

---

## Run

One execution at one parameter point. Use the context manager:

```python
with sweep.run(Re=1e5, aoa=5) as run:
    run.attach_resource("mesh", "/path/to/mesh.stl", resource_type="mesh")
    run.record("result.Cd", 0.023)
    run.record("result.profile", profile_array)
```

Status flows `pending → running → completed` (or `failed` if an
exception propagates). The context-manager exit handles the transition
automatically. Each run has a UUID (`run-…`), captures git SHA + argv +
hostname + installed packages into `provenance`, and tracks
`bookmarked`, `is_stale`, `notes`, and `tags`.

A run can have:
- Many **observable values** (one per declared observable, more if you
  re-record)
- Many **resources** (attached files)
- One **stdout** and one **stderr** resource if you used
  `capture_output=True`

---

## Resource

A file attached to a run. Content-addressed by SHA-256, so attaching
the same mesh to 1000 runs costs the disk of one.

```python
run.attach_resource(
    name="mesh",
    source_path="/path/to/mesh.stl",
    resource_type="surface_mesh",      # arbitrary string label
    mime_type="model/stl",             # auto-detected if omitted
    copy=True,                         # default — copy into the store
)
```

For huge files where copying is wasteful:

```python
run.attach_resource("dataset", "/big/file.h5", copy=False)
```

`copy=False` stores only the absolute path. The file must remain
accessible at that path; Sutra won't move or copy it.

Resources have UUIDs (`resource-…`) and types. Types are
free-form strings (`"trajectory"`, `"mesh"`, `"stdout"`,
`"_observable_image"` for image observables, etc.) — Sutra uses them to
match extractors and visualizers to the right files.

---

## Study

A coordinated grouping of sweeps inside a catalogue. Use studies to
collect related sweeps under one name without duplicating their data.

```python
study = cat.create_study(
    name="Reynolds scaling",
    description="Resolution × Re grid",
    sweeps=[sweep_low_res, sweep_high_res],
)
```

A sweep can belong to zero or more studies. Studies have their own
UUID (`study-…`) and show up in the UI as a side-nav and aggregate
stats panel.

Cross-sweep code_plots can be scoped to a study — the plot sees runs
from every member sweep at render time.

---

## Named plot

A saved plot configuration tied to a UUID (`nplot-…`). Two flavours:

- **`code_plot`** — a matplotlib script that the server runs in a
  sandboxed worker, returning a PNG. Maximum flexibility. Author from
  the UI editor or via `@sweep.plot` in your launch script.
- **Legacy** (`scalar`, `array_overlay`) — declarative configs (pick x,
  y, color, filter) rendered with Plotly client-side. Simpler for "just
  plot X vs Y".

Named plots live independently of any one sweep. They reference data by
`sweep_uuids` (a curated list, or `null` for "all sweeps in the
catalogue"). Re-running the launch script with the same plot name
upserts the source — your Python is the source of truth.

```python
@sweep.plot(name="Cd vs Re")
def _(df, ax):
    sub = df.dropna(subset=["Re", "result.Cd"])
    ax.scatter(sub["Re"], sub["result.Cd"])
    ax.set_xscale("log")
    ax.set_xlabel("Re"); ax.set_ylabel("Cd")
```

---

## Lineage

Sutra tracks edges between artifacts: which run produced which
resource, which resource fed which extractor, which plot read which
run. The graph powers:

- "Show me everything downstream of this resource"
- Stale propagation: marking a run stale flags its descendants
- The lineage view in the UI

You don't manage edges manually — `record()`, `attach_resource()`,
and `harvest()` populate them as a side effect.

---

## Staleness

Any artifact (run, resource, observable value, named plot) can be
marked stale. Staleness propagates **downstream** via lineage edges:
mark a resource stale and every observable value extracted from it,
plus every plot built from those values, gets flagged too.

Use cases:
- "I noticed the mesh had a bug" — mark the mesh resource stale, the
  flag rolls through to derived observables.
- "These runs used the wrong git SHA" — mark them stale; the UI shows
  them with the `stale` badge.

Marking stale doesn't delete; it's an advisory flag. Re-run /
re-harvest to clear.

---

## URLs are the view

Every page's interactive state — sort, filter, column visibility,
visual-comparison axes, scrubber frame, study scope, comparison ghost
— lives in the URL. Copy a URL, send it to a colleague, and they see
your exact view. Refresh the page, you get the same view back. Hit
back/forward, you walk view history rather than navigation history.

What's encoded per page:

| Route | Search params |
|---|---|
| `/` (home) | `q`, `filter` (all / stale / running / failed / completed), `view` (flat / grouped), `sortCol`, `sortDir`, `study`, `density`, `hide` |
| `/sweeps/$uuid` | `density`, `hide`, `arrHide`, `arrColor`, `arrLog`, `vizObs`, `vizRow`, `vizCol`, `vizSlices`, `vizFrame` |
| `/runs/$uuid` | `sortBy`, `sortDesc`, `filter` (these walk prev/next through the sweep's current sort) |
| `/resources` | `sweep`, `study`, `type`, `q`, `density`, `hide` |
| `/plots/$id` | `ghost` (JSON-encoded comparison overlay) |

Every schema is hand-validated in `router.tsx` — unparseable values
fall back to defaults instead of throwing, so a URL with garbage in
one field still loads.

Two implications worth keeping in mind:

- **Sharing is free**: "the sweep page sorted by `result.Cd` desc with
  Re hidden" is one URL — paste it into chat, no screenshot needed.
- **The LLM assistant edits the URL**: `set_filter` and `select_runs`
  tools update these params via dispatched events. The change shows
  up in the URL bar and is undoable via browser back.

---

## Where to go from here

- **CLI reference**: [`docs/cli.md`](cli.md)
- **Recipes**: [`docs/cookbook.md`](cookbook.md)
- **Tutorial**: `tutorial/01_basics.py` … `08_sdk_plots.py`
- **SDK reference**: `uv run sutra docs` → `docs/api/index.html`
