from __future__ import annotations

import json as _json
from typing import Any

import numpy as np
import pandas as pd
import plotly.colors as pc_colors
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots


# ── Shared constants ──────────────────────────────────────────────────────────

_PLOT_TYPES = [
    {"label": "Scatter", "value": "scatter"},
    {"label": "Line", "value": "line"},
    {"label": "Subplots (shared X)", "value": "subplots"},
    {"label": "Bar", "value": "bar"},
    {"label": "Histogram", "value": "histogram"},
    {"label": "Heatmap", "value": "heatmap"},
    {"label": "Box", "value": "box"},
    {"label": "Violin", "value": "violin"},
    {"label": "Dual Y", "value": "dual_y"},
    {"label": "Array overlay", "value": "array_overlay"},
    {"label": "Field 2D", "value": "field_2d"},
]

_COLORSCALES = [
    "Viridis",
    "Plasma",
    "Inferno",
    "Magma",
    "Cividis",
    "Turbo",
    "RdBu",
    "RdBu_r",
    "RdYlGn",
    "Spectral",
    "Hot",
    "Greys",
]

_SCALES = [{"label": "linear", "value": "linear"}, {"label": "log", "value": "log"}]
_HEIGHTS = [
    {"label": "Short", "value": 300},
    {"label": "Medium", "value": 450},
    {"label": "Tall", "value": 650},
]

# Aspect-ratio slider shared by all plot-card pages
_REF_WIDTH  = 900               # px — reference graph column width
_AR_DEFAULT = round(9 / 16, 4)  # 16×9 landscape
_AR_MIN     = 0.4
_AR_MAX     = 2.0
_AR_MARKS   = {
    round(9  / 16, 4): {"label": "16×9", "style": {"fontSize": "0.68rem"}},
    0.75:               {"label": "4×3",  "style": {"fontSize": "0.68rem"}},
    1.0:                {"label": "1×1",  "style": {"fontSize": "0.68rem"}},
    round(4  /  3, 4): {"label": "3×4",  "style": {"fontSize": "0.68rem"}},
    round(16 /  9, 4): {"label": "9×16", "style": {"fontSize": "0.68rem"}},
}


# ── Card config helpers ───────────────────────────────────────────────────────


def _default_card(
    card_id: int,
    params: list[str],
    scalar_obs: list[str],
    *,
    height: float = _AR_DEFAULT,
    controls_open: bool = True,
    plot_type: str = "scatter",
    x: str | None = None,
    y: str | None = None,
) -> dict:
    return {
        "id": card_id,
        "plot_type": plot_type,
        "x": x if x is not None else (params[0] if params else ""),
        "y": y if y is not None else (scalar_obs[0] if scalar_obs else ""),
        "y2": "",
        "y_multi": scalar_obs[:2] if len(scalar_obs) >= 2 else list(scalar_obs),
        "overlay": [],
        "color": params[1] if len(params) > 1 else "",
        "x_scale": "linear",
        "y_scale": "linear",
        "y2_scale": "linear",
        "y1_color": "#636EFA",
        "y2_color": "#EF553B",
        "filter_expr": "",
        "colorscale": "Viridis",
        "marker_size": 8,
        "nbins": 20,
        "height": height,
        "controls_open": controls_open,
        "minimized": False,
        "x_min": None, "x_max": None,
        "y_min": None, "y_max": None,
        "name": "",
        "db_id": None,
        "bookmarked": False,
        # array_overlay fields
        "array_obs": "",
        "x_array_obs": "",
        "use_selection": [],
        # field_2d fields
        "run_select": "",
        "vmin": None,
        "vmax": None,
        "symmetric": [],
        "diff": [],
        "ref_run": "",
    }


def _card_to_template(card: dict) -> dict:
    return {k: v for k, v in card.items() if k != "id"}


def _template_to_card(tmpl: dict, new_id: int) -> dict:
    return {"id": new_id, **tmpl}


def make_run_initial_store(
    run_uuid: str,
    array_names: list[str],
    template_cards=None,
    _run_int_id: int | None = None,
) -> dict:
    """Build the initial store dict for the run Plots tab.

    ``template_cards`` is an optional list of PlotCard ORM rows (or any object
    with ``config_json: str``, ``name: str``) whose configs are appended after
    the per-array line cards.
    """
    next_id = len(array_names)
    cards = [
        _default_card(i, ["index"], array_names,
                      controls_open=False, plot_type="line", x="index", y=name)
        for i, name in enumerate(array_names)
    ]
    for pc in (template_cards or []):
        try:
            cfg = _json.loads(pc.config_json)
        except Exception:
            continue
        cfg["id"] = next_id
        cfg["db_id"] = None        # don't write template copies back to DB
        cfg["bookmarked"] = False
        cfg["from_template"] = True
        cfg["template_name"] = pc.name
        cards.append(cfg)
        next_id += 1
    return {
        "run_uuid":    run_uuid,
        "_run_int_id": _run_int_id,   # internal — HDF5 path lookup only
        "next_id":     next_id,
        "cards":       cards,
        "cols":        1,
        "params":      ["index"],
        "scalar_obs":  array_names,
    }


