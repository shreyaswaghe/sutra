"""
Tool definitions and handlers for the Sutra LLM agent.

Each tool has:
  - SCHEMA  : OpenAI-style function schema (passed to the model)
  - handler : Python function that executes the tool and returns a string

Keep schemas simple (flat types only) so local models stay reliable.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

import pandas as pd

from ..core.store import Store


def _plot_includes_sweep(cfg: dict, sweep_uuid: str) -> bool:
    """Mirror of api.routes._candidate_sweep_pool: null sweep_uuids = all sweeps."""
    explicit = cfg.get("sweep_uuids")
    return explicit is None or sweep_uuid in explicit


def _dtype_value(obs) -> str:
    """Render an Observable.dtype as its enum value string ('scalar', etc.)."""
    d = obs.dtype
    return d.value if hasattr(d, "value") else str(d)


def _plot_scope_str(cfg: dict) -> str:
    explicit = cfg.get("sweep_uuids")
    if explicit is None:
        return "all sweeps (auto)"
    return f"{len(explicit)} curated sweep(s)" if explicit else "none"

# ── Schemas sent to the model ──────────────────────────────────────────────────

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_sweeps",
            "description": (
                "List all sweeps in the catalogue with their IDs, names, run counts, "
                "and status breakdown. Call this first to orient yourself."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sweep_stats",
            "description": (
                "Get aggregate statistics (min, max, mean, std) for every scalar "
                "observable in a sweep, plus parameter ranges. Use to answer questions "
                "like 'what is the best result?' without fetching all rows."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid": {"type": "string", "description": "Sweep UUID (e.g. sweep-abc123) from list_sweeps or context."},
                },
                "required": ["sweep_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_runs",
            "description": (
                "Return a table of runs with run_uuid, parameters, scalar observable values, and status. "
                "Optionally filter with a pandas query expression. "
                "Example filter: 'k > 0.1 and result_max_value < 5'. "
                "Note: column names with dots use underscores here (result.max_value → result_max_value). "
                "Returns at most 50 rows (5 when sort_by is set); use filter to narrow down."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid": {"type": "string", "description": "Sweep UUID."},
                    "filter_expr": {
                        "type": "string",
                        "description": "Optional pandas query string. Leave empty for all runs.",
                    },
                    "sort_by": {
                        "type": "string",
                        "description": "Column name to sort by. Optional.",
                    },
                    "sort_desc": {
                        "type": "boolean",
                        "description": "Sort descending (true = highest first). Use true for max/best queries, false or omit for min/lowest queries.",
                    },
                },
                "required": ["sweep_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_run_details",
            "description": (
                "Get full details for a single run: parameters, all observable values "
                "(scalar and array summaries), status, timestamps, and attached resources."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid": {"type": "string", "description": "Run UUID (e.g. run-abc123)."},
                },
                "required": ["run_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_run_log",
            "description": (
                "Read the captured stdout or stderr from a run. "
                "Essential for diagnosing failed runs or understanding solver output."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid":  {"type": "string", "description": "Run UUID."},
                    "log_type":  {
                        "type": "string",
                        "enum": ["stdout", "stderr"],
                        "description": "Which log to read.",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "Maximum lines to return (default 80).",
                    },
                },
                "required": ["run_uuid", "log_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_observable",
            "description": (
                "Describe a catalogue observable: dtype, unit, description, "
                "version, the sweeps that record it, and a coverage count "
                "(how many runs have a non-null value). Use whenever the "
                "user asks 'what is <observable name>' or pastes/mentions "
                "an obs-… or obsval-… UUID."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ident": {"type": "string",
                              "description":
                              "Observable name (e.g. 'result.magnetization') "
                              "OR an obs-… uuid OR an obsval-… uuid."},
                },
                "required": ["ident"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_run_code",
            "description": (
                "Read the contents of a file at the exact git commit that "
                "produced a run. Use to inspect the solver/source that "
                "generated an observable value or to diagnose a failed run "
                "without trusting the working-tree version. Reads "
                "`git show <run.provenance.git_commit>:<path>` — read-only, "
                "no checkout. Skips when the run has no git_commit recorded "
                "(dirty submission or non-git workdir)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid": {"type": "string"},
                    "path":     {"type": "string",
                                 "description":
                                 "Path relative to the repo root. e.g. "
                                 "'examples/heat.py'."},
                    "max_lines": {"type": "integer",
                                  "description":
                                  "Truncate output to this many lines. "
                                  "Default 200."},
                },
                "required": ["run_uuid", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_runs",
            "description": (
                "Side-by-side comparison of 2-10 runs: parameters and scalar observables "
                "in a readable table. Good for 'why is run X better than run Y?'"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of 2-10 run UUIDs to compare.",
                    },
                },
                "required": ["run_uuids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_named_plots",
            "description": (
                "List all named plots in the catalogue, optionally filtered to those "
                "that reference a specific sweep. Returns plot UUIDs, names, plot types, "
                "and which sweeps/runs they draw data from."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid": {
                        "type": "string",
                        "description": "Optional sweep UUID to filter to plots that use this sweep.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_named_plot",
            "description": (
                "Get the full definition of a named plot: its configuration (axes, plot type, "
                "column mappings, filters) and data sources (which sweeps or runs it draws from). "
                "Use this before generating or modifying a plot."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "plot_uuid": {
                        "type": "string",
                        "description": "Plot UUID (e.g. plot-abc123) from list_named_plots.",
                    },
                },
                "required": ["plot_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_studies",
            "description": (
                "List all studies in the catalogue. A study is a label that groups "
                "related sweeps for cross-sweep rollup. Use to answer 'what campaigns "
                "are there?' or before drilling into a specific study with get_study."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_study",
            "description": (
                "Show a study's member sweeps and per-observable aggregate statistics "
                "(min, max, mean, n) across all member runs. Use to compare campaign-level "
                "outcomes without iterating runs individually."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "study_uuid": {
                        "type": "string",
                        "description": "Study UUID (e.g. study-abc123) from list_studies.",
                    },
                },
                "required": ["study_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lineage_query",
            "description": (
                "Walk the lineage graph from any artifact. Returns the chain of "
                "upstream parents or downstream children — useful for 'what depends on this run?' "
                "or 'what input resources fed this output?'. The kind is inferred from "
                "the UUID prefix (run-, resource-, obsval-, nplot-)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "uuid": {
                        "type": "string",
                        "description": "Artifact UUID (prefix tells us the kind).",
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down"],
                        "description": "'up' = walk parents; 'down' = walk children.",
                    },
                    "max_depth": {
                        "type": "integer",
                        "description": "Maximum traversal depth. Default 10.",
                    },
                },
                "required": ["uuid", "direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_stale",
            "description": (
                "List artifacts flagged as stale in this catalogue. A run / observable / "
                "named_plot is stale when an upstream resource it depends on was replaced "
                "or its inputs changed. Use to triage what needs re-running or re-harvesting."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["run", "observable_value", "named_plot"],
                        "description": "Optional. Filter to one artifact kind.",
                    },
                },
                "required": [],
            },
        },
    },
    # ── Inspection ──────────────────────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "read_resource",
            "description": (
                "Read up to ``max_bytes`` bytes from a resource. Text bytes "
                "are utf-8 decoded; binary is summarised as a head + hex "
                "dump. Use for `show me the first few lines of the network "
                "graphml` or `what's the schema of the trajectory.h5`."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "resource_uuid": {"type": "string"},
                    "max_bytes":     {"type": "integer",
                                      "description": "Default 8192."},
                },
                "required": ["resource_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_text",
            "description": (
                "Case-insensitive substring search across run notes, sweep "
                "descriptions/names, named-plot names, and study "
                "descriptions/names. Returns up to ``limit`` hits with "
                "kind/uuid/label/snippet. Use when the user asks 'where did "
                "I write about X' or 'find any runs mentioning the OOM bug'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query":  {"type": "string"},
                    "limit":  {"type": "integer", "description": "Default 20."},
                },
                "required": ["query"],
            },
        },
    },

    # ── Action tools (write side-effects + ui hints) ────────────────────────
    {
        "type": "function",
        "function": {
            "name": "create_plot",
            "description": (
                "Create a new named plot in the catalogue and navigate the user "
                "to it. Use when the user asks to plot something. plot_type "
                "'scalar' (default) is X-vs-Y across runs; 'array_overlay' is "
                "one trace per run for an array_1d observable; 'code_plot' "
                "drops the user into the matplotlib/seaborn editor with the "
                "supplied source as the starter."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name":      {"type": "string", "description": "Display name."},
                    "x":         {"type": "string", "description":
                                  "Column key for x. 'p:<param>' for parameters, "
                                  "'o:<scalar_obs>' for observables. Required for "
                                  "scalar plots."},
                    "y":         {"type": "string", "description":
                                  "Column key for y. Same prefix conventions as x."},
                    "kind":      {"type": "string",
                                  "enum": ["auto", "scatter", "line", "heatmap"],
                                  "description": "Visual kind. Default 'auto'."},
                    "x_log":     {"type": "boolean", "description": "Default false."},
                    "y_log":     {"type": "boolean", "description": "Default false."},
                    "plot_type": {"type": "string",
                                  "enum": ["scalar", "array_overlay", "code_plot"],
                                  "description":
                                  "scalar = X/Y, array_overlay = per-run array_1d, "
                                  "code_plot = matplotlib script. Default 'scalar'."},
                    "source":    {"type": "string",
                                  "description":
                                  "Python source. Only for plot_type='code_plot'."},
                    "sweep_uuids": {"type": "array", "items": {"type": "string"},
                                    "description":
                                    "Curate to specific sweeps. Omit for 'all sweeps' (auto)."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_plot",
            "description": (
                "Edit an existing named plot's config. Pass only the keys that "
                "should change — everything else is preserved. Use to tweak axis "
                "scales, switch the kind, change the source script, narrow the "
                "sweep_uuids scope."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "plot_uuid": {"type": "string"},
                    "patch":     {"type": "object",
                                  "description":
                                  "Subset of config keys to overwrite. e.g. "
                                  "{x_log: true, kind: 'scatter'}."},
                },
                "required": ["plot_uuid", "patch"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pin_named_plot",
            "description": (
                "Bookmark a named plot so it pins to the top of /plots. "
                "Toggles — calling on an already-bookmarked plot un-pins."
            ),
            "parameters": {
                "type": "object",
                "properties": {"plot_uuid": {"type": "string"}},
                "required": ["plot_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_filter",
            "description": (
                "Apply a substring filter on the sweep table the user is "
                "currently viewing — matches uuid, status, params, scalars, "
                "notes. Pass an empty string to clear. Does NOT mutate the "
                "catalogue; only updates the current view's URL state."
            ),
            "parameters": {
                "type": "object",
                "properties": {"filter": {"type": "string"}},
                "required": ["filter"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bookmark_run",
            "description": (
                "Toggle a run's bookmark star — call twice to flip back. "
                "Use 'star/pin this run' or 'bookmark every failed run'."
            ),
            "parameters": {
                "type": "object",
                "properties": {"run_uuid": {"type": "string"}},
                "required": ["run_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_run_note",
            "description": (
                "Set or append the user-facing note on a run. ``append=True`` "
                "concatenates with a newline; default replaces."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid": {"type": "string"},
                    "text":     {"type": "string"},
                    "append":   {"type": "boolean",
                                 "description": "Default false (replace)."},
                },
                "required": ["run_uuid", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mark_stale",
            "description": (
                "Flag an artifact (run / observable_value / named_plot / "
                "resource) as stale and propagate to every descendant. Use "
                "'mark these runs as needing re-execution' or 'this "
                "resource was replaced — invalidate everything that used it'."
            ),
            "parameters": {
                "type": "object",
                "properties": {"uuid": {"type": "string"}},
                "required": ["uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_code_plot",
            "description": (
                "Render a one-off matplotlib script against the current "
                "catalogue scope and return the PNG inline. Does NOT create "
                "a named plot — use create_plot(plot_type='code_plot', ...) "
                "if the user wants it saved. Same `df`/`load_array`/`fig`/"
                "`ax`/`plt`/`sns`/`np`/`pd` locals as a saved code plot."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source":      {"type": "string"},
                    "sweep_uuids": {"type": "array", "items": {"type": "string"},
                                    "description":
                                    "Optional scope. Null/missing = all sweeps."},
                },
                "required": ["source"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attach_to_run",
            "description": (
                "Attach a file as a resource on a run. file_path must be "
                "inside the catalogue root or its `.sutra/tmp/` sandbox "
                "(reject everything else — no /etc/passwd)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid":      {"type": "string"},
                    "file_path":     {"type": "string"},
                    "name":          {"type": "string"},
                    "resource_type": {"type": "string",
                                      "description": "Default 'custom'."},
                },
                "required": ["run_uuid", "file_path", "name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_observable_to_sweep",
            "description": (
                "Declare a new sweep-local observable. dtype is one of "
                "'scalar' / 'array_1d' / 'array_2d' / 'array_3d' / 'image'. "
                "After this, record_value can write per-run values."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid":  {"type": "string"},
                    "name":        {"type": "string"},
                    "dtype":       {"type": "string"},
                    "unit":        {"type": "string"},
                    "stage":       {"type": "string",
                                    "description": "Default 'result'."},
                    "description": {"type": "string"},
                },
                "required": ["sweep_uuid", "name", "dtype"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_value",
            "description": (
                "Write a scalar value to an observable on a run. For now "
                "only scalars — use create_plot(plot_type='code_plot', ...) "
                "for anything that needs an array or image."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid":        {"type": "string"},
                    "observable_name": {"type": "string"},
                    "value":           {"type": "number"},
                },
                "required": ["run_uuid", "observable_name", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "select_runs",
            "description": (
                "Highlight a specific set of runs in the current sweep view. "
                "Does NOT mutate the catalogue; the frontend selects the rows "
                "and scrolls the first one into view."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["run_uuids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "aggregate_values",
            "description": (
                "Group-by aggregation over a sweep's scalar observable. Avoids "
                "fetching every row when you only need a per-group statistic — "
                "e.g. 'mean result.energy grouped by alpha' returns one row per "
                "alpha value. Pass group_by='' for a single overall aggregate."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid":      {"type": "string", "description": "Sweep UUID or name."},
                    "observable":      {"type": "string", "description": "Scalar observable to aggregate (e.g. 'result.energy')."},
                    "group_by":        {"type": "string", "description": "Parameter or column name to group by. Empty for overall aggregate."},
                    "agg":             {"type": "string", "enum": ["mean", "median", "std", "min", "max", "sum", "count"], "description": "Aggregation function. Default 'mean'."},
                },
                "required": ["sweep_uuid", "observable"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "describe_observable",
            "description": (
                "Statistical summary (n, mean, std, min, p25, p50, p75, max, "
                "missing) for a scalar observable across a sweep or study. "
                "One call replaces query_runs + manual arithmetic — use this "
                "first when a user asks 'what's the distribution / range of X'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "observable": {"type": "string", "description": "Scalar observable name."},
                    "scope_uuid": {"type": "string", "description": "Sweep UUID, study UUID, or empty for the whole catalogue."},
                },
                "required": ["observable"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_run_logs",
            "description": (
                "Full-text search across stored stdout/stderr resources of runs. "
                "Returns matching runs with the matching line. Essential for "
                "questions like 'which runs failed with OOM' or 'find the run "
                "where X converged'. Distinct from search_text which only "
                "looks at notes + observable names."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query":      {"type": "string", "description": "Substring or case-insensitive regex to match in log lines."},
                    "sweep_uuid": {"type": "string", "description": "Restrict to one sweep. Empty for catalogue-wide."},
                    "limit":      {"type": "integer", "description": "Max matching runs to return. Default 20."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_run_provenance",
            "description": (
                "Provenance for one run: git SHA / branch / dirty-flag, argv, "
                "hostname, Python version, installed package versions, recorded "
                "commands. Use when comparing two runs that should be identical "
                "but aren't, or when reproducing a run from scratch."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "run_uuid": {"type": "string", "description": "Run UUID."},
                },
                "required": ["run_uuid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pivot_table",
            "description": (
                "2-D pivot of a scalar observable across two parameter axes. "
                "Returns rows × cols table of the aggregated value. Useful "
                "for parameter-sweep dashboards (e.g. 'Cd as a table of "
                "Re × angle-of-attack')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sweep_uuid": {"type": "string", "description": "Sweep UUID or name."},
                    "observable": {"type": "string", "description": "Scalar observable to pivot."},
                    "row_param":  {"type": "string", "description": "Parameter for rows."},
                    "col_param":  {"type": "string", "description": "Parameter for cols."},
                    "agg":        {"type": "string", "enum": ["mean", "median", "min", "max", "first"], "description": "How to collapse duplicates. Default 'mean'."},
                },
                "required": ["sweep_uuid", "observable", "row_param", "col_param"],
            },
        },
    },
]


# ── Handlers ───────────────────────────────────────────────────────────────────

class ToolHandler:
    def __init__(self, store: Store, resource_root: Path, catalogue_id: int):
        self._store = store
        self._resource_root = resource_root
        self._catalogue_id = catalogue_id

    def dispatch(self, name: str, args: dict) -> tuple[str, dict | None]:
        """Return (text_for_LLM, ui_action_or_None).

        Read-only tools (the bulk of the surface) return a str — wrapped to
        (str, None) here. Action tools return (str, dict) directly: the dict
        is a typed UI hint the agent forwards to the chat panel as a
        ``ui_action`` SSE event so the frontend can navigate, invalidate
        cached queries, or set client-side state without a full reload.
        """
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return f"Unknown tool: {name}", None
        try:
            out = handler(**args)
        except Exception as e:
            return f"Tool error ({name}): {e}", None
        if isinstance(out, tuple) and len(out) == 2:
            return out
        return out, None

    # ── Dataframe helpers ──────────────────────────────────────────────────

    def _sweep_df(self, sweep_id: int) -> pd.DataFrame:
        """Scalar-values dataframe for a sweep."""
        rows = self._store.list_scalar_values_for_sweep(sweep_id)
        return pd.DataFrame(rows) if rows else pd.DataFrame()

    # ── UUID/name resolution helpers ───────────────────────────────────────
    # The chat panel inserts plain names from its @-mention popup; the user
    # may also paste a UUID. Each resolver accepts either — UUID first
    # (unambiguous), then exact name match, then case-insensitive substring.

    def _resolve_sweep(self, sweep_uuid: str):
        sw = self._store.get_sweep_by_uuid(sweep_uuid)
        if sw is None:
            sw = self._lookup_by_name(self._store.list_sweeps(self._catalogue_id),
                                      sweep_uuid)
        if sw is None:
            raise ValueError(f"Sweep '{sweep_uuid}' not found.")
        return sw

    def _resolve_run(self, run_uuid: str):
        run = self._store.get_run_by_uuid(run_uuid)
        if run is None:
            # Run names aren't a thing; runs identify by uuid or by (sweep, params).
            # Tolerate a partial uuid prefix at least.
            for sw in self._store.list_sweeps(self._catalogue_id):
                for r in self._store.list_runs(sw.id):
                    if r.uuid.startswith(run_uuid):
                        return r
        if run is None:
            raise ValueError(f"Run '{run_uuid}' not found.")
        return run

    def _resolve_plot(self, plot_uuid: str):
        plot = self._store.get_named_plot(plot_uuid)
        if plot is None:
            plot = self._lookup_by_name(
                self._store.list_named_plots(self._catalogue_id), plot_uuid)
        if plot is None:
            raise ValueError(f"Plot '{plot_uuid}' not found.")
        return plot

    @staticmethod
    def _lookup_by_name(rows, needle: str):
        """Exact-name match, then case-insensitive substring. None if absent."""
        for r in rows:
            if r.name == needle:
                return r
        n = needle.lower()
        for r in rows:
            if n in r.name.lower():
                return r
        return None

    # ── list_sweeps ────────────────────────────────────────────────────────

    def _tool_list_sweeps(self) -> str:
        from collections import Counter
        sweeps = self._store.list_sweeps(self._catalogue_id)
        if not sweeps:
            return "No sweeps found."

        lines = []
        for sw in sweeps:
            runs = self._store.list_runs(sw.id)
            counts = Counter(r.status.value for r in runs)
            obs = self._store.list_observables(sw.id)
            obs_names = [o.name for o in obs]
            params = list(sw.parameter_schema.keys()) if sw.parameter_schema else []
            lines.append(
                f"sweep_uuid={sw.uuid}  name={sw.name!r}  runs={len(runs)}"
                f"  status={dict(counts)}"
                f"  params={params}"
                f"  observables={obs_names}"
            )
        return "\n".join(lines)

    # ── get_sweep_stats ────────────────────────────────────────────────────

    def _tool_get_sweep_stats(self, sweep_uuid: str) -> str:
        sw = self._resolve_sweep(sweep_uuid)
        df = self._sweep_df(sw.id)
        if df.empty:
            return f"No data for sweep '{sweep_uuid}'."

        obs = self._store.list_observables(sw.id)
        obs_names = [o.name for o in obs if o.dtype.value == "scalar"]

        parts = [f"Sweep {sw.uuid}: {sw.name!r}"]
        parts.append(f"Total runs: {len(df)}  Completed: {(df['status']=='completed').sum() + (df['status']=='harvested').sum()}")

        param_cols = [c for c in df.columns if c not in ("run_uuid", "_run_id", "status") and c not in obs_names]
        param_descs = sw.parameter_descriptions or {}
        if param_cols:
            parts.append("\nParameter ranges:")
            for col in param_cols:
                try:
                    vals = sorted(df[col].dropna().unique().tolist())
                    suffix = f"  — {param_descs[col]}" if param_descs.get(col) else ""
                    parts.append(f"  {col}: {vals}{suffix}")
                except Exception:
                    pass

        if obs_names:
            obs_by_name = {o.name: o for o in obs}
            parts.append("\nObservable statistics:")
            for obs_name in obs_names:
                safe_col = obs_name.replace(".", "_")
                col = obs_name if obs_name in df.columns else (safe_col if safe_col in df.columns else None)
                if col is None:
                    continue
                vals = df[col].dropna().tolist()
                if not vals:
                    parts.append(f"  {obs_name}: no data")
                    continue
                mn, mx, mu = min(vals), max(vals), sum(vals) / len(vals)
                std = statistics.stdev(vals) if len(vals) > 1 else 0.0
                desc = obs_by_name.get(obs_name).description if obs_by_name.get(obs_name) else None
                suffix = f"  — {desc}" if desc else ""
                parts.append(f"  {obs_name}: min={mn:.4g}  max={mx:.4g}  mean={mu:.4g}  std={std:.4g}  n={len(vals)}{suffix}")

        return "\n".join(parts)

    # ── query_runs ─────────────────────────────────────────────────────────

    def _tool_query_runs(
        self,
        sweep_uuid: str,
        filter_expr: str = "",
        sort_by: str = "",
        sort_desc: bool = False,
    ) -> str:
        sw = self._resolve_sweep(sweep_uuid)
        df = self._sweep_df(sw.id)
        if df.empty:
            return f"No runs for sweep '{sweep_uuid}'."

        # Provide dot-to-underscore aliases so model's filter exprs work
        for col in list(df.columns):
            if "." in col:
                df[col.replace(".", "_")] = df[col]

        if filter_expr and filter_expr.strip():
            try:
                df = df.query(filter_expr)
            except Exception as e:
                return f"Filter error: {e}\nAvailable columns: {list(df.columns)}"

        if sort_by and sort_by in df.columns:
            df = df.sort_values(sort_by, ascending=not sort_desc)
            df = df.head(5)   # top 5 from whichever end was requested
        else:
            df = df.head(50)
        if df.empty:
            return "No runs match the filter."

        # Drop internal and alias columns before display
        alias_cols = [c for c in df.columns if "_" in c and c.replace("_", ".") in df.columns]
        df = df.drop(columns=["_run_id"] + alias_cols, errors="ignore")

        return f"{len(df)} runs:\n" + df.to_string(index=False)

    # ── get_run_details ────────────────────────────────────────────────────

    def _tool_get_run_details(self, run_uuid: str) -> str:
        run = self._resolve_run(run_uuid)

        parts = [
            f"Run {run.uuid}",
            f"  status:     {run.status.value}",
            f"  started:    {run.started_at}",
            f"  completed:  {run.completed_at}",
            f"  parameters: {json.dumps(run.parameters, default=str)}",
        ]
        if run.notes:
            parts.append(f"  notes: {run.notes}")
        if run.tags:
            parts.append(f"  tags: {run.tags}")

        values = self._store.list_values_for_run(run.id)
        obs_all = {o.id: o for o in self._store.list_observables(run.sweep_id)}
        if values:
            parts.append("\nObservable values:")
            for v in values:
                obs = obs_all.get(v.observable_id)
                obs_name = obs.name if obs else f"obs_{v.observable_id}"
                if v.scalar_value is not None:
                    parts.append(f"  {obs_name} = {v.scalar_value:.6g}")
                elif v.array_key:
                    parts.append(f"  {obs_name} = <array at {v.array_key}>")

        resources = self._store.list_resources_for_run(run.id)
        if resources:
            parts.append("\nAttached resources:")
            for r in resources:
                parts.append(
                    f"  [{r.uuid}] {r.name!r}  type={r.resource_type}"
                    f"  size={r.file_size:,}B"
                )

        prov = run.provenance or {}
        if prov:
            parts.append("\nProvenance:")
            for k in ("git_commit", "git_branch", "git_dirty", "git_remote",
                     "command", "params_file", "slurm_job_id", "slurm_script"):
                v = prov.get(k)
                if v in (None, "", []):
                    continue
                if k == "command" and isinstance(v, list):
                    parts.append(f"  command:    {' '.join(str(c) for c in v)}")
                else:
                    parts.append(f"  {k:11s} {v}")
            argv = prov.get("argv")
            if argv:
                parts.append(f"  argv:        {' '.join(str(a) for a in argv)}")
            env = prov.get("env") or {}
            if env:
                parts.append(f"  env:         {len(env)} captured key(s)")

        return "\n".join(parts)

    # ── get_observable ─────────────────────────────────────────────────────

    def _tool_get_observable(self, ident: str) -> str:
        """Look up an observable by name OR uuid (obs- or obsval-)."""
        from sqlmodel import select
        from ..core.models import Observable, ObservableValue, Sweep

        obs = None
        if ident.startswith("obs-"):
            with self._store.session() as s:
                obs = s.exec(
                    select(Observable).where(Observable.uuid == ident)
                ).first()
        elif ident.startswith("obsval-"):
            with self._store.session() as s:
                row = s.exec(
                    select(ObservableValue).where(ObservableValue.uuid == ident)
                ).first()
                if row:
                    obs = s.exec(
                        select(Observable).where(Observable.id == row.observable_id)
                    ).first()
        if obs is None:
            # Fall back to name lookup at catalogue scope.
            obs = self._store.get_catalogue_observable(self._catalogue_id, ident)
        if obs is None:
            return (f"Observable {ident!r} not found. Try list_sweeps to see "
                    "available observable names.")

        # Subscribed sweeps + coverage. Cheap walk.
        from ..core.models import SweepObservable
        subs: list[tuple[str, str]] = []
        n_values = 0
        with self._store.session() as s:
            sweep_ids = [
                so.sweep_id for so in s.exec(
                    select(SweepObservable).where(
                        SweepObservable.observable_id == obs.id
                    )
                ).all()
            ]
            for sid in sweep_ids:
                sw = s.exec(select(Sweep).where(Sweep.id == sid)).first()
                if sw:
                    subs.append((sw.uuid, sw.name))
            n_values = len(s.exec(
                select(ObservableValue.id).where(
                    ObservableValue.observable_id == obs.id
                )
            ).all())

        parts = [
            f"Observable {obs.uuid}",
            f"  name:    {obs.name}",
            f"  dtype:   {_dtype_value(obs)}",
            f"  unit:    {obs.unit or '(none)'}",
            f"  stage:   {obs.stage}",
            f"  version: {obs.version}",
        ]
        if obs.description:
            parts.append(f"  description: {obs.description}")
        parts.append(f"  recorded values: {n_values}")
        if subs:
            parts.append(f"  subscribed in {len(subs)} sweep(s):")
            for uid, name in subs[:8]:
                parts.append(f"    {name}  ({uid})")
            if len(subs) > 8:
                parts.append(f"    … and {len(subs) - 8} more")
        return "\n".join(parts)

    # ── read_run_code ──────────────────────────────────────────────────────

    def _tool_read_run_code(
        self,
        run_uuid: str,
        path: str,
        max_lines: int = 200,
    ) -> str:
        """Return the file at the run's git_commit. Bounded by max_lines."""
        import subprocess
        run = self._resolve_run(run_uuid)
        commit = (run.provenance or {}).get("git_commit")
        if not commit:
            return ("This run has no git_commit recorded (likely submitted "
                    "with --allow-dirty or from a non-git workdir). Read the "
                    "current working-tree version directly if you need the "
                    "source.")
        # Use the server's working directory — `git` walks up from there to
        # find the enclosing .git dir. Conventional Sutra pattern: launch
        # `sutra serve` from the repo root, so this resolves cleanly.
        # Falls through to a clear error otherwise.
        try:
            result = subprocess.run(
                ["git", "show", f"{commit}:{path}"],
                capture_output=True, text=True, timeout=10,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            return f"git show failed: {e}"
        if result.returncode != 0:
            stderr = result.stderr.strip()
            return f"git show returned {result.returncode}: {stderr[:300]}"
        lines = result.stdout.splitlines()
        if len(lines) > max_lines:
            head = lines[: max_lines - 10]
            tail = lines[-8:]
            return (
                f"# {path} @ {commit[:12]}\n"
                + "\n".join(head)
                + f"\n\n... [{len(lines) - max_lines} lines elided] ...\n\n"
                + "\n".join(tail)
            )
        return f"# {path} @ {commit[:12]}\n" + result.stdout

    # ── read_run_log ───────────────────────────────────────────────────────

    def _tool_read_run_log(
        self,
        run_uuid: str,
        log_type: str = "stdout",
        max_lines: int = 80,
    ) -> str:
        run = self._resolve_run(run_uuid)
        resources = self._store.list_resources_for_run(run.id)
        res = next((r for r in resources if r.resource_type == log_type), None)
        if res is None:
            return f"No {log_type} resource found for run '{run_uuid}'."

        try:
            if res.stored:
                path = self._resource_root / res.rel_path
            else:
                path = Path(res.abs_path)
            content = path.read_bytes().decode(errors="replace")
        except Exception as e:
            return f"Could not read log: {e}"

        lines = content.splitlines()
        if len(lines) > max_lines:
            head = lines[:max_lines // 2]
            tail = lines[-(max_lines // 2):]
            omitted = len(lines) - max_lines
            return (
                "\n".join(head)
                + f"\n\n... [{omitted} lines omitted] ...\n\n"
                + "\n".join(tail)
            )
        return content or "(empty)"

    # ── list_named_plots ──────────────────────────────────────────────────

    def _tool_list_named_plots(self, sweep_uuid: str = "") -> str:
        plots = self._store.list_named_plots(self._catalogue_id)
        if sweep_uuid:
            sw = self._resolve_sweep(sweep_uuid)
            plots = [
                p for p in plots
                if _plot_includes_sweep(json.loads(p.config_json) if p.config_json else {}, sw.uuid)
            ]

        if not plots:
            return "No named plots found."

        lines = []
        for p in plots:
            cfg = json.loads(p.config_json) if p.config_json else {}
            pt = cfg.get("plot_type", "unknown")
            scope = _plot_scope_str(cfg)
            bookmarked = " [bookmarked]" if p.bookmarked else ""
            lines.append(
                f"plot_uuid={p.uuid}  name={p.name!r}  type={pt}  sources={scope}{bookmarked}"
            )
        return "\n".join(lines)

    # ── get_named_plot ────────────────────────────────────────────────────

    def _tool_get_named_plot(self, plot_uuid: str) -> str:
        plot = self._store.get_named_plot(plot_uuid)
        if plot is None:
            return f"Plot '{plot_uuid}' not found."

        cfg = json.loads(plot.config_json) if plot.config_json else {}

        parts = [
            f"Plot {plot.uuid}: {plot.name!r}",
            f"  type:      {cfg.get('plot_type', 'scatter')}",
            f"  bookmarked: {plot.bookmarked}",
            f"  updated:   {plot.updated_at}",
            f"  sources:   {_plot_scope_str(cfg)}",
        ]

        # Axis / column config
        axis_keys = ["x_col", "y_col", "color_col", "size_col", "facet_col",
                     "y2_col", "label_col", "hover_cols"]
        axis_parts = []
        for k in axis_keys:
            v = cfg.get(k)
            if v:
                axis_parts.append(f"{k}={v!r}")
        if axis_parts:
            parts.append("  axes:      " + "  ".join(axis_parts))

        # Other config keys (skip sweep_uuids — covered by sources line above)
        skip = {"plot_type", "sweep_uuids"} | set(axis_keys)
        extras = {k: v for k, v in cfg.items() if k not in skip and v not in (None, "", [])}
        if extras:
            parts.append(f"  config:    {json.dumps(extras)}")

        return "\n".join(parts)

    # ── compare_runs ──────────────────────────────────────────────────────

    def _tool_compare_runs(self, run_uuids: list[str]) -> str:
        if not run_uuids or len(run_uuids) > 10:
            return "Provide between 2 and 10 run UUIDs."

        run_ids = []
        for uuid in run_uuids:
            run = self._store.get_run_by_uuid(uuid)
            if run is None:
                return f"Run '{uuid}' not found."
            run_ids.append(run.id)

        rows = self._store.list_scalar_values_for_runs(run_ids)
        if not rows:
            return "No data found for those run UUIDs."

        df = pd.DataFrame(rows).set_index("run_uuid")
        df = df.loc[[u for u in run_uuids if u in df.index]]

        if df.empty:
            return "No matching runs."

        return df.to_string()

    # ── list_studies ───────────────────────────────────────────────────────

    def _tool_list_studies(self) -> str:
        studies = self._store.list_studies(self._catalogue_id)
        if not studies:
            return "No studies found."
        lines = []
        for st in studies:
            n_sweeps = len(self._store.list_sweeps_in_study(st.id))
            desc = st.description or ""
            lines.append(f"{st.uuid}  {st.name}  ({n_sweeps} sweeps)  {desc}")
        return "\n".join(lines)

    # ── get_study ──────────────────────────────────────────────────────────

    def _tool_get_study(self, study_uuid: str) -> str:
        from ..sdk import Study

        st = self._store.get_study_by_uuid(study_uuid)
        if st is None:
            return f"Study '{study_uuid}' not found."

        study_obj = Study(st.id, self._store)
        sweeps = study_obj.list_sweeps()
        stats = study_obj.aggregate_stats()

        lines = [f"{st.name}  ({st.uuid})"]
        if st.description:
            lines.append(st.description)
        lines.append("")
        lines.append(f"Sweeps ({len(sweeps)}):")
        for sw in sweeps:
            n_runs = len(self._store.list_runs(sw.id))
            lines.append(f"  {sw.uuid}  {sw.name}  ({n_runs} runs)")
        if stats:
            lines.append("")
            lines.append("Aggregate stats (catalogue-scoped scalars):")
            for name, s in stats.items():
                lines.append(
                    f"  {name}: n={s['n']} min={s['min']:.4g} "
                    f"max={s['max']:.4g} mean={s['mean']:.4g}"
                )
        return "\n".join(lines)

    # ── lineage_query ──────────────────────────────────────────────────────

    _UUID_KIND_MAP = {
        "run-":      "run",
        "resource-": "resource",
        "obsval-":   "observable_value",
        "nplot-":    "named_plot",
    }

    def _resolve_artifact(self, uuid: str) -> tuple[str, int]:
        kind = None
        for prefix, k in self._UUID_KIND_MAP.items():
            if uuid.startswith(prefix):
                kind = k
                break
        if kind is None:
            raise ValueError(
                f"UUID {uuid!r} has no recognized prefix. "
                "Expected run-, resource-, obsval-, or nplot-."
            )
        if kind == "run":
            row = self._store.get_run_by_uuid(uuid)
        elif kind == "resource":
            row = self._store.get_resource_by_uuid(uuid)
        elif kind == "named_plot":
            row = self._store.get_named_plot(uuid)
        else:
            from sqlmodel import select
            from ..core.models import ObservableValue
            with self._store.session() as s:
                row = s.exec(select(ObservableValue).where(ObservableValue.uuid == uuid)).first()
        if row is None:
            raise ValueError(f"{kind} {uuid} not found")
        return kind, row.id

    def _tool_lineage_query(
        self, uuid: str, direction: str, max_depth: int | None = None,
    ) -> str:
        from ..core.models import ArtifactKind

        kind, art_id = self._resolve_artifact(uuid)
        rows = self._store.lineage(
            ArtifactKind(kind), art_id,
            direction=direction,
            max_depth=max_depth or 10,
        )
        if not rows:
            return f"{kind} {uuid}: no {direction}stream artifacts."
        lines = [f"{kind} {uuid} ({direction}stream, depth ≤ {max_depth or 10}):"]
        for r in rows:
            line = (
                "  " * r["depth"]
                + f"{r['kind']:>18} #{r['id']}  ({r['relation']})"
            )
            if r.get("name"):
                line += f"  name={r['name']}"
            lines.append(line)
        return "\n".join(lines)

    # ── list_stale ─────────────────────────────────────────────────────────

    def _tool_list_stale(self, kind: str | None = None) -> str:
        kinds = [kind] if kind else None
        rows = self._store.list_stale(
            self._catalogue_id,
            kinds=[
                __import__("sutra.core.models", fromlist=["ArtifactKind"]).ArtifactKind(k)
                for k in kinds
            ] if kinds else None,
        )
        if not rows:
            return "No stale artifacts."
        by_kind: dict[str, list[dict]] = {}
        for r in rows:
            by_kind.setdefault(r["kind"], []).append(r)
        lines = []
        for k, items in by_kind.items():
            lines.append(f"{k} ({len(items)} stale):")
            for it in items:
                lines.append(f"  {it['uuid']}")
        return "\n".join(lines)

    # ── Action tools ──────────────────────────────────────────────────────
    # Returns (text_for_LLM, ui_action_dict). The ui_action gets forwarded
    # to the chat panel as a typed SSE event:
    #   navigate:    {kind: "navigate",   to: "/path"}
    #   invalidate:  {kind: "invalidate", query_keys: [["named-plots", uuid]]}
    #   set_filter:  {kind: "set_filter", filter: "<substring>"}
    #   select_runs: {kind: "select_runs", run_uuids: ["run-..."]}
    #   toast:       {kind: "toast",      level: "info"|"warn", message: "..."}

    def _tool_create_plot(
        self,
        name: str,
        x: str = "",
        y: str = "",
        kind: str = "auto",
        x_log: bool = False,
        y_log: bool = False,
        plot_type: str = "scalar",
        source: str = "",
        sweep_uuids: list[str] | None = None,
    ) -> tuple[str, dict]:
        if plot_type not in ("scalar", "array_overlay", "code_plot"):
            return f"Unknown plot_type {plot_type!r}.", {
                "kind": "toast", "level": "warn",
                "message": f"plot_type {plot_type!r} not recognised",
            }
        config: dict = {"plot_type": plot_type, "sweep_uuids": sweep_uuids}
        if plot_type == "scalar":
            config.update({"x": x, "y": y, "kind": kind,
                           "xLog": x_log, "yLog": y_log, "height": "M"})
        elif plot_type == "array_overlay":
            config.update({"y": y, "yLog": y_log})
        elif plot_type == "code_plot":
            config["source"] = source
        plot = self._store.create_named_plot(self._catalogue_id, name, config)
        return (
            f"Created named plot {plot.uuid!r} ({name!r}, plot_type={plot_type}).",
            {
                "kind": "navigate",
                "to":   f"/plots/{plot.uuid}",
                "label": f"Created plot: {name}",
                # No `undo` — deleting catalogue artifacts via the chat panel
                # is intentionally not wired up. Users delete plots from the
                # detail page if they want them gone.
            },
        )

    def _tool_update_plot(self, plot_uuid: str, patch: dict) -> tuple[str, dict]:
        plot = self._store.get_named_plot(plot_uuid)
        if plot is None:
            return f"Plot {plot_uuid!r} not found.", {
                "kind": "toast", "level": "warn",
                "message": f"plot {plot_uuid} not found",
            }
        before = json.loads(plot.config_json) if plot.config_json else {}
        after = {**before, **patch}
        self._store.update_named_plot_config_by_id(plot.id, after)
        changed = sorted(set(patch))
        return (
            f"Updated {plot.uuid}: patched {changed}.",
            {
                "kind": "invalidate",
                "query_keys": [["named-plots", plot_uuid], ["named-plots"]],
                "navigate_to": f"/plots/{plot_uuid}",
                "label": f"Updated plot {plot.name!r}: {', '.join(changed)}",
                "undo": {"tool": "update_plot",
                         "args": {"plot_uuid": plot_uuid,
                                  "patch": {k: before.get(k) for k in patch}}},
            },
        )

    def _tool_pin_named_plot(self, plot_uuid: str) -> tuple[str, dict]:
        plot = self._store.get_named_plot(plot_uuid)
        if plot is None:
            return f"Plot {plot_uuid!r} not found.", {
                "kind": "toast", "level": "warn",
                "message": f"plot {plot_uuid} not found",
            }
        updated = self._store.toggle_named_plot_bookmark(plot_uuid)
        verb = "Pinned" if updated.bookmarked else "Un-pinned"
        return (
            f"{verb} {updated.uuid} ({updated.name!r}).",
            {
                "kind": "invalidate",
                "query_keys": [["named-plots", plot_uuid], ["named-plots"]],
                "label": f"{verb} plot {updated.name!r}",
                "undo": {"tool": "pin_named_plot", "args": {"plot_uuid": plot_uuid}},
            },
        )

    def _tool_set_filter(self, filter: str) -> tuple[str, dict]:
        action: dict = {
            "kind": "set_filter",
            "filter": filter,
            "label": (f"Filtered to “{filter}”" if filter
                      else "Cleared filter"),
        }
        if filter:
            # "Undo" for client-state actions doesn't restore the *prior*
            # filter (we don't capture it) — it just clears. Good enough for
            # an MVP one-click reset.
            action["undo"] = {"tool": "set_filter", "args": {"filter": ""}}
        return (
            f"Set substring filter to {filter!r}." if filter
             else "Cleared the substring filter.",
            action,
        )

    def _tool_select_runs(self, run_uuids: list[str]) -> tuple[str, dict]:
        # Don't validate that the UUIDs exist — the frontend just highlights
        # whichever ones it finds in the current view. Bad UUIDs become a no-op.
        action: dict = {
            "kind": "select_runs",
            "run_uuids": list(run_uuids),
            "label": f"Selected {len(run_uuids)} run(s)",
        }
        if run_uuids:
            action["undo"] = {"tool": "select_runs", "args": {"run_uuids": []}}
        return (
            f"Selected {len(run_uuids)} run(s): {run_uuids[:5]}"
            + ("…" if len(run_uuids) > 5 else "")
            + ".",
            action,
        )

    # ── read_resource ──────────────────────────────────────────────────────

    def _tool_read_resource(
        self, resource_uuid: str, max_bytes: int = 8192,
    ) -> str:
        from ..core.resource_store import ResourceStore
        res = self._store.get_resource_by_uuid(resource_uuid)
        if res is None:
            return f"Resource {resource_uuid!r} not found."
        # Resolve the on-disk path — store-backed vs register-by-reference.
        if res.stored:
            store = ResourceStore(self._resource_root)
            path = store.get_path(res.file_hash)
        else:
            path = Path(res.abs_path) if res.abs_path else None
        if path is None or not path.exists():
            return f"Resource {resource_uuid} has no readable file on disk."

        size = path.stat().st_size
        with open(path, "rb") as f:
            raw = f.read(max_bytes)
        truncated = size > len(raw)
        header = (
            f"# {res.name} ({res.resource_type}, {size:,}B"
            + (", truncated" if truncated else "")
            + ")\n"
        )
        try:
            text = raw.decode("utf-8")
            return header + text
        except UnicodeDecodeError:
            # Binary preview: hex dump of the head + ASCII gutter.
            preview = " ".join(f"{b:02x}" for b in raw[:128])
            return (
                f"{header}# binary; mime={res.mime_type or 'unknown'}\n"
                f"first {min(len(raw), 128)} bytes (hex):\n{preview}"
            )

    # ── search_text ────────────────────────────────────────────────────────

    def _tool_search_text(self, query: str, limit: int = 20) -> str:
        from sqlmodel import select
        from ..core.models import Run, Sweep, NamedPlot, Study
        q = query.strip().lower()
        if not q:
            return "search_text: query is empty."
        hits: list[str] = []

        def snippet(text: str, needle: str, span: int = 60) -> str:
            i = text.lower().find(needle)
            if i < 0:
                return text[:span]
            start = max(0, i - span // 2)
            end = min(len(text), i + len(needle) + span // 2)
            return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")

        with self._store.session() as s:
            for sw in s.exec(select(Sweep).where(Sweep.catalogue_id == self._catalogue_id)).all():
                param_blob = " ".join((sw.parameter_descriptions or {}).values())
                hay = " ".join([sw.name or "", sw.description or "", param_blob]).lower()
                if q in hay:
                    # If the hit is in a parameter description, lead with it.
                    for pname, pdesc in (sw.parameter_descriptions or {}).items():
                        if q in pdesc.lower():
                            hits.append(
                                f"sweep   {sw.uuid}  {sw.name!r}  param {pname!r}: "
                                f"{snippet(pdesc, q)}"
                            )
                            break
                    else:
                        hits.append(
                            f"sweep   {sw.uuid}  {sw.name!r}  — {snippet(sw.description or sw.name, q)}"
                        )
                if len(hits) >= limit: break
            if len(hits) < limit:
                from ..core.models import Observable as _Obs
                for o in s.exec(
                    select(_Obs).where(_Obs.catalogue_id == self._catalogue_id)
                ).all():
                    if o.description and q in o.description.lower():
                        hits.append(
                            f"obs     {o.uuid}  {o.name!r}  — {snippet(o.description, q)}"
                        )
                    if len(hits) >= limit: break
            if len(hits) < limit:
                for r in s.exec(
                    select(Run).join(Sweep, Run.sweep_id == Sweep.id)
                    .where(Sweep.catalogue_id == self._catalogue_id)
                ).all():
                    if r.notes and q in r.notes.lower():
                        hits.append(f"run     {r.uuid}  — note: {snippet(r.notes, q)}")
                    if len(hits) >= limit: break
            if len(hits) < limit:
                for p in s.exec(select(NamedPlot).where(NamedPlot.catalogue_id == self._catalogue_id)).all():
                    if q in (p.name or "").lower():
                        hits.append(f"plot    {p.uuid}  {p.name!r}")
                    if len(hits) >= limit: break
            if len(hits) < limit:
                for st in s.exec(select(Study).where(Study.catalogue_id == self._catalogue_id)).all():
                    hay = " ".join([st.name or "", st.description or ""]).lower()
                    if q in hay:
                        hits.append(
                            f"study   {st.uuid}  {st.name!r}  — {snippet(st.description or st.name, q)}"
                        )
                    if len(hits) >= limit: break
        if not hits:
            return f"No hits for {query!r}."
        return f"{len(hits)} hit(s):\n" + "\n".join(hits)

    # ── bookmark_run ───────────────────────────────────────────────────────

    def _tool_bookmark_run(self, run_uuid: str) -> tuple[str, dict]:
        run = self._resolve_run(run_uuid)
        now_bookmarked = self._store.toggle_run_bookmark(run.id)
        verb = "Pinned" if now_bookmarked else "Un-pinned"
        return (
            f"{verb} run {run.uuid}.",
            {
                "kind": "invalidate",
                "query_keys": [["run", run.uuid, "detail"],
                               ["sweep", run.sweep_id, "detail"]],
                "label": f"{verb} run",
                "undo": {"tool": "bookmark_run", "args": {"run_uuid": run.uuid}},
            },
        )

    # ── add_run_note ───────────────────────────────────────────────────────

    def _tool_add_run_note(
        self, run_uuid: str, text: str, append: bool = False,
    ) -> tuple[str, dict]:
        run = self._resolve_run(run_uuid)
        prior = run.notes or ""
        new_notes = (prior + "\n" + text).strip() if append and prior else text
        self._store.update_run_notes(run.id, new_notes)
        verb = "Appended to" if append and prior else "Set"
        return (
            f"{verb} note on {run.uuid}.",
            {
                "kind": "invalidate",
                "query_keys": [["run", run.uuid, "detail"]],
                "label": f"{verb.lower()} note",
                "undo": {"tool": "add_run_note",
                         "args": {"run_uuid": run.uuid, "text": prior,
                                  "append": False}},
            },
        )

    # ── mark_stale ─────────────────────────────────────────────────────────

    def _tool_mark_stale(self, uuid: str) -> tuple[str, dict]:
        from ..core.models import ArtifactKind
        # Route to the right artifact by uuid prefix.
        prefix_map: dict[str, ArtifactKind] = {
            "run-": ArtifactKind.run,
            "obsval-": ArtifactKind.observable_value,
            "nplot-": ArtifactKind.named_plot,
            "resource-": ArtifactKind.resource,
        }
        kind = next((k for p, k in prefix_map.items() if uuid.startswith(p)), None)
        if kind is None:
            return (f"mark_stale: uuid prefix not recognised ({uuid!r}). "
                    "Supports run- / obsval- / nplot- / resource-.", {
                        "kind": "toast", "level": "warn",
                        "message": "unrecognised prefix",
                    })
        artifact_id, _ = self._resolve_artifact(uuid)
        n = self._store.propagate_staleness(kind, artifact_id)
        return (
            f"Marked {uuid} and {n} descendant artifact(s) stale.",
            {
                "kind": "invalidate",
                "query_keys": [["catalogue", "summary"]],
                "label": f"Marked stale (+{n} downstream)",
                # No undo — propagation is one-way; the user can call
                # cat.clear_staleness(...) via the SDK if they need to revert.
            },
        )

    # ── run_code_plot ──────────────────────────────────────────────────────

    def _tool_run_code_plot(
        self, source: str, sweep_uuids: list[str] | None = None,
    ) -> tuple[str, dict]:
        """One-off matplotlib render. Returns the PNG as a base64 data URL in
        the text payload so the chat panel can show it inline; emits a
        toast ui_action with the same payload so the frontend can also
        attach it as a thumbnail card."""
        import base64
        from ..api.plot_exec import (
            render_code_plot, CodePlotError,
        )
        # Build the df + array map the same way the saved-plot path does.
        from ..api.routes import _code_plot_payload
        payload = _code_plot_payload(sweep_uuids=sweep_uuids)
        try:
            png, stdout = render_code_plot(
                script=source,
                df_records=payload["df_records"],
                array_keys_by_obs=payload["array_keys_by_obs"],
                array_store_path=str(
                    (self._resource_root.parent / "arrays.h5").resolve()
                ),
                figsize=(6.0, 4.0), dpi=140,
            )
        except CodePlotError as e:
            return (f"code_plot failed: {e.message}\n\n{e.traceback[:600]}",
                    {"kind": "toast", "level": "warn",
                     "message": f"render failed: {e.message}"})

        # Hand the PNG to the chat panel via the ui_action; keep the
        # tool_result text short — base64 is heavy.
        data_url = "data:image/png;base64," + base64.b64encode(png).decode()
        out_text = (
            f"Rendered transient code_plot ({len(png):,}B). "
            + (f"stdout:\n{stdout}" if stdout else "no stdout.")
        )
        return out_text, {
            "kind": "transient_plot",
            "image": data_url,
            "label": "Transient code plot",
        }

    # ── attach_to_run ──────────────────────────────────────────────────────

    def _tool_attach_to_run(
        self, run_uuid: str, file_path: str, name: str,
        resource_type: str = "custom",
    ) -> tuple[str, dict]:
        """Attach a file to a run. The path must live inside the catalogue
        root or its .sutra/tmp/ sandbox; everything else is rejected so a
        confused LLM can't snatch /etc/passwd."""
        run = self._resolve_run(run_uuid)
        cat_root = self._resource_root.parent.parent.resolve()
        try:
            target = Path(file_path).resolve()
            target.relative_to(cat_root)        # raises ValueError if outside
        except ValueError:
            return (f"attach_to_run rejected: {file_path!r} is outside the "
                    f"catalogue sandbox ({cat_root}).", {
                        "kind": "toast", "level": "warn",
                        "message": "sandbox violation",
                    })
        if not target.exists() or not target.is_file():
            return (f"attach_to_run: {file_path!r} is not a regular file.", {
                "kind": "toast", "level": "warn",
                "message": "file missing",
            })
        from ..sdk import Run
        with Run.resume(cat_root, run.id) as r:
            r.attach_resource(name, target, resource_type=resource_type)
        return (
            f"Attached {target.name} → run {run.uuid} as {name!r} "
            f"(type={resource_type}).",
            {
                "kind": "invalidate",
                "query_keys": [["run", run.uuid, "detail"]],
                "label": f"Attached {name} to run",
            },
        )

    # ── add_observable_to_sweep ───────────────────────────────────────────

    def _tool_add_observable_to_sweep(
        self,
        sweep_uuid: str, name: str, dtype: str,
        unit: str = "",
        stage: str = "result",
        description: str = "",
    ) -> tuple[str, dict]:
        sw = self._resolve_sweep(sweep_uuid)
        valid = {"scalar", "array_1d", "array_2d", "array_3d", "image", "image_set", "video"}
        if dtype not in valid:
            return (f"add_observable_to_sweep: dtype must be one of {sorted(valid)}",
                    {"kind": "toast", "level": "warn", "message": "bad dtype"})
        obs = self._store.create_observable(
            catalogue_id=self._catalogue_id,
            sweep_id=sw.id,
            name=name, stage=stage,
            dtype=dtype, unit=unit or None,
            description=description or None,
        )
        return (
            f"Declared {obs.uuid} ({name}, dtype={dtype}) on sweep {sw.uuid}.",
            {
                "kind": "invalidate",
                "query_keys": [["sweep", sw.uuid, "detail"]],
                "label": f"Added observable {name!r}",
            },
        )

    # ── record_value ───────────────────────────────────────────────────────

    def _tool_record_value(
        self, run_uuid: str, observable_name: str, value: float,
    ) -> tuple[str, dict]:
        run = self._resolve_run(run_uuid)
        obs = self._store.get_observable_by_name(run.sweep_id, observable_name)
        if obs is None:
            return (f"Observable {observable_name!r} is not visible to this "
                    "sweep. Declare it first via add_observable_to_sweep.",
                    {"kind": "toast", "level": "warn",
                     "message": "observable not found"})
        self._store.record_value(run.id, obs.id, float(value), None)
        return (
            f"Recorded {observable_name}={value} on run {run.uuid}.",
            {
                "kind": "invalidate",
                "query_keys": [["run", run.uuid, "detail"],
                               ["sweep", run.sweep_id, "detail"]],
                "label": f"Recorded {observable_name}={value}",
            },
        )

    # ── Analytical queries ────────────────────────────────────────────────

    def _tool_aggregate_values(
        self, sweep_uuid: str, observable: str,
        group_by: str = "", agg: str = "mean",
    ) -> str:
        sw = self._resolve_sweep(sweep_uuid)
        df = self._sweep_df(sw.id)
        if df.empty:
            return f"Sweep {sw.name} has no scalar values recorded yet."
        if observable not in df.columns:
            scalars = sorted(c for c in df.columns
                             if c not in ("run_uuid", "status"))
            return (f"Observable {observable!r} not in sweep. "
                    f"Available scalars: {scalars[:20]}")
        if agg not in {"mean", "median", "std", "min", "max", "sum", "count"}:
            return f"Unknown agg {agg!r}. Try mean/median/std/min/max/sum/count."

        if not group_by:
            val = getattr(df[observable].dropna(), agg)()
            return (f"{agg}({observable}) over {sw.name}: {val:.6g} "
                    f"(n={int(df[observable].notna().sum())} non-null rows)")

        if group_by not in df.columns:
            return (f"Group-by column {group_by!r} not in sweep. "
                    f"Available: {sorted(df.columns)[:20]}")
        grouped = df.dropna(subset=[observable]).groupby(group_by)[observable]
        series = getattr(grouped, agg)()
        lines = [f"{agg}({observable}) by {group_by} on {sw.name}:"]
        for key, val in series.sort_index().items():
            lines.append(f"  {group_by}={key}: {val:.6g}")
        return "\n".join(lines)

    def _tool_describe_observable(
        self, observable: str, scope_uuid: str = "",
    ) -> str:
        # Figure out which sweeps to scan.
        if not scope_uuid:
            sweeps = self._store.list_sweeps(self._catalogue_id)
            scope_label = "catalogue"
        elif scope_uuid.startswith("study-"):
            study = self._store.get_study_by_uuid(scope_uuid)
            if study is None:
                return f"Study {scope_uuid!r} not found."
            sweeps = self._store.list_sweeps_in_study(study.id)
            scope_label = f"study {study.name!r}"
        else:
            sw = self._resolve_sweep(scope_uuid)
            sweeps, scope_label = [sw], f"sweep {sw.name!r}"

        values: list[float] = []
        for sw in sweeps:
            df = self._sweep_df(sw.id)
            if observable in df.columns:
                values.extend(df[observable].dropna().astype(float).tolist())
        if not values:
            return (f"Observable {observable!r} has no recorded values in "
                    f"{scope_label}.")

        s = pd.Series(values)
        return (
            f"describe({observable}) over {scope_label}\n"
            f"  n        = {len(s):>10d}\n"
            f"  mean     = {s.mean():>10.6g}\n"
            f"  std      = {s.std():>10.6g}\n"
            f"  min      = {s.min():>10.6g}\n"
            f"  p25      = {s.quantile(0.25):>10.6g}\n"
            f"  median   = {s.median():>10.6g}\n"
            f"  p75      = {s.quantile(0.75):>10.6g}\n"
            f"  max      = {s.max():>10.6g}"
        )

    def _tool_grep_run_logs(
        self, query: str, sweep_uuid: str = "", limit: int = 20,
    ) -> str:
        import re as _re
        if not query.strip():
            return "grep_run_logs: empty query."
        try:
            pattern = _re.compile(query, _re.IGNORECASE)
        except _re.error:
            # Plain-substring fallback if the query isn't a valid regex.
            pattern = _re.compile(_re.escape(query), _re.IGNORECASE)

        if sweep_uuid:
            sweeps = [self._resolve_sweep(sweep_uuid)]
        else:
            sweeps = self._store.list_sweeps(self._catalogue_id)

        from ..core.resource_store import ResourceStore
        store = ResourceStore(self._resource_root)
        matches: list[str] = []
        run_count = 0
        for sw in sweeps:
            for run in self._store.list_runs(sw.id):
                resources = self._store.list_resources_for_run(run.id)
                log_files = [r for r in resources
                             if r.name in ("stdout", "stderr")
                             or r.resource_type in ("stdout", "stderr")]
                hit_for_run: str | None = None
                for r in log_files:
                    path = store.get_path(r.file_hash) if r.stored else Path(r.path or "")
                    if not path.exists():
                        continue
                    try:
                        text = path.read_text(errors="replace")
                    except OSError:
                        continue
                    for line in text.splitlines():
                        if pattern.search(line):
                            hit_for_run = line.strip()[:200]
                            break
                    if hit_for_run:
                        break
                if hit_for_run is not None:
                    run_count += 1
                    matches.append(f"  {run.uuid} ({sw.name}): {hit_for_run}")
                    if run_count >= limit:
                        break
            if run_count >= limit:
                break

        if not matches:
            return f"No log matches for {query!r} (searched {len(sweeps)} sweep(s))."
        head = (
            f"{run_count} run(s) matched {query!r}"
            + (f" (capped at {limit})" if run_count >= limit else "")
            + ":\n"
        )
        return head + "\n".join(matches)

    def _tool_get_run_provenance(self, run_uuid: str) -> str:
        import json as _json
        run = self._resolve_run(run_uuid)
        prov = run.provenance or {}
        if not prov:
            return f"Run {run.uuid} has no recorded provenance."
        # Surface the structured fields verbatim — let the LLM read JSON.
        env = prov.get("env", {}) or {}
        packages = env.pop("packages", None) if isinstance(env, dict) else None
        shape: dict = {
            "run_uuid":   run.uuid,
            "git_commit": prov.get("git_commit"),
            "git_branch": prov.get("git_branch"),
            "git_dirty":  prov.get("git_dirty"),
            "git_remote": prov.get("git_remote"),
            "argv":       prov.get("argv"),
            "command":    prov.get("command"),
            "commands":   prov.get("commands"),
            "env":        env,
        }
        out = _json.dumps(shape, indent=2, default=str)
        # Packages list can be huge; surface only the count + a few key entries.
        if packages:
            keys_of_interest = sorted(
                k for k in packages
                if k.lower() in {"sutra", "numpy", "pandas", "h5py",
                                  "scipy", "torch", "tensorflow", "jax",
                                  "matplotlib"}
            )
            sample = {k: packages[k] for k in keys_of_interest}
            out += (
                f"\n\nInstalled packages: {len(packages)} total. "
                f"Selected: {_json.dumps(sample, indent=2)}"
            )
        return out

    def _tool_pivot_table(
        self, sweep_uuid: str, observable: str,
        row_param: str, col_param: str, agg: str = "mean",
    ) -> str:
        sw = self._resolve_sweep(sweep_uuid)
        df = self._sweep_df(sw.id)
        if df.empty:
            return f"Sweep {sw.name} has no scalar values recorded yet."
        for col in (observable, row_param, col_param):
            if col not in df.columns:
                return (f"Column {col!r} not in sweep. "
                        f"Available: {sorted(df.columns)[:20]}")
        if agg not in {"mean", "median", "min", "max", "first"}:
            return f"Unknown agg {agg!r}. Try mean/median/min/max/first."
        # pandas pivot_table accepts "first" as a callable; use lambda fallback.
        aggfunc = (lambda s: s.iloc[0]) if agg == "first" else agg
        try:
            pv = df.pivot_table(
                values=observable, index=row_param, columns=col_param,
                aggfunc=aggfunc,
            )
        except Exception as e:
            return f"pivot_table failed: {e}"
        # Format as a small text table; pandas to_string is good enough.
        return (
            f"pivot({observable}, rows={row_param}, cols={col_param}, agg={agg})"
            f" on {sw.name}:\n{pv.to_string(float_format=lambda x: f'{x:.4g}')}"
        )
