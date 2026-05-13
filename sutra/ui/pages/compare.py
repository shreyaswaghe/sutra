from __future__ import annotations

from typing import Any

import dash
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.colors as pc
import plotly.graph_objects as go
from dash import Input, Output, State, callback, dcc, html
from plotly.subplots import make_subplots

from sutra.ui import state
from sutra.ui.plot_utils import _AR_DEFAULT, _AR_MIN, _AR_MAX, _AR_MARKS, _REF_WIDTH

dash.register_page(__name__, path_template="/compare/<sweep_id>", title="Sutra · Compare")

_DASH_PATTERNS = ["solid", "dash", "dot", "dashdot", "longdash", "longdashdot"]
_QUALITATIVE = pc.qualitative.Plotly


def layout(sweep_id: str | None = None, obs: str | None = None, mode: str = "overlay", **_):
    if sweep_id is None or state.store is None:
        return html.Div("Loading…")

    if sweep_id.startswith("sweep-"):
        sweep = state.store.get_sweep_by_uuid(sweep_id)
    else:
        sweep = state.store.get_sweep(int(sweep_id))
    if sweep is None:
        return dbc.Alert("Sweep not found.", color="danger")
    sid = sweep.id

    observables = state.store.list_observables(sid)
    array_obs = [o for o in observables if o.dtype.value == "array_1d"]
    scalar_obs = [o for o in observables if o.dtype.value == "scalar"]
    param_cols = list((sweep.parameter_schema or {}).keys())

    array_opts = [{"label": o.name, "value": o.name} for o in array_obs]
    x_opts = [{"label": "index", "value": "__index__"}] + array_opts
    all_meta_cols = param_cols + [o.name for o in scalar_obs]
    col_opts = [{"label": c, "value": c} for c in all_meta_cols]
    none_opt = [{"label": "— none —", "value": ""}]

    default_obs = obs if obs else (array_obs[0].name if array_obs else "")
    init_mode = mode if mode in ("overlay", "trellis") else "overlay"

    return html.Div([
        dcc.Store(id="compare-sweep-id", data=sid),
        dcc.Store(id="compare-figure-data"),

        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle(id="compare-popout-title"), close_button=True),
            dbc.ModalBody([
                dcc.Graph(
                    id="compare-popout-graph",
                    config={"displayModeBar": True,
                            "toImageButtonOptions": {"format": "png", "scale": 2}},
                    style={},
                ),
            ], className="p-1", style={"overflowY": "auto"}),
        ], id="compare-popout-modal", fullscreen=True, is_open=False),

        dbc.Breadcrumb(items=[
            {"label": "Home", "href": "/"},
            {"label": sweep.name, "href": f"/sweep/{sweep.uuid}"},
            {"label": "Compare", "active": True},
        ], className="mb-2"),

        html.H5([
            html.Strong(sweep.name),
            html.Span(" · Array comparison", className="text-muted fw-light ms-2"),
        ], className="mb-3"),

        dbc.Row([
            # ── Controls sidebar ─────────────────────────────────────────────
            dbc.Col([
                dbc.Card(dbc.CardBody([

                    _label("Mode"),
                    dbc.RadioItems(
                        id="compare-mode",
                        options=[
                            {"label": "Overlay", "value": "overlay"},
                            {"label": "Trellis", "value": "trellis"},
                        ],
                        value=init_mode,
                        inline=True,
                        inputClassName="me-1",
                        className="mb-3 small",
                    ),

                    _label("Observable (Y)"),
                    dcc.Dropdown(
                        id="compare-obs",
                        options=array_opts,
                        value=default_obs,
                        clearable=False,
                        className="mb-3",
                        placeholder="Select observable…",
                    ),

                    _label("X axis"),
                    dcc.Dropdown(
                        id="compare-x-axis",
                        options=x_opts,
                        value="__index__",
                        clearable=False,
                        className="mb-3",
                    ),

                    _label("Filter  (pandas query)"),
                    dbc.Textarea(
                        id="compare-filter",
                        value="",
                        placeholder="e.g. Re > 1e4",
                        debounce=True,
                        rows=2,
                        style={"resize": "none", "fontSize": "0.82rem",
                               "fontFamily": "var(--bs-font-monospace)"},
                        className="mb-1",
                    ),
                    dcc.Dropdown(
                        id="compare-col-insert",
                        options=col_opts,
                        value=None,
                        placeholder="⊕ column name…",
                        clearable=True,
                        searchable=True,
                        className="mb-3",
                        style={"fontSize": "0.8rem"},
                    ),

                    _label("Aspect ratio"),
                    dcc.Slider(
                        id="compare-aspect-ratio",
                        min=_AR_MIN,
                        max=_AR_MAX,
                        step=0.01,
                        value=_AR_DEFAULT,
                        marks=_AR_MARKS,
                        tooltip={
                            "placement": "bottom",
                            "always_visible": True,
                            "template": "{value:.2f}",
                        },
                        className="mb-4",
                    ),

                    # ── Overlay-specific controls ─────────────────────────
                    html.Div(id="overlay-controls", children=[
                        _label("Color by"),
                        dcc.Dropdown(
                            id="compare-color-by",
                            options=none_opt + col_opts,
                            value=param_cols[0] if param_cols else "",
                            clearable=False,
                            className="mb-3",
                        ),

                        _label("Style by"),
                        dcc.Dropdown(
                            id="compare-style-by",
                            options=none_opt + col_opts,
                            value="",
                            clearable=False,
                            className="mb-3",
                        ),
                    ], style={} if init_mode == "overlay" else {"display": "none"}),

                    # ── Trellis-specific controls ─────────────────────────
                    html.Div(id="trellis-controls", children=[
                        _label("Row by"),
                        dcc.Dropdown(
                            id="compare-row-by",
                            options=none_opt + col_opts,
                            value=param_cols[0] if param_cols else "",
                            clearable=False,
                            className="mb-3",
                        ),

                        _label("Column by"),
                        dcc.Dropdown(
                            id="compare-col-by",
                            options=none_opt + col_opts,
                            value=param_cols[1] if len(param_cols) > 1 else "",
                            clearable=False,
                            className="mb-3",
                        ),

                        _label("Color by (within cell)"),
                        dcc.Dropdown(
                            id="compare-trellis-color-by",
                            options=none_opt + col_opts,
                            value="",
                            clearable=False,
                            className="mb-3",
                        ),
                    ], style={"display": "none"} if init_mode == "overlay" else {}),

                ])),
            ], width=3),

            # ── Figure area ──────────────────────────────────────────────────
            dbc.Col([
                dbc.Row([
                    dbc.Col(width=True),
                    dbc.Col(
                        dbc.Button("⤢", id="compare-popout-btn", size="sm",
                                   color="link", n_clicks=0,
                                   className="py-0 px-1 text-muted mb-1",
                                   title="Pop out fullscreen"),
                        width="auto",
                    ),
                ], className="g-0"),
                html.Div(id="compare-figure-area"),
            ], width=9),
        ]),
    ])


