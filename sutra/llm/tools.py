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
from ..ui.plot_utils import _apply_user_vars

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
]


# ── Handlers ───────────────────────────────────────────────────────────────────

class ToolHandler:
    def __init__(self, store: Store, resource_root: Path, catalogue_id: int):
        self._store = store
        self._resource_root = resource_root
        self._catalogue_id = catalogue_id

    def dispatch(self, name: str, args: dict) -> str:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return f"Unknown tool: {name}"
        try:
            return handler(**args)
        except Exception as e:
            return f"Tool error ({name}): {e}"

    # ── Dataframe helpers ──────────────────────────────────────────────────

    def _sweep_df(self, sweep_id: int) -> pd.DataFrame:
        """Return scalar-values dataframe with derived (user) variables applied."""
        rows = self._store.list_scalar_values_for_sweep(sweep_id)
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        user_vars = self._store.get_user_vars(sweep_id)
        if user_vars:
            df, _ = _apply_user_vars(df, user_vars)
        return df

    # ── UUID resolution helpers ────────────────────────────────────────────

    def _resolve_sweep(self, sweep_uuid: str):
        sw = self._store.get_sweep_by_uuid(sweep_uuid)
        if sw is None:
            raise ValueError(f"Sweep '{sweep_uuid}' not found.")
        return sw

    def _resolve_run(self, run_uuid: str):
        run = self._store.get_run_by_uuid(run_uuid)
        if run is None:
            raise ValueError(f"Run '{run_uuid}' not found.")
        return run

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
        if param_cols:
            parts.append("\nParameter ranges:")
            for col in param_cols:
                try:
                    vals = sorted(df[col].dropna().unique().tolist())
                    parts.append(f"  {col}: {vals}")
                except Exception:
                    pass

        if obs_names:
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
                parts.append(f"  {obs_name}: min={mn:.4g}  max={mx:.4g}  mean={mu:.4g}  std={std:.4g}  n={len(vals)}")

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

        if run.provenance:
            cmd = run.provenance.get("command")
            if cmd:
                parts.append(f"\nCommand: {' '.join(str(c) for c in cmd)}")

        return "\n".join(parts)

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
        if sweep_uuid:
            sw = self._resolve_sweep(sweep_uuid)
            plots = self._store.list_named_plots_for_sweep(sw.id)
        else:
            plots = self._store.list_named_plots(self._catalogue_id)

        if not plots:
            return "No named plots found."

        lines = []
        for p in plots:
            cfg = json.loads(p.config_json) if p.config_json else {}
            pt = cfg.get("plot_type", "unknown")
            refs = self._store.list_plot_refs(p.id)
            sources = []
            for ref in refs:
                if ref.sweep_id:
                    sw = self._store.get_sweep(ref.sweep_id)
                    sources.append(f"sweep:{sw.uuid if sw else ref.sweep_id}" + (f"({ref.label})" if ref.label else ""))
                elif ref.run_ids_json:
                    run_ids = json.loads(ref.run_ids_json)
                    sources.append(f"{len(run_ids)} fixed run(s)")
            bookmarked = " [bookmarked]" if p.bookmarked else ""
            lines.append(
                f"plot_uuid={p.uuid}  name={p.name!r}  type={pt}"
                f"  sources=[{', '.join(sources)}]{bookmarked}"
            )
        return "\n".join(lines)

    # ── get_named_plot ────────────────────────────────────────────────────

    def _tool_get_named_plot(self, plot_uuid: str) -> str:
        plot = self._store.get_named_plot(plot_uuid)
        if plot is None:
            return f"Plot '{plot_uuid}' not found."

        cfg = json.loads(plot.config_json) if plot.config_json else {}
        refs = self._store.list_plot_refs(plot.id)

        parts = [
            f"Plot {plot.uuid}: {plot.name!r}",
            f"  type:      {cfg.get('plot_type', 'scatter')}",
            f"  bookmarked: {plot.bookmarked}",
            f"  updated:   {plot.updated_at}",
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

        # Other config keys
        skip = {"plot_type"} | set(axis_keys)
        extras = {k: v for k, v in cfg.items() if k not in skip and v not in (None, "", [])}
        if extras:
            parts.append(f"  config:    {json.dumps(extras)}")

        # Data sources
        if refs:
            parts.append("  sources:")
            for ref in refs:
                if ref.sweep_id:
                    sw = self._store.get_sweep(ref.sweep_id)
                    sw_uuid = sw.uuid if sw else str(ref.sweep_id)
                    label = f" label={ref.label!r}" if ref.label else ""
                    aliases = f" aliases={ref.aliases_json}" if ref.aliases_json else ""
                    parts.append(f"    sweep:{sw_uuid}{label}{aliases}")
                elif ref.run_ids_json:
                    run_ids = json.loads(ref.run_ids_json)
                    parts.append(f"    fixed runs: {len(run_ids)} run(s)")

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
