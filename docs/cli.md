# CLI reference

`sutra <command>` — full help with `sutra <command> --help`. All
commands take a catalogue path as the first positional argument.

```
sutra init       PATH                     create a new catalogue
sutra serve      PATH                     start the web UI + API
sutra docs                                regenerate the SDK reference

sutra ls         PATH                     list sweeps + run counts
sutra runs       PATH SWEEP_ID            list runs for a sweep
sutra status     PATH                     run status breakdown
sutra watch      PATH                     live-poll status
sutra show       PATH RUN_ID              full run detail
sutra export     PATH SWEEP_ID            scalar pivot → CSV / JSON
sutra studies    …                        manage studies (subcommands)
sutra lineage    PATH UUID                walk the lineage graph
sutra stale      PATH                     list stale artifacts

sutra run        PATH SWEEP_ID -- CMD …   wrap a command + record as a run
sutra rerun      PATH RUN_ID              re-execute a recorded run
sutra harvest    PATH SWEEP_ID            run extractors on completed runs
sutra submit     PATH SWEEP_ID --script   submit pending runs to Slurm

sutra mark       PATH RUN_ID STATUS       update a run's status
sutra record     PATH RUN_ID FILE         attach an output file to a run
sutra note       PATH RUN_ID TEXT         set free-text note
sutra tag        PATH RUN_ID K=V K=V …    set tags (merges by default)
```

---

## Catalogue lifecycle

### `sutra init PATH`

Create a new catalogue at `PATH`. `--name` sets the display name
(defaults to the directory basename).

```bash
sutra init ./my_project --name "Turbulence study"
```

### `sutra serve PATH`

Start the web UI + API server. Auto-loads environment variables from
`.env` files in CWD, the catalogue root, and `$HOME` (in that
precedence) so OpenAI / Anthropic API keys can be set once.

```bash
sutra serve ./my_project                # http://127.0.0.1:8000
sutra serve ./my_project --host 0.0.0.0 --port 9000
sutra serve ./my_project --reload       # dev mode, auto-reload on code changes
```

### `sutra docs`

Regenerate `docs/api/` via pdoc. Mount-point in the live server is
`/docs/api/`.

```bash
sutra docs
sutra serve ./project    # then open http://localhost:8000/docs/api/
```

---

## Inspection

### `sutra ls PATH`

List sweeps with run counts.

### `sutra runs PATH SWEEP_ID`

List runs in a sweep (uuid, status, params).

### `sutra status PATH`

Run status breakdown. `--sweep N` to filter to one sweep. `--slurm`
also queries `squeue` for live Slurm task states.

### `sutra watch PATH`

Live-poll `status` until all runs terminate. `--interval SECONDS`
controls poll rate (default 5). `--sweep N` to focus.

### `sutra show PATH RUN_ID`

Full run detail: parameters, observables (scalars + array summaries),
status, timestamps, attached resources, provenance.

```bash
sutra show $SUTRA_CATALOGUE_PATH $SUTRA_RUN_ID
```

### `sutra export PATH SWEEP_ID`

Export a sweep's scalar table to CSV / JSON. Each row is a run; columns
are parameters + scalar observables.

```bash
sutra export ./project 1                       # CSV to stdout
sutra export ./project 1 -o out.csv
sutra export ./project 1 -o out.json           # format inferred
sutra export ./project 1 --status completed    # filter rows
```

### `sutra lineage PATH UUID`

Walk the lineage graph from any artifact. UUID prefix routes the
query:

- `run-…` — what this run produced
- `resource-…` — what consumed / produced this file
- `nplot-…` — which runs / resources this plot reads
- `obsval-…` — provenance of one observable value

`--depth N` to limit traversal.

### `sutra stale PATH`

List artifacts flagged stale. `--kinds run,resource,…` to filter.

---

## Execution

### `sutra run PATH SWEEP_ID -- CMD ARGS…`

Wrap any external command and record it as a run. `--params-file
params.json` to seed parameters; `--param KEY=VAL` per parameter (JSON
values OK).