def _label(text: str):
    return html.Small(text, className="text-muted fw-bold text-uppercase d-block mb-1")


# ── Callbacks ─────────────────────────────────────────────────────────────────


@callback(
    Output("overlay-controls", "style"),
    Output("trellis-controls", "style"),
    Input("compare-mode", "value"),
)
def toggle_controls(mode):
    if mode == "overlay":
        return {}, {"display": "none"}
    return {"display": "none"}, {}


@callback(
    Output("compare-filter", "value"),
    Output("compare-col-insert", "value"),
    Input("compare-col-insert", "value"),
    State("compare-filter", "value"),
    prevent_initial_call=True,
)
def insert_col_into_compare_filter(col_name, current):
    if not col_name:
        return dash.no_update, None
    text = (current or "").rstrip()
    return (text + " " + col_name).strip(), None


@callback(
    Output("compare-figure-area", "children"),
    Output("compare-figure-data", "data"),
    Input("compare-mode", "value"),
    Input("compare-obs", "value"),
    Input("compare-x-axis", "value"),
    Input("compare-filter", "value"),
    Input("compare-aspect-ratio", "value"),
    Input("compare-color-by", "value"),
    Input("compare-style-by", "value"),
    Input("compare-row-by", "value"),
    Input("compare-col-by", "value"),
    Input("compare-trellis-color-by", "value"),
    State("compare-sweep-id", "data"),
    prevent_initial_call=False,
)
def render_compare(
    mode, obs_name, x_axis, filter_expr, aspect_ratio,
    color_by, style_by,
    row_by, col_by, trellis_color_by,
    sweep_id,
):
    if not sweep_id or not state.store or not state.array_store:
        return dbc.Alert("Not ready.", color="warning"), dash.no_update

    if not obs_name:
        return dbc.Alert("Select an observable.", color="info"), dash.no_update

    ar = float(aspect_ratio or _AR_DEFAULT)

    # ── Load scalar summary (params + scalar obs + run_id + status) ───────
    rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
    if not rows:
        return dbc.Alert("No runs found.", color="info"), dash.no_update

    meta_df = pd.DataFrame(rows)

    # Apply filter
    if filter_expr and filter_expr.strip():
        try:
            meta_df = meta_df.query(filter_expr)
        except Exception as exc:
            return dbc.Alert(f"Filter error: {exc}", color="danger"), dash.no_update

    if meta_df.empty:
        return dbc.Alert("No runs match filter.", color="info"), dash.no_update

    # ── Load arrays ───────────────────────────────────────────────────────
    safe_obs = obs_name.replace("/", "_")
    safe_x   = x_axis.replace("/", "_") if x_axis != "__index__" else None

    run_arrays: list[dict[str, Any]] = []
    for _, row in meta_df.iterrows():
        run_uuid = row["run_uuid"]
        run = state.store.get_run_by_uuid(run_uuid)
        if run is None:
            continue
        rid = run.id
        y_key = f"runs/{rid}/{safe_obs}"
        if not state.array_store.exists(y_key):
            continue
        try:
            y_arr = state.array_store.read(y_key).astype(float)
        except Exception:
            continue

        if safe_x is not None:
            x_key = f"runs/{rid}/{safe_x}"
            if state.array_store.exists(x_key):
                try:
                    x_arr = state.array_store.read(x_key).astype(float)
                except Exception:
                    x_arr = np.arange(len(y_arr), dtype=float)
            else:
                x_arr = np.arange(len(y_arr), dtype=float)
        else:
            x_arr = np.arange(len(y_arr), dtype=float)

        run_arrays.append({
            "run_uuid": run_uuid,
            "x": x_arr,
            "y": y_arr,
            "meta": row.to_dict(),
        })

    if not run_arrays:
        return dbc.Alert(
            f"No array data found for '{obs_name}'. "
            "Only runs that have completed recording this observable are shown.",
            color="info",
        ), dash.no_update

    x_label = x_axis if x_axis != "__index__" else "index"

    if mode == "overlay":
        height = max(200, int(ar * _REF_WIDTH))
        fig = _overlay_figure(run_arrays, obs_name, x_label, color_by, style_by, height)
    else:
        fig = _trellis_figure(run_arrays, obs_name, x_label, row_by, col_by, trellis_color_by, ar)

    graph = dcc.Graph(
        figure=fig,
        config={"displayModeBar": True, "toImageButtonOptions": {"format": "png", "scale": 2}},
        style={"height": f"{fig.layout.height}px"} if fig.layout.height else {},
    )
    return graph, fig.to_dict()


