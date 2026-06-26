# Sutra

Sutra, as in *essence*.

Wrap your simulation in Sutra and you get:

- a database of every run you ever did, with the params, scalars, arrays,
  and output files attached
- a live web UI to browse, sort, filter, plot, and compare runs across
  sweeps
- a Python SDK for the simulation side and a chat assistant for the
  analysis side

If you've ever written `for re in [1e4, 1e5, 1e6]: solve(re)` and then
spent an hour figuring out which CSV in `~/scratch/` had which result —
Sutra is for that.

Sutra is aimed at maximizing **delight** in the process of data-crunching post-simulation.

---

## Install

In your research project's venv:

```bash
# uv (recommended)
uv add git+https://github.com/shreyaswaghe/sutra

# pip
pip install git+https://github.com/shreyaswaghe/sutra.git
```

You get the `sutra` CLI on your PATH and `from sutra import Catalogue,
Observable` in Python. Nothing assumes a particular working directory
— `Catalogue.open(path)` accepts any absolute or relative path.

---

## Run the demo in 30 seconds

```bash
sutra demo                               # 5 example sims into ./sutra_demo + opens the UI
```

Then open <http://localhost:8000>. Five sweeps land in your browser
covering scalars, time-series, image filmstrips, networks, and chaos.
Poke around — every sweep / run / plot / resource is clickable.

Flags: `--path` to put the catalogue elsewhere, `--reset` to repopulate
from scratch, `--only heat,sir` to pick a subset, `--full` for the
slower-but-richer parameter grids (~10 min instead of 30 s).

---

## Hacking on Sutra itself

```bash
git clone https://github.com/shreyaswaghe/sutra.git && cd sutra
uv sync                                  # dev install, tests + pdoc available
uv run pytest                            # 459 tests, ~30s
```

---

## Your first sweep

Once the demo makes sense, swap in your own simulation. The minimum is
this:

```python
from sutra import Catalogue, Observable

cat = Catalogue.open("./my_project")
cat.declare_observables([
    Observable("result.energy", dtype="scalar"),
    Observable("result.trace",  dtype="array_1d"),
])

sweep = cat.create_sweep(
    name="alpha_scan",
    parameters={"alpha": [0.1, 0.5, 1.0], "seed": [1, 2, 3]},
    observables=["result.energy", "result.trace"],
)

for alpha in (0.1, 0.5, 1.0):
    for seed in (1, 2, 3):
        with sweep.run(alpha=alpha, seed=seed) as run:
            energy, trace = my_simulator(alpha, seed)   # your code
            run.record("result.energy", energy)
            run.record("result.trace",  trace)
```

Then:

```bash
uv run sutra serve ./my_project
```

That's the full loop: declare → sweep → record → serve.

---

## Pin a plot from the launch script

Don't want to redraw the same plot every time? Register it once in Python
and it's there in the UI:

```python
@sweep.plot(name="energy vs alpha")
def _(df, ax):
    ax.scatter(df["alpha"], df["result.energy"])
    ax.set_xlabel("α"); ax.set_ylabel("energy")
```

The function body becomes a matplotlib script that the server re-renders
whenever new runs land. Same shape works on `cat` (catalogue-wide) and
`study` (cross-sweep).

`@sweep.extractor` and `@sweep.visualizer` work the same way for pulling
scalars / images out of attached resource files.

---

## What you get in the UI

- **Sweeps page** (`/`) — every sweep, with run counts, stale markers,
  ★ bookmarks. Right-click → "Open plots…" jumps straight to a sweep's
  plots.
- **Sweep detail** — runs table (virtualized so 1000+ rows stay snappy),
  array overlays, per-param visual grids.
- **Run detail** — every value the run recorded, attached files,
  upstream lineage. Prev/next walks the sweep in whatever order you left
  it sorted.
- **Plots** (`/plots`) — saved plots in one place. Edit code_plot scripts
  in-browser with full Python autocomplete (jedi-backed, schema-aware).