```bash
sutra run ./project 1 -- ./solver --Re=1e5 --out=out.dat
sutra run ./project 1 --params-file params.json -- ./solver
sutra run ./project 1 --param Re=1e5 --param aoa=5 -- ./solver
```

Stdout and stderr are captured into resources on the run. The git SHA
of the catalogue's repo lands in provenance (pass `--allow-dirty` to
override the clean-tree check).

### `sutra rerun PATH RUN_ID`

Re-execute a previously recorded run, creating a new run with the
original command. If the prior run had no stored command (SDK-only,
not `sutra run`), prints manual instructions instead. `--allow-dirty`
bypasses the clean-tree check.

### `sutra harvest PATH SWEEP_ID`

Apply extractors to completed runs that haven't been harvested yet.
Extractors aren't stored in the catalogue — supply them via a Python
file with a `register(sweep)` function:

```python
# extractors.py
def parse_Cd(p):
    ...

def register(sweep):
    sweep.add_extractor("result.Cd", "trajectory", parse_Cd)
```

```bash
sutra harvest ./project 1 --extractors extractors.py
sutra harvest ./project 1 --extractors extractors.py --force
sutra harvest ./project 1 --extractors extractors.py --workers 8
```

`--force` re-extracts every completed run (default skips
already-harvested). `--workers N` runs in parallel.

### `sutra submit PATH SWEEP_ID --script SCRIPT`

Generate a Slurm wrapper that exports `SUTRA_RUN_ID` and
`SUTRA_CATALOGUE_PATH` for each pending run, then `sbatch`-submits it
as an array job.

```bash
sutra submit ./project 1 --script worker.sh
sutra submit ./project 1 --script worker.sh --show   # dry-run; print the wrapper
```

Resource directives (`#SBATCH --partition`, `--time`, `--mem`) go in
your worker script.

---

## Mutation

### `sutra mark PATH RUN_ID STATUS`

Set a run's status. `STATUS` ∈ `pending | running | completed | failed`.

### `sutra record PATH RUN_ID FILE`

Attach an output file to a run, then mark the run completed (use
`--no-complete` to skip the status change). `--name NAME` overrides
the resource name (default: basename of the file).

### `sutra note PATH RUN_ID TEXT`

Set free-text notes on a run. Replaces existing notes — pass an empty
string to clear.

### `sutra tag PATH RUN_ID KEY=VAL KEY=VAL …`

Set `key=value` tags on a run. Merges with existing tags by default;
`--replace` overwrites the whole tag dict.

### `sutra studies`

Subcommands for study management:

```bash
sutra studies list PATH
sutra studies create PATH --name "name" --sweep 1 --sweep 2
sutra studies add PATH STUDY_UUID --sweep SWEEP_UUID
sutra studies remove PATH STUDY_UUID --sweep SWEEP_UUID
sutra studies delete PATH STUDY_UUID
```

---

## Environment variables

| Variable | Effect |
|---|---|
| `SUTRA_CATALOGUE_PATH` | Default catalogue path; read by `Run.resume_from_env()` |
| `SUTRA_RUN_ID`         | Run id paired with `SUTRA_CATALOGUE_PATH`; set by `sutra submit` per array task |
| `SUTRA_ALLOW_DIRTY`    | Bypass the dirty-tree check globally. Useful for tutorials, tests, and CI. |
| `SUTRA_LLM_PROVIDER`   | One of `openai`, `anthropic`, `openrouter`, `ollama`. Preset for `BASE_URL`. |
| `SUTRA_LLM_API_KEY`    | API key for the LLM provider |
| `SUTRA_LLM_MODEL`      | Model id |
| `SUTRA_LLM_BASE_URL`   | Override the OpenAI-compat endpoint URL (for non-preset providers) |

All `SUTRA_LLM_*` vars are also accepted from a `.env` file in CWD,
the catalogue root, or `$HOME` (in that precedence). Vars already in
the environment beat `.env` values.