@callback(
    Output("compare-popout-modal", "is_open"),
    Output("compare-popout-graph", "figure"),
    Output("compare-popout-title", "children"),
    Input("compare-popout-btn", "n_clicks"),
    State("compare-figure-data", "data"),
    State("compare-obs", "value"),
    State("compare-mode", "value"),
    prevent_initial_call=True,
)
def open_compare_popout(n_clicks, fig_data, obs_name, mode):
    if not n_clicks or not fig_data:
        return False, dash.no_update, ""
    label = f"{obs_name}  ·  {mode}" if obs_name else "Compare"
    return True, fig_data, label


# ── Figure builders ───────────────────────────────────────────────────────────


def _overlay_figure(
    run_arrays: list[dict],
    y_label: str,
    x_label: str,
    color_by: str,
    style_by: str,
    height: int,
) -> go.Figure:
    fig = go.Figure()

    color_vals = [ra["meta"].get(color_by) for ra in run_arrays] if color_by else []
    style_vals = [ra["meta"].get(style_by) for ra in run_arrays] if style_by else []

    is_numeric_color = color_by and _is_numeric(color_vals)

    if is_numeric_color:
        cmin = float(min(v for v in color_vals if v is not None))
        cmax = float(max(v for v in color_vals if v is not None))
        crange = cmax - cmin or 1.0
        colorscale = "Viridis"

    unique_style_vals = list(dict.fromkeys(v for v in style_vals if v is not None))

    for i, ra in enumerate(run_arrays):
        run_uuid = ra["run_uuid"]

        if is_numeric_color and color_vals[i] is not None:
            t = (float(color_vals[i]) - cmin) / crange
            color = pc.sample_colorscale(colorscale, [t])[0]
        elif color_by and not is_numeric_color and color_vals[i] is not None:
            idx = unique_style_vals.index(color_vals[i]) if color_vals[i] in unique_style_vals else i
            color = _QUALITATIVE[idx % len(_QUALITATIVE)]
        else:
            color = _QUALITATIVE[i % len(_QUALITATIVE)]

        if style_by and style_vals[i] is not None:
            si = unique_style_vals.index(style_vals[i]) if style_vals[i] in unique_style_vals else 0
            dash = _DASH_PATTERNS[si % len(_DASH_PATTERNS)]
        else:
            dash = "solid"

        hover_parts = [f"run {run_uuid}"]
        if color_by and color_vals[i] is not None:
            hover_parts.append(f"{color_by}={_fmt_val(color_vals[i])}")
        if style_by and style_vals[i] is not None and style_by != color_by:
            hover_parts.append(f"{style_by}={_fmt_val(style_vals[i])}")
        name = "  ".join(hover_parts)

        fig.add_trace(go.Scatter(
            x=ra["x"],
            y=ra["y"],
            mode="lines",
            name=name,
            line=dict(color=color, dash=dash, width=1.5),
            opacity=0.85,
        ))

    if is_numeric_color:
        fig.add_trace(go.Scatter(
            x=[None], y=[None],
            mode="markers",
            marker=dict(
                colorscale=colorscale,
                color=[cmin, cmax],
                colorbar=dict(title=color_by, thickness=14, len=0.8),
                showscale=True,
                size=0,
            ),
            showlegend=False,
            hoverinfo="skip",
        ))
        fig.update_layout(showlegend=False)

    fig.update_layout(
        height=height,
        xaxis_title=x_label,
        yaxis_title=y_label,
        hovermode="closest",
        margin=dict(l=60, r=40, t=40, b=50),
        legend=dict(orientation="v", x=1.01, xanchor="left", font=dict(size=10)),
    )
    return fig