def _validate_card(card: dict, available: set[str]) -> list[str]:
    warnings = []
    for field, label in (("x", "X"), ("y", "Y"), ("y2", "Y right"), ("color", "Color")):
        val = card.get(field) or ""
        if val and val not in available:
            warnings.append(f"'{val}' ({label})")
    for col in card.get("y_multi") or []:
        if col and col not in available:
            warnings.append(f"'{col}' (Y series)")
    return warnings


def _clean_card_refs(tmpl: dict, available: set[str]) -> dict:
    cleaned = dict(tmpl)
    for field in ("x", "y", "y2", "color"):
        val = cleaned.get(field) or ""
        if val and val not in available:
            cleaned[field] = ""
    cleaned["y_multi"] = [c for c in (cleaned.get("y_multi") or []) if c in available]
    return cleaned


# ── Naming helpers ────────────────────────────────────────────────────────────


def _hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = h[0] * 2 + h[1] * 2 + h[2] * 2
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.2f})"


def _auto_name(cfg: dict, prefix: str = "") -> str:
    pt = cfg.get("plot_type", "scatter")
    def _c(s): return (s or "").replace(".", "_").replace(" ", "_")
    x = _c(cfg.get("x"))
    y = _c(cfg.get("y"))
    y2 = _c(cfg.get("y2"))
    if pt == "subplots":
        ys = "_".join(_c(c) for c in (cfg.get("y_multi") or [])[:3])
        base = f"subplots_{x}_vs_{ys}" if (x and ys) else "subplots"
    elif pt == "histogram":
        base = f"hist_{x}" if x else "histogram"
    elif pt == "dual_y":
        base = f"dual_{y}_and_{y2}_vs_{x}" if (y and y2 and x) else "dual_y"
    elif pt == "heatmap":
        base = f"heatmap_{x}_vs_{y}" if (x and y) else "heatmap"
    elif pt == "array_overlay":
        obs = _c(cfg.get("array_obs"))
        color = _c(cfg.get("color"))
        base = f"overlay_{obs}_by_{color}" if (obs and color) else (f"overlay_{obs}" if obs else "array_overlay")
    elif pt == "field_2d":
        obs = _c(cfg.get("array_obs"))
        if bool(cfg.get("diff")):
            base = f"diff_{obs}" if obs else "field_diff"
        else:
            base = f"field_{obs}" if obs else "field_2d"
    else:
        base = f"{pt}_{y}_vs_{x}" if (x and y) else pt
    return f"{prefix}{base}"


# ── User-defined derived variables ───────────────────────────────────────────


def _quote_expr_cols(expr: str, columns: list[str]) -> str:
    """Wrap column names containing non-identifier chars in backticks for pandas eval."""
    for col in sorted(columns, key=len, reverse=True):
        if not col.isidentifier() and col in expr:
            expr = expr.replace(col, f"`{col}`")
    return expr