- **Assistant** (⌘J) — chat panel that calls real tools against your
  catalogue. Use `@<thing>` to mention sweeps / runs / plots /
  resources by name; it resolves to UUIDs and reads the data.

Every page's state — sort, filter, column visibility, visual-grid axes
— lives in the URL. Copy the URL, send it to a colleague, they see
your exact view. The assistant edits these params too, so its
suggestions are undoable via browser back. See
[`docs/concepts.md#urls-are-the-view`](docs/concepts.md#urls-are-the-view)
for the full schema per page.

### Keyboard

| Key | Action |
|---|---|
| `⌘ K` | Quick jump (sweep, run, plot, resource) |
| `⌘ J` | Toggle assistant |
| `⌘ B` | Toggle left navigation |
| `?`   | Show all shortcuts |
| `Esc` | Close any overlay |
| `Tab` (in code editor) | Autocomplete / accept / indent |

---

## Walking deeper

Sutra has more surface than this README. The path forward, in order:

1. **[`docs/concepts.md`](docs/concepts.md)** — the data model. Six
   nouns (Catalogue, Sweep, Observable, Run, Resource, Study); once
   they click everything else is obvious.
2. **[`docs/cookbook.md`](docs/cookbook.md)** — practical recipes:
   wrapping external solvers, capturing stdout, Slurm pipelines,
   extractors, plots from Python, LLM setup, mark-stale workflows.
3. **`tutorial/01_basics.py` → `08_sdk_plots.py`** — eight self-contained
   scripts, each covering one feature. Run them top to bottom; each
   creates its own catalogue under `tutorial_catalogues/`.
4. **`examples/`** — the five physics sims from the demo, as real
   working code. Use these as templates when wrapping your own
   simulator.
5. **[`docs/cli.md`](docs/cli.md)** — every CLI command with examples,
   plus the environment-variable reference.
6. **API reference** — `uv run sutra docs` builds pdoc HTML into
   `docs/api/`. Visit `/docs/api/` in the running web app.

---

## Common patterns

**Heavy solver running outside Python?** Use `sweep.plan()` +
`sweep.harvest()` — plan creates pending Run rows up front so the UI
shows the full grid; each Slurm job attaches its output file; harvest
extracts observables when files land. See `tutorial/04_plan_harvest.py`.

**Want to track changes across runs?** Sutra stamps each run's git SHA
into provenance. A dirty working tree refuses runs unless you pass
`allow_dirty=True` or set `SUTRA_ALLOW_DIRTY=1` — this is intentional
and matches how scientific reproducibility actually works. Commit
before sweeping.

**Got a resource file (mesh, network, params.json)?** Attach it to the
run:
```python
run.attach_resource("mesh", "/path/to/mesh.stl", resource_type="mesh")
```
Files are SHA-256 deduplicated so attaching the same file to 1000 runs
costs the disk of one.

---

## LLM assistant

The chat panel calls real tools against your catalogue — it never
invents numbers. Out of the box it talks to Ollama at
`http://localhost:11434/v1`. Point it elsewhere with env vars or a
config file:

```bash
# Anthropic
export SUTRA_LLM_PROVIDER=anthropic
export ANTHROPIC_API_KEY="sk-ant-..."        # default model: claude-sonnet-4-6

# Or OpenAI
export SUTRA_LLM_PROVIDER=openai
export OPENAI_API_KEY="sk-..."               # default model: gpt-4o-mini

# Or OpenRouter (gateway to anyone)
export SUTRA_LLM_PROVIDER=openrouter
export OPENROUTER_API_KEY="sk-or-..."
```

Override defaults with `SUTRA_LLM_MODEL=` / `SUTRA_LLM_BASE_URL=`,
or drop a `.env` in your catalogue root with the same variables.
See [`docs/cookbook.md`](docs/cookbook.md#llm-assistant-setup) for
the full setup, model recommendations, and the assistant's tool
inventory.

---

## Tests

```bash
uv run pytest                            # ~400 tests, ~30 s
uv run pytest tests/test_sdk.py -v       # one file
```

---

## License

MIT — see [`LICENSE`](LICENSE).