def _trellis_figure(
    run_arrays: list[dict],
    y_label: str,
    x_label: str,
    row_by: str,
    col_by: str,
    color_by: str,
    aspect_ratio: float,
) -> go.Figure:
    if not row_by:
        row_vals = ["all"]
        col_vals = ["all"]
        cells = {("all", "all"): run_arrays}
    else:
        row_unique = _sorted_unique([ra["meta"].get(row_by) for ra in run_arrays])
        col_unique = _sorted_unique([ra["meta"].get(col_by) for ra in run_arrays]) if col_by else [""]

        cells: dict = {}
        for rv in row_unique:
            for cv in col_unique:
                subset = [
                    ra for ra in run_arrays
                    if ra["meta"].get(row_by) == rv
                    and (not col_by or ra["meta"].get(col_by) == cv)
                ]
                if subset:
                    cells[(rv, cv)] = subset

        row_vals = row_unique
        col_vals = col_unique if col_by else [""]

    n_rows = len(row_vals)
    n_cols = len(col_vals)

    # Each cell is _REF_WIDTH / n_cols wide; height from aspect ratio
    cell_width  = _REF_WIDTH / n_cols
    cell_height = max(150, int(aspect_ratio * cell_width))
    fig_height  = n_rows * cell_height + 80

    row_titles = [_fmt_val(v) for v in row_vals] if row_by else None
    col_titles = [_fmt_val(v) for v in col_vals] if col_by else None

    subplot_kwargs: dict = dict(
        rows=n_rows,
        cols=n_cols,
        shared_xaxes=True,
        shared_yaxes=True,
        vertical_spacing=max(0.02, 0.12 / n_rows),
        horizontal_spacing=max(0.02, 0.08 / n_cols),
    )
    if row_titles:
        subplot_kwargs["row_titles"] = [f"{row_by}={t}" for t in row_titles]
    if col_titles and col_by:
        subplot_kwargs["column_titles"] = [f"{col_by}={t}" for t in col_titles]

    fig = make_subplots(**subplot_kwargs)

    cell_color_vals_all = [ra["meta"].get(color_by) for ra in run_arrays] if color_by else []
    is_numeric_cell_color = color_by and _is_numeric(cell_color_vals_all)
    if is_numeric_cell_color:
        cmin = float(min(v for v in cell_color_vals_all if v is not None))
        cmax = float(max(v for v in cell_color_vals_all if v is not None))
        crange = cmax - cmin or 1.0

    shown_legend: set = set()

    for ri, rv in enumerate(row_vals):
        for ci, cv in enumerate(col_vals):
            key = (rv, cv) if row_by else ("all", "all")
            subset = cells.get(key, [])

            for j, ra in enumerate(subset):
                cv_val = ra["meta"].get(color_by) if color_by else None

                if is_numeric_cell_color and cv_val is not None:
                    t = (float(cv_val) - cmin) / crange
                    color = pc.sample_colorscale("Viridis", [t])[0]
                elif color_by and cv_val is not None:
                    unique_cv = _sorted_unique(cell_color_vals_all)
                    color = _QUALITATIVE[unique_cv.index(cv_val) % len(_QUALITATIVE)]
                else:
                    color = _QUALITATIVE[j % len(_QUALITATIVE)]

                legend_key = _fmt_val(cv_val) if color_by and cv_val is not None else None
                show_legend = False
                if legend_key is not None and legend_key not in shown_legend:
                    show_legend = True
                    shown_legend.add(legend_key)

                name = f"{color_by}={_fmt_val(cv_val)}" if legend_key else f"run {ra['run_uuid']}"

                fig.add_trace(
                    go.Scatter(
                        x=ra["x"],
                        y=ra["y"],
                        mode="lines",
                        name=name,
                        line=dict(color=color, width=1.2),
                        opacity=0.8,
                        showlegend=show_legend,
                        legendgroup=legend_key or str(ra["run_uuid"]),
                    ),
                    row=ri + 1, col=ci + 1,
                )

    if is_numeric_cell_color:
        fig.add_trace(go.Scatter(
            x=[None], y=[None], mode="markers",
            marker=dict(
                colorscale="Viridis",
                color=[cmin, cmax],
                colorbar=dict(title=color_by, thickness=12, len=0.6, x=1.01),
                showscale=True, size=0,
            ),
            showlegend=False, hoverinfo="skip",
        ))

    for ri in range(n_rows):
        for ci in range(n_cols):
            axis_idx = ri * n_cols + ci + 1
            xaxis_key = f"xaxis{'' if axis_idx == 1 else axis_idx}"
            yaxis_key = f"yaxis{'' if axis_idx == 1 else axis_idx}"
            if ri == n_rows - 1:
                fig.layout[xaxis_key].update(title_text=x_label)
            if ci == 0:
                fig.layout[yaxis_key].update(title_text=y_label)

    fig.update_layout(
        height=fig_height,
        hovermode="closest",
        margin=dict(l=70, r=60, t=60, b=50),
        legend=dict(orientation="v", x=1.05, xanchor="left", font=dict(size=10)),
    )
    return fig


# ── Helpers ───────────────────────────────────────────────────────────────────


def _is_numeric(vals: list) -> bool:
    return all(isinstance(v, (int, float)) and v is not None for v in vals if v is not None)


def _fmt_val(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def _sorted_unique(vals: list) -> list:
    seen = []
    for v in vals:
        if v not in seen:
            seen.append(v)
    try:
        return sorted(seen, key=lambda x: (x is None, x))
    except TypeError:
        return seen