def _apply_user_vars(
    df: pd.DataFrame,
    user_vars: list[dict],
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Evaluate [{name, expr, clip_min?, clip_max?}, ...] and add as new columns.

    Returns (df_with_new_cols, errors_dict). Skips variables that fail silently
    but records the error. Never overwrites existing columns.
    """
    errors: dict[str, str] = {}
    if not user_vars or df.empty:
        return df, errors
    df = df.copy()
    for var in user_vars:
        name = (var.get("name") or "").strip()
        expr = (var.get("expr") or "").strip()
        if not name or not expr or name in df.columns:
            continue
        try:
            result = df.eval(_quote_expr_cols(expr, df.columns.tolist()))
            clip_min = var.get("clip_min")
            clip_max = var.get("clip_max")
            if clip_min is not None or clip_max is not None:
                result = result.clip(lower=clip_min, upper=clip_max)
            df[name] = result
            if np.isinf(result).any():
                errors[name] = "contains ∞ — possible division by zero"
            elif result.isna().all():
                errors[name] = "all values are NaN"
        except Exception as exc:
            errors[name] = str(exc)
    return df, errors


# ── Figure builders ───────────────────────────────────────────────────────────


def _msg_fig(msg: str) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=msg,
        showarrow=False,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        font=dict(size=13, color="#aaa"),
    )
    fig.update_layout(
        template="plotly_white",
        margin=dict(l=20, r=20, t=20, b=20),
        xaxis_visible=False,
        yaxis_visible=False,
    )
    return fig


def _parse_range(lo, hi):
    """Return [lo, hi] for Plotly axis range, or None if both bounds are unset."""
    if lo is None and hi is None:
        return None
    return [float(lo) if lo is not None else None,
            float(hi) if hi is not None else None]


def _build_overlay_figure(
    cfg: dict,
    df: pd.DataFrame,
    array_store: Any,
) -> go.Figure:
    """Overlay multiple runs' 1-D arrays on a single plot, coloured by parameter."""
    array_obs   = (cfg.get("array_obs")   or "").strip()
    x_array_obs = (cfg.get("x_array_obs") or "").strip()
    color_col   = (cfg.get("color")       or "").strip()
    colorscale  = cfg.get("colorscale", "Viridis")
    y_scale     = cfg.get("y_scale",  "linear")
    x_scale     = cfg.get("x_scale",  "linear")
    filt        = (cfg.get("filter_expr") or "").strip()

    if not array_obs:
        return _msg_fig("Select an array observable.")
    if array_store is None:
        return _msg_fig("Array store not available.")
    if df.empty or "_run_id" not in df.columns:
        return _msg_fig("No run data.")

    try:
        plot_df = df.copy()

        if filt:
            dot_cols = {c: c.replace(".", "_") for c in plot_df.columns if "." in c}
            if dot_cols:
                q_df   = plot_df.rename(columns=dot_cols)
                q_filt = filt
                for orig in sorted(dot_cols, key=len, reverse=True):
                    q_filt = q_filt.replace(orig, dot_cols[orig])
                plot_df = q_df.query(q_filt).rename(
                    columns={v: k for k, v in dot_cols.items()}
                )
            else:
                plot_df = plot_df.query(filt)

        if plot_df.empty:
            return _msg_fig("No rows after filter.")

        run_ids = plot_df["_run_id"].tolist()
        safe = lambda s: s.replace("/", "_")

        # Batch-read all arrays needed
        y_keys = [f"runs/{rid}/{safe(array_obs)}" for rid in run_ids]
        x_keys = [f"runs/{rid}/{safe(x_array_obs)}" for rid in run_ids] if x_array_obs else []
        all_keys = y_keys + x_keys
        loaded = array_store.read_batch(all_keys)

        # Determine colour scheme
        palette = px.colors.qualitative.Plotly
        is_continuous = False
        cmin = cmax = 0.0

        if color_col and color_col in plot_df.columns:
            cvals = plot_df.set_index("_run_id")[color_col]
            if pd.api.types.is_numeric_dtype(cvals):
                cmin, cmax = float(cvals.min()), float(cvals.max())
                is_continuous = cmin != cmax
            if not is_continuous:
                unique_vals = list(plot_df[color_col].unique())

        fig = go.Figure()
        legend_seen: set = set()

        for _, row in plot_df.iterrows():
            rid = int(row["_run_id"])
            y_key = f"runs/{rid}/{safe(array_obs)}"
            if y_key not in loaded:
                continue
            y_arr = loaded[y_key]

            if x_array_obs:
                x_key = f"runs/{rid}/{safe(x_array_obs)}"
                x_arr = loaded.get(x_key, np.arange(len(y_arr)))
            else:
                x_arr = np.arange(len(y_arr))

            # Pick colour and legend label
            if color_col and color_col in plot_df.columns:
                cv = row[color_col]
                label = f"{color_col}={cv}"
                if is_continuous:
                    t = (float(cv) - cmin) / (cmax - cmin) if cmax > cmin else 0.5
                    line_color = pc_colors.sample_colorscale(colorscale, [t])[0]
                    show_legend = False
                else:
                    idx = unique_vals.index(cv)
                    line_color = palette[idx % len(palette)]
                    show_legend = label not in legend_seen
                    legend_seen.add(label)
            else:
                label = f"run {rid}"
                line_color = palette[len(fig.data) % len(palette)]
                show_legend = True

            fig.add_trace(go.Scatter(
                x=x_arr,
                y=y_arr,
                mode="lines",
                name=label,
                line=dict(color=line_color),
                legendgroup=label,
                showlegend=show_legend,
                hovertemplate=(
                    f"run {rid}"
                    + (f"  {color_col}={row.get(color_col, '')}" if color_col else "")
                    + "<br>x=%{x}<br>y=%{y}<extra></extra>"
                ),
            ))

        if not fig.data:
            return _msg_fig(f"No '{array_obs}' data recorded for any run.")

        # Invisible colorbar trace for continuous colour
        if is_continuous and color_col:
            fig.add_trace(go.Scatter(
                x=[None], y=[None], mode="markers",
                marker=dict(
                    colorscale=colorscale, showscale=True,
                    cmin=cmin, cmax=cmax,
                    colorbar=dict(title=color_col, thickness=14, len=0.7),
                ),
                showlegend=False,
            ))

        x_title = x_array_obs if x_array_obs else "index"
        fig.update_layout(
            template="plotly_white",
            margin=dict(l=60, r=20 if not is_continuous else 80, t=30, b=40),
            legend=dict(orientation="v", x=1.01, y=0.5),
            uirevision=f"overlay-{array_obs}-{color_col}",
        )
        fig.update_xaxes(title_text=x_title,
                         type=x_scale if x_scale != "linear" else None)
        fig.update_yaxes(title_text=array_obs,
                         type=y_scale if y_scale != "linear" else None)
        return fig

    except Exception as e:
        return _msg_fig(f"Overlay error: {e}")


def _eval_trellis_axis(df: pd.DataFrame, expr: str) -> "pd.Series | None":
    """Resolve expr as a column name or a pandas eval expression. Returns None if blank/invalid."""
    expr = (expr or "").strip()
    if not expr:
        return None
    if expr in df.columns:
        return df[expr].copy()
    try:
        return df.eval(expr)
    except Exception:
        return None


def _bin_axis(s: "pd.Series", n_bins: int, log_scale: bool) -> "pd.Series":
    """Bin a numeric Series into n_bins equal-width intervals; returns ordered string labels."""
    if log_scale:
        clipped = s.clip(lower=1e-300)
        cut = pd.cut(np.log10(clipped), bins=n_bins, duplicates="drop")
        def _fmt(iv) -> str:
            if iv is None or (hasattr(iv, '__class__') and iv.__class__.__name__ == 'float'):
                return "NaN"
            return f"[{10**iv.left:.3g}, {10**iv.right:.3g}]"
    else:
        cut = pd.cut(s, bins=n_bins, duplicates="drop")
        def _fmt(iv) -> str:
            if iv is None or (hasattr(iv, '__class__') and iv.__class__.__name__ == 'float'):
                return "NaN"
            return f"[{iv.left:.3g}, {iv.right:.3g}]"
    return cut.map(_fmt)


def _build_trellis_figure(
    obs_name: str,
    df: pd.DataFrame,
    array_store: Any,
    filter_expr: str = "",
    row_expr: str = "",
    row_bins: int = 0,
    row_log: bool = False,
    col_expr: str = "",
    col_bins: int = 0,
    col_log: bool = False,
    color_col: str = "",
    colorscale: str = "Viridis",
    max_rows: int = 5,
    max_cols: int = 6,
    row_page: int = 0,
    col_page: int = 0,
) -> "tuple[go.Figure, str, int, int]":
    """Small-multiples grid of 1-D arrays.

    row_expr / col_expr: column name or arbitrary pandas eval expression.
    row_bins / col_bins: >0 bins the axis into equal-width intervals.
    row_log / col_log:   bin in log space.
    row_page / col_page: 0-based page index (each page shows max_rows/max_cols values).

    Returns (figure, warning_str, n_row_pages, n_col_pages).
    """
    import math

    _empty = (_msg_fig(""), "", 1, 1)

    if array_store is None:
        return _msg_fig("Array store not available."), "", 1, 1
    if df.empty or "_run_id" not in df.columns:
        return _empty

    plot_df = df.copy()
    if filter_expr:
        try:
            plot_df = plot_df.query(filter_expr)
        except Exception:
            pass
    if plot_df.empty:
        return _msg_fig("No runs after filter."), "", 1, 1

    # ── load all needed arrays up front ──────────────────────────────────
    all_run_ids = list(plot_df["_run_id"].unique())
    batch = array_store.read_batch([f"runs/{r}/{obs_name}" for r in all_run_ids])
    available = {r for r in all_run_ids if f"runs/{r}/{obs_name}" in batch}
    plot_df = plot_df[plot_df["_run_id"].isin(available)]
    if plot_df.empty:
        return _msg_fig(f"No arrays found for '{obs_name}'."), "", 1, 1

    def _fmt(v: Any) -> str:
        return f"{v:.3g}" if isinstance(v, float) else str(v)

    def _sort_vals(vals):
        return sorted(vals, key=lambda v: (isinstance(v, str), v))

    # ── resolve row/col axes (expression + optional binning) ──────────────
    def _resolve_axis(expr, n_bins, log_scale, label):
        """Returns (series_with_grouping_values, axis_label) or (None, '')."""
        s = _eval_trellis_axis(plot_df, expr)
        if s is None:
            return None, ""
        if n_bins and n_bins > 0 and pd.api.types.is_numeric_dtype(s):
            s = _bin_axis(s, int(n_bins), log_scale)
            suffix = f" (log {n_bins} bins)" if log_scale else f" ({n_bins} bins)"
        else:
            suffix = ""
        return s, (expr or label) + suffix

    row_s, row_label = _resolve_axis(row_expr, row_bins, row_log, "row")
    col_s, col_label = _resolve_axis(col_expr, col_bins, col_log, "col")

    if row_s is not None:
        plot_df = plot_df.copy()
        plot_df["__row__"] = row_s.values
        all_row_vals = _sort_vals(plot_df["__row__"].dropna().unique())
    else:
        all_row_vals = None

    if col_s is not None:
        plot_df = plot_df.copy()
        plot_df["__col__"] = col_s.values
        all_col_vals = _sort_vals(plot_df["__col__"].dropna().unique())
    else:
        all_col_vals = None

    # ── paginate ──────────────────────────────────────────────────────────
    warnings: list[str] = []
    n_row_pages = n_col_pages = 1

    if all_row_vals is not None:
        n_row_pages = max(1, math.ceil(len(all_row_vals) / max_rows))
        rp = max(0, min(row_page, n_row_pages - 1))
        row_vals = all_row_vals[rp * max_rows : (rp + 1) * max_rows]
        if n_row_pages > 1:
            warnings.append(
                f"{len(all_row_vals)} {row_label} values — page {rp+1}/{n_row_pages}"
            )
    else:
        row_vals = None

    if all_col_vals is not None:
        n_col_pages = max(1, math.ceil(len(all_col_vals) / max_cols))
        cp = max(0, min(col_page, n_col_pages - 1))
        col_vals = all_col_vals[cp * max_cols : (cp + 1) * max_cols]
        if n_col_pages > 1:
            warnings.append(
                f"{len(all_col_vals)} {col_label} values — page {cp+1}/{n_col_pages}"
            )
    else:
        col_vals = None

    warning = ("  |  ".join(warnings)) if warnings else ""

    # ── build cell list ───────────────────────────────────────────────────
    if row_vals is not None and col_vals is not None:
        nrows, ncols = len(row_vals), len(col_vals)
        def _cell_title(rv, cv):
            return f"{row_label}={_fmt(rv)}<br>{col_label}={_fmt(cv)}"
        titles = [_cell_title(rv, cv) for rv in row_vals for cv in col_vals]
        def _cell_runs(rv, cv):
            mask = (plot_df["__row__"] == rv) & (plot_df["__col__"] == cv)
            return list(plot_df.loc[mask, "_run_id"])
        cells = [(rv, cv, _cell_runs(rv, cv)) for rv in row_vals for cv in col_vals]

    elif row_vals is not None:
        nrows, ncols = len(row_vals), 1
        titles = [f"{row_label}={_fmt(rv)}" for rv in row_vals]
        cells = [(rv, None, list(plot_df.loc[plot_df["__row__"] == rv, "_run_id"]))
                 for rv in row_vals]

    elif col_vals is not None:
        nrows, ncols = 1, len(col_vals)
        titles = [f"{col_label}={_fmt(cv)}" for cv in col_vals]
        cells = [(None, cv, list(plot_df.loc[plot_df["__col__"] == cv, "_run_id"]))
                 for cv in col_vals]

    else:
        # auto sqrt grid — one cell per run; paginate by total cap
        run_ids = list(plot_df["_run_id"].unique())
        cap = max_rows * max_cols
        n_row_pages = max(1, math.ceil(len(run_ids) / cap))
        rp = max(0, min(row_page, n_row_pages - 1))
        page_runs = run_ids[rp * cap : (rp + 1) * cap]
        if n_row_pages > 1:
            warning = (f"{len(run_ids)} runs — page {rp+1}/{n_row_pages}  "
                       "· use Row/Col to structure the grid")
        ncols = max(1, math.ceil(math.sqrt(len(page_runs))))
        nrows = math.ceil(len(page_runs) / ncols) if page_runs else 1
        param_cols = [c for c in plot_df.columns if c not in ("_run_id", "run_uuid", "__row__", "__col__")]
        def _run_label(rid):
            r = plot_df[plot_df["_run_id"] == rid]
            if r.empty or not param_cols:
                return f"run {rid}"
            return "  ".join(f"{c}={_fmt(r.iloc[0][c])}" for c in param_cols)
        titles = [_run_label(rid) for rid in page_runs]
        cells = [(None, None, [rid]) for rid in page_runs]

    if not cells:
        return _msg_fig("No data for this page."), warning, n_row_pages, n_col_pages

    # ── color map ─────────────────────────────────────────────────────────
    def _color_for_rid(rid):
        if not color_col:
            return None
        # color_col may be a column name
        if color_col in plot_df.columns:
            r = plot_df[plot_df["_run_id"] == rid]
            return r.iloc[0][color_col] if not r.empty else None
        return None

    all_color_vals = [_color_for_rid(r) for _, _, rids in cells for r in rids]
    numeric_cvs = [v for v in all_color_vals if v is not None and not isinstance(v, str)]
    if numeric_cvs and len(set(numeric_cvs)) > 1:
        cvmin, cvmax = min(numeric_cvs), max(numeric_cvs)
        def _pick_color(v):
            if v is None:
                return None
            t = 0.0 if cvmax == cvmin else (v - cvmin) / (cvmax - cvmin)
            return pc_colors.sample_colorscale(colorscale, [t])[0]
    elif color_col:
        palette = pc_colors.qualitative.Plotly
        uniq = list(dict.fromkeys(str(v) for v in all_color_vals if v is not None))
        def _pick_color(v):
            if v is None:
                return None
            return palette[uniq.index(str(v)) % len(palette)]
    else:
        def _pick_color(_):
            return None

    # ── assemble subplots ─────────────────────────────────────────────────
    fig = make_subplots(rows=nrows, cols=ncols, subplot_titles=titles,
                        shared_xaxes=False, shared_yaxes=False,
                        vertical_spacing=max(0.06, 0.35 / nrows),
                        horizontal_spacing=max(0.04, 0.2 / ncols))

    for cell_i, (_, _, run_ids_cell) in enumerate(cells):
        r_i = cell_i // ncols + 1
        c_i = cell_i % ncols + 1
        for rid in run_ids_cell:
            arr = batch.get(f"runs/{rid}/{obs_name}")
            if arr is None:
                continue
            fig.add_trace(
                go.Scatter(x=list(range(len(arr))), y=arr.tolist(),
                           mode="lines",
                           line=dict(color=_pick_color(_color_for_rid(rid)), width=1.5),
                           showlegend=False),
                row=r_i, col=c_i,
            )

    fig.update_layout(
        height=max(260, nrows * 180),
        margin=dict(l=30, r=10, t=40, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_annotations(font_size=10)
    return fig, warning, n_row_pages, n_col_pages


def _build_field2d_figure(
    cfg: dict,
    df: pd.DataFrame,
    array_store: Any,
) -> go.Figure:
    """Display a single run's 2-D array as a heatmap, with optional diff mode."""
    array_obs  = (cfg.get("array_obs")  or "").strip()
    run_select = (cfg.get("run_select") or "").strip()
    colorscale = cfg.get("colorscale", "RdBu_r")
    vmin       = cfg.get("vmin")
    vmax       = cfg.get("vmax")
    symmetric  = bool(cfg.get("symmetric"))
    diff_on    = bool(cfg.get("diff"))
    ref_run    = (cfg.get("ref_run") or "").strip()

    if not array_obs:
        return _msg_fig("Select a 2-D array observable.")
    if array_store is None:
        return _msg_fig("Array store not available.")
    if df.empty or "_run_id" not in df.columns:
        return _msg_fig("No run data.")

    try:
        filt = (cfg.get("filter_expr") or "").strip()
        plot_df = df.copy()
        if filt:
            dot_cols = {c: c.replace(".", "_") for c in plot_df.columns if "." in c}
            if dot_cols:
                q_df = plot_df.rename(columns=dot_cols)
                q_filt = filt
                for orig in sorted(dot_cols, key=len, reverse=True):
                    q_filt = q_filt.replace(orig, dot_cols[orig])
                plot_df = q_df.query(q_filt).rename(columns={v: k for k, v in dot_cols.items()})
            else:
                plot_df = plot_df.query(filt)
        if plot_df.empty:
            return _msg_fig("No rows after filter.")

        all_run_ids = plot_df["_run_id"].tolist()

        if run_select and int(run_select) in plot_df["_run_id"].values:
            run_id = int(run_select)  # _run_id stored in card config for HDF5 key
        else:
            run_id = int(plot_df["_run_id"].iloc[0])

        safe_name = array_obs.replace("/", "_")
        key = f"runs/{run_id}/{safe_name}"

        if diff_on:
            # Determine reference run
            if ref_run and int(ref_run) in plot_df["_run_id"].values:
                ref_id = int(ref_run)
            else:
                others = [r for r in all_run_ids if r != run_id]
                if not others:
                    return _msg_fig("Diff mode needs at least two runs.")
                ref_id = others[0]

            ref_key = f"runs/{ref_id}/{safe_name}"
            loaded = array_store.read_batch([key, ref_key])
            if key not in loaded:
                return _msg_fig(f"No '{array_obs}' data for run {run_id}.")
            if ref_key not in loaded:
                return _msg_fig(f"No '{array_obs}' data for reference run {ref_id}.")

            arr     = loaded[key]
            ref_arr = loaded[ref_key]
            if arr.ndim != 2:
                return _msg_fig(f"'{array_obs}' is {arr.ndim}-D, expected 2-D.")
            if arr.shape != ref_arr.shape:
                return _msg_fig(
                    f"Shape mismatch: run {run_id} {arr.shape} vs ref {ref_id} {ref_arr.shape}."
                )
            arr = arr - ref_arr
            title = f"Δ{array_obs}  (run {run_id} − ref {ref_id})"
            uikey = f"field2d-diff-{array_obs}-{run_id}-{ref_id}"
        else:
            loaded = array_store.read_batch([key])
            if key not in loaded:
                return _msg_fig(f"No '{array_obs}' data for run {run_id}.")
            arr = loaded[key]
            if arr.ndim != 2:
                return _msg_fig(f"'{array_obs}' is {arr.ndim}-D, expected 2-D.")
            title  = f"{array_obs}  —  run {run_id}"
            uikey  = f"field2d-{array_obs}-{run_id}"

        # Color range
        if symmetric or (diff_on and vmin is None and vmax is None):
            v = float(np.abs(arr).max()) or 1.0
            zmin, zmax = -v, v
        else:
            zmin = float(vmin) if vmin is not None else None
            zmax = float(vmax) if vmax is not None else None

        fig = go.Figure(go.Heatmap(
            z=arr,
            colorscale=colorscale,
            zmin=zmin,
            zmax=zmax,
            colorbar=dict(thickness=14, len=0.85),
        ))
        fig.update_layout(
            template="plotly_white",
            margin=dict(l=40, r=80, t=30, b=40),
            title_text=title,
            title_font_size=12,
            uirevision=uikey,
        )
        return fig

    except Exception as e:
        return _msg_fig(f"Field 2D error: {e}")


def _build_figure(
    cfg: dict,
    df: pd.DataFrame,
    params: list[str],
    scalar_obs: list[str],
) -> go.Figure:
    if df.empty:
        return _msg_fig("No data yet.")

    pt = cfg.get("plot_type", "scatter")
    x = cfg.get("x") or None
    y = cfg.get("y") or None
    y_multi = [c for c in (cfg.get("y_multi") or []) if c]
    overlay = bool(cfg.get("overlay"))  # ["on"] → True, [] → False
    color = cfg.get("color") or None
    x_scale = cfg.get("x_scale", "linear")
    y_scale = cfg.get("y_scale", "linear")
    filt = (cfg.get("filter_expr") or "").strip()
    colorscale = cfg.get("colorscale", "Viridis")
    msize = cfg.get("marker_size", 8)
    nbins = cfg.get("nbins", 20)

    try:
        plot_df = df.copy()

        if filt:
            # Dots in column names break pandas query(); auto-translate both ways.
            dot_cols = {c: c.replace(".", "_") for c in plot_df.columns if "." in c}
            if dot_cols:
                q_df = plot_df.rename(columns=dot_cols)
                q_filt = filt
                for orig in sorted(dot_cols, key=len, reverse=True):
                    q_filt = q_filt.replace(orig, dot_cols[orig])
                plot_df = q_df.query(q_filt).rename(
                    columns={v: k for k, v in dot_cols.items()}
                )
            else:
                plot_df = plot_df.query(filt)

        if plot_df.empty:
            return _msg_fig("No rows after filter.")

        color_col = color if (color and color in plot_df.columns) else None
        is_discrete = bool(color_col and color_col in params)
        has_run_uuid = "run_uuid" in plot_df.columns
        hover = [c for c in plot_df.columns if c not in ("run_uuid", "_run_id")] + (
            ["run_uuid"] if has_run_uuid else []
        )
        kw: dict[str, Any] = dict(template="plotly_white")

        # ── scatter ──────────────────────────────────────────────────────────
        if pt == "scatter":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y axis.")
            fig = px.scatter(
                plot_df,
                x=x,
                y=y,
                color=color_col,
                color_continuous_scale=None if is_discrete else colorscale,
                custom_data=["run_uuid"] if has_run_uuid else None,
                hover_data=hover,
                **kw,
            )
            fig.update_traces(marker_size=msize)

        # ── line ─────────────────────────────────────────────────────────────
        elif pt == "line":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y axis.")
            plot_df = plot_df.sort_values(x)
            fig = px.line(
                plot_df, x=x, y=y, color=color_col, markers=True, hover_data=hover, **kw
            )
            fig.update_traces(marker_size=msize)

        # ── subplots (stacked or overlay) ─────────────────────────────────────
        elif pt == "subplots":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            y_cols = [c for c in y_multi if c in plot_df.columns]
            if not y_cols:
                return _msg_fig("Check at least one Y series.")

            if color_col and color_col in plot_df.columns:
                grp_iter = list(plot_df.groupby(color_col))
            else:
                grp_iter = [("", plot_df)]
            palette = px.colors.qualitative.Plotly
            color_map = (
                {
                    str(gn): palette[gi % len(palette)]
                    for gi, (gn, _) in enumerate(grp_iter)
                }
                if color_col
                else {}
            )

            if overlay:
                # All Y series on one shared axis
                fig = go.Figure(layout=dict(template="plotly_white"))
                for yi, y_col in enumerate(y_cols):
                    for gi, (grp_name, grp_df) in enumerate(grp_iter):
                        grp_df = grp_df.sort_values(x)
                        if color_col:
                            name = f"{y_col} · {grp_name}"
                            col_color = color_map.get(str(grp_name))
                        else:
                            name = y_col
                            col_color = palette[yi % len(palette)]
                        fig.add_trace(
                            go.Scatter(
                                x=grp_df[x],
                                y=grp_df[y_col],
                                mode="lines+markers",
                                name=name,
                                marker=dict(size=msize, color=col_color),
                                line=dict(color=col_color),
                            )
                        )
                fig.update_xaxes(
                    title_text=x, type=x_scale if x_scale != "linear" else None
                )
                fig.update_yaxes(type=y_scale if y_scale != "linear" else None)
                fig.update_layout(
                    margin=dict(l=60, r=20, t=30, b=40),
                    legend=dict(orientation="v", x=1.01, y=0.5),
                    uirevision=f"overlay-{x}-{','.join(y_cols)}",
                )
                return fig

            else:
                # Stacked panels
                n_rows = len(y_cols)
                v_space = max(0.02, min(0.08, 0.25 / n_rows))
                fig = make_subplots(
                    rows=n_rows,
                    cols=1,
                    shared_xaxes=True,
                    vertical_spacing=v_space,
                    subplot_titles=y_cols,
                )
                for i, y_col in enumerate(y_cols):
                    for gi, (grp_name, grp_df) in enumerate(grp_iter):
                        grp_df = grp_df.sort_values(x)
                        name = str(grp_name) if color_col else y_col
                        col_color = color_map.get(name) if color_col else None
                        fig.add_trace(
                            go.Scatter(
                                x=grp_df[x],
                                y=grp_df[y_col],
                                mode="lines+markers",
                                name=name,
                                legendgroup=name,
                                showlegend=(i == 0),
                                marker=dict(size=msize, color=col_color),
                                line=dict(color=col_color),
                            ),
                            row=i + 1,
                            col=1,
                        )
                    ax_type = x_scale if x_scale != "linear" else None
                    fig.update_xaxes(type=ax_type, row=i + 1, col=1)
                    fig.update_yaxes(
                        title_text=y_col,
                        type=y_scale if y_scale != "linear" else None,
                        row=i + 1,
                        col=1,
                    )
                fig.update_xaxes(title_text=x, row=n_rows, col=1)
                fig.update_layout(
                    template="plotly_white",
                    margin=dict(l=60, r=20, t=30, b=40),
                    legend=dict(orientation="v", x=1.01, y=0.5),
                    uirevision=f"subplots-{x}-{','.join(y_cols)}",
                )
                return fig

        # ── bar ──────────────────────────────────────────────────────────────
        elif pt == "bar":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y axis.")
            fig = px.bar(
                plot_df,
                x=x,
                y=y,
                color=color_col,
                barmode="group",
                hover_data=hover,
                color_continuous_scale=None if is_discrete else colorscale,
                **kw,
            )

        # ── histogram ────────────────────────────────────────────────────────
        elif pt == "histogram":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            fig = px.histogram(
                plot_df,
                x=x,
                color=color_col,
                nbins=nbins,
                opacity=0.75,
                barmode="overlay",
                **kw,
            )

        # ── heatmap ──────────────────────────────────────────────────────────
        elif pt == "heatmap":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X parameter.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y parameter.")
            if not color_col or color_col not in plot_df.columns:
                return _msg_fig("Select color (value) variable.")
            pivot = plot_df.pivot_table(
                index=y, columns=x, values=color_col, aggfunc="mean"
            )
            fig = px.imshow(
                pivot, color_continuous_scale=colorscale, aspect="auto", **kw
            )

        # ── box ──────────────────────────────────────────────────────────────
        elif pt == "box":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X (group) axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y axis.")
            plot_df = plot_df.copy()
            plot_df[x] = plot_df[x].astype(str)
            fig = px.box(plot_df, x=x, y=y, color=color_col, **kw)

        # ── violin ───────────────────────────────────────────────────────────
        elif pt == "violin":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X (group) axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y axis.")
            plot_df = plot_df.copy()
            plot_df[x] = plot_df[x].astype(str)
            fig = px.violin(
                plot_df, x=x, y=y, color=color_col, box=True, points="all", **kw
            )

        # ── dual Y ───────────────────────────────────────────────────────────
        elif pt == "dual_y":
            if not x or x not in plot_df.columns:
                return _msg_fig("Select X axis.")
            if not y or y not in plot_df.columns:
                return _msg_fig("Select Y left axis.")
            y2_col = cfg.get("y2") or None
            if not y2_col or y2_col not in plot_df.columns:
                return _msg_fig("Select Y right axis.")

            y1_clr  = cfg.get("y1_color") or "#636EFA"
            y2_clr  = cfg.get("y2_color") or "#EF553B"
            y2_scale = cfg.get("y2_scale", "linear")
            plot_df = plot_df.sort_values(x)

            fig = go.Figure(layout=dict(template="plotly_white"))

            if color_col and color_col in plot_df.columns:
                palette = px.colors.qualitative.Plotly
                for gi, (grp_name, grp_df) in enumerate(
                    plot_df.groupby(color_col)
                ):
                    grp_df = grp_df.sort_values(x)
                    c = palette[gi % len(palette)]
                    fig.add_trace(go.Scatter(
                        x=grp_df[x], y=grp_df[y],
                        name=f"{y} · {grp_name}",
                        mode="lines+markers",
                        marker=dict(size=msize, color=c),
                        line=dict(color=c),
                        legendgroup=f"L-{grp_name}",
                    ))
                    fig.add_trace(go.Scatter(
                        x=grp_df[x], y=grp_df[y2_col],
                        name=f"{y2_col} · {grp_name}",
                        mode="lines+markers",
                        marker=dict(size=msize, color=c, symbol="square"),
                        line=dict(color=c, dash="dash"),
                        yaxis="y2",
                        legendgroup=f"R-{grp_name}",
                    ))
            else:
                kw_hover = dict(
                    customdata=plot_df[["run_uuid"]].values
                    if has_run_uuid else None
                )
                fig.add_trace(go.Scatter(
                    x=plot_df[x], y=plot_df[y], name=y,
                    mode="lines+markers",
                    marker=dict(size=msize, color=y1_clr),
                    line=dict(color=y1_clr),
                    **kw_hover,
                ))
                fig.add_trace(go.Scatter(
                    x=plot_df[x], y=plot_df[y2_col], name=y2_col,
                    mode="lines+markers",
                    marker=dict(size=msize, color=y2_clr, symbol="square"),
                    line=dict(color=y2_clr, dash="dash"),
                    yaxis="y2",
                ))

            x_range = _parse_range(cfg.get("x_min"), cfg.get("x_max"))
            y_range = _parse_range(cfg.get("y_min"), cfg.get("y_max"))
            fig.update_layout(
                template="plotly_white",
                xaxis=dict(
                    title=x,
                    rangemode="normal",
                    **({} if x_scale == "linear" else {"type": x_scale}),
                    **({"range": x_range} if x_range is not None else {}),
                ),
                yaxis=dict(
                    title=dict(text=y, font=dict(color=y1_clr)),
                    tickfont=dict(color=y1_clr),
                    tickcolor=y1_clr,
                    linecolor=y1_clr,
                    gridcolor=_hex_rgba(y1_clr, 0.18),
                    rangemode="normal",
                    **({} if y_scale == "linear" else {"type": y_scale}),
                    **({"range": y_range} if y_range is not None else {}),
                ),
                yaxis2=dict(
                    title=dict(text=y2_col, font=dict(color=y2_clr)),
                    overlaying="y",
                    side="right",
                    tickfont=dict(color=y2_clr),
                    tickcolor=y2_clr,
                    linecolor=y2_clr,
                    showgrid=False,
                    rangemode="normal",
                    **({} if y2_scale == "linear" else {"type": y2_scale}),
                ),
                margin=dict(l=60, r=70, t=30, b=40),
                legend=dict(orientation="v", x=1.14, y=0.5),
                uirevision=f"dual_y-{x}-{y}-{y2_col}",
            )
            return fig

        else:
            return _msg_fig(f"Unknown plot type: {pt}")

    except Exception as e:
        return _msg_fig(f"Plot error: {e}")

    if pt not in ("heatmap", "histogram"):
        fig.update_xaxes(type=x_scale)
        fig.update_yaxes(type=y_scale)

    x_range = _parse_range(cfg.get("x_min"), cfg.get("x_max"))
    y_range = _parse_range(cfg.get("y_min"), cfg.get("y_max"))
    if x_range is not None:
        fig.update_xaxes(range=x_range)
    if y_range is not None:
        fig.update_yaxes(range=y_range)

    fig.update_layout(
        margin=dict(l=40, r=20, t=40, b=40),
        legend=dict(orientation="v", x=1.01, y=0.5),
        uirevision=f"{pt}-{x}-{y}",
    )
    return fig
