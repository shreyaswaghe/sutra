from __future__ import annotations

import json

import pandas as pd
import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, dcc, html

from sutra.ui import state
from sutra.ui.plot_utils import (
    _PLOT_TYPES, _COLORSCALES, _SCALES,
    _AR_DEFAULT, _AR_MIN, _AR_MAX, _AR_MARKS, _REF_WIDTH,
    _build_figure, _msg_fig,
)

dash.register_page(__name__, path_template="/plots/<plot_id>", title="Sutra · Plot")


# ── Data helpers ──────────────────────────────────────────────────────────────

def _load_plot_df(plot_id: int) -> tuple[pd.DataFrame, list[str], list[str]]:
    refs = state.store.list_plot_refs(plot_id)
    frames: list[pd.DataFrame] = []
    all_params:  set[str] = set()
    all_obs:     set[str] = set()

    for ref in refs:
        if ref.sweep_id:
            rows  = state.store.list_scalar_values_for_sweep(ref.sweep_id)
            sw    = state.store.get_sweep(ref.sweep_id)
            label = ref.label or (sw.name if sw else f"sweep {ref.sweep_id}")
            if sw:
                all_params.update(sw.parameter_schema.keys())
                obs = state.store.list_observables(ref.sweep_id)
                all_obs.update(o.name for o in obs if o.dtype.value == "scalar")
        elif ref.run_ids_json:
            run_ids = json.loads(ref.run_ids_json)
            rows    = state.store.list_scalar_values_for_runs(run_ids)
            label   = ref.label or f"runs {', '.join(str(r) for r in run_ids[:3])}{'…' if len(run_ids) > 3 else ''}"
        else:
            continue

        if not rows:
            continue
        aliases = json.loads(ref.aliases_json) if ref.aliases_json else {}
        df = pd.DataFrame(rows)
        if aliases:
            df = df.rename(columns=aliases)
        df["_source"] = label
        frames.append(df)

    if not frames:
        return pd.DataFrame(), [], []

    merged = pd.concat(frames, ignore_index=True)
    return merged, sorted(all_params), sorted(all_obs)


def _ref_badge(ref) -> html.Span:
    if ref.sweep_id:
        sw    = state.store.get_sweep(ref.sweep_id)
        name  = sw.name if sw else f"sweep {ref.sweep_id}"
        href  = f"/sweep/{sw.uuid}" if sw else "#"
        badge = html.A(name, href=href,
                       className="badge bg-secondary me-1 text-decoration-none font-monospace small")
    elif ref.run_ids_json:
        run_ids = json.loads(ref.run_ids_json)
        label   = ref.label or f"runs {', '.join(str(r) for r in run_ids[:4])}{'…' if len(run_ids) > 4 else ''}"
        badge   = html.Span(label, className="badge bg-info text-dark me-1 font-monospace small")
    else:
        badge = html.Span("(empty)", className="text-muted small")
    aliases = json.loads(ref.aliases_json) if ref.aliases_json else {}
    alias_span = html.Span(
        "  " + ", ".join(f"{k}→{v}" for k, v in aliases.items()),
        className="text-muted small font-monospace",
    ) if aliases else html.Span()
    remove_btn = dbc.Button(
        "×",
        id={"type": "remove-ref-btn", "index": ref.id},
        size="sm", color="danger", outline=True,
        className="py-0 px-1 ms-1 border-0",
        n_clicks=0,
        style={"fontSize": "0.7rem", "lineHeight": "1"},
    )
    return html.Span([badge, alias_span, remove_btn],
                     className="d-inline-flex align-items-center")


# ── Layout ────────────────────────────────────────────────────────────────────

def layout(plot_id: str | None = None, **_kwargs):
    if plot_id is None or state.store is None:
        return html.Div("Loading…")

    plot = state.store.get_named_plot(plot_id)
    if plot is None:
        return dbc.Alert(f'Plot "{plot_id}" not found.', color="danger")

    cfg           = json.loads(plot.config_json)
    refs          = state.store.list_plot_refs(plot.id)
    df, params, scalar_obs = _load_plot_df(plot.id)
    all_cols      = params + [o for o in scalar_obs if o not in params]
    col_opts      = [{"label": c, "value": c} for c in all_cols]
    obs_opts      = [{"label": c, "value": c} for c in scalar_obs]
    none_opt      = [{"label": "— none —", "value": ""}]
    pt            = cfg.get("plot_type", "scatter")
    raw_h         = cfg.get("height", _AR_DEFAULT)
    try:
        raw_h = float(raw_h)
    except (TypeError, ValueError):
        raw_h = _AR_DEFAULT
    aspect_ratio  = raw_h if raw_h <= 4.0 else round(raw_h / _REF_WIDTH, 4)
    graph_height  = max(300, int(aspect_ratio * _REF_WIDTH))

    ref_items = [
        dbc.ListGroupItem(_ref_badge(ref), className="py-2 px-3") for ref in refs
    ] or [dbc.ListGroupItem(html.Small("No data sources yet", className="text-muted"), className="py-2 px-3")]

    def label(txt):
        return html.Small(txt, className="text-muted d-block mt-1")

    def dd(ctrl_id, opts, val, placeholder="", clearable=True, **kw):
        return dcc.Dropdown(
            id=ctrl_id, options=opts, value=val or None,
            placeholder=placeholder, clearable=clearable, className="mb-2", **kw,
        )

    controls = [
        label("Plot name"),
        dbc.Input(id="pd-name", value=plot.name, debounce=True, size="sm",
                  className="mb-2",
                  style={"fontSize": "0.82rem", "fontFamily": "var(--bs-font-monospace)"}),

        label("Plot type"),
        dd("pd-plot-type", _PLOT_TYPES, pt, clearable=False),

        label("X axis"),
        dd("pd-x-axis", col_opts, cfg.get("x"), "X axis"),

        label("Y axis"),
        dd("pd-y-axis",
           obs_opts if pt not in ("heatmap", "dual_y") else col_opts,
           cfg.get("y"), "Y axis"),

        label("Y series (subplots)"),
        dcc.Checklist(
            id="pd-y-multi",
            options=[{"label": c, "value": c} for c in all_cols],
            value=cfg.get("y_multi") or [],
            labelStyle={"display": "block", "fontSize": "0.85em"},
            inputClassName="me-1", className="mb-2",
        ),

        label("Y right axis (dual Y)"),
        dd("pd-y2-axis", col_opts, cfg.get("y2"), "Y right axis"),

        label("Color variable"),
        dd("pd-color",
           none_opt + (obs_opts if pt == "heatmap" else col_opts),
           cfg.get("color")),

        dbc.Row([
            dbc.Col([
                label("X scale"),
                dcc.RadioItems(id="pd-x-scale", options=_SCALES,
                               value=cfg.get("x_scale", "linear"),
                               inline=True, inputClassName="me-1", className="mb-2 small"),
            ], width=6),
            dbc.Col([
                label("Y scale"),
                dcc.RadioItems(id="pd-y-scale", options=_SCALES,
                               value=cfg.get("y_scale", "linear"),
                               inline=True, inputClassName="me-1", className="mb-2 small"),
            ], width=6),
        ]),

        label("Colorscale"),
        dcc.Dropdown(id="pd-colorscale",
                     options=[{"label": c, "value": c} for c in _COLORSCALES],
                     value=cfg.get("colorscale", "Viridis"),
                     clearable=False, className="mb-2"),

        label("Aspect ratio"),
        dcc.Slider(id="pd-height",
                   min=_AR_MIN, max=_AR_MAX, step=0.01,
                   value=aspect_ratio, marks=_AR_MARKS,
                   tooltip={"placement": "bottom", "always_visible": True,
                            "template": "{value:.2f}"},
                   className="mb-4"),

        label("Filter  (pandas query syntax)"),
        dbc.Textarea(id="pd-filter-expr", value=cfg.get("filter_expr", ""),
                     placeholder="e.g. Re > 1e5 and aoa <= 10",
                     debounce=True, rows=2,
                     style={"resize": "none", "fontSize": "0.82rem",
                            "fontFamily": "var(--bs-font-monospace)"},
                     className="mb-2"),

        label("Note"),
        dbc.Textarea(id="pd-note", value=cfg.get("note", ""),
                     placeholder="Notes about this plot…",
                     debounce=True, rows=3,
                     style={"resize": "vertical", "fontSize": "0.82rem"},
                     className="mb-2"),

        html.Hr(className="my-2"),
        html.H6("Data sources", className="text-muted text-uppercase small fw-bold mb-2"),
        html.Div(
            dbc.ListGroup(ref_items, flush=True, className="mb-2"),
            id="pd-refs-list",
        ),
    ]

    return html.Div([
        dbc.Breadcrumb(items=[
            {"label": "Home",  "href": "/"},
            {"label": "Plots", "href": "/plots"},
            {"label": plot.name, "active": True},
        ], className="mb-1"),

        dbc.Row([
            dbc.Col(
                html.H4([
                    plot.name,
                    html.Span("  "),
                    dbc.Badge(pt.replace("_", " "), color="secondary",
                              pill=True, className="align-middle"),
                    *([html.Span(" 📌", className="text-warning ms-2")] if plot.bookmarked else []),
                ], className="mb-0", id="pd-page-title"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("🗑 Delete", id="pd-delete-btn", size="sm",
                           color="danger", outline=True),
                width="auto", className="ms-auto d-flex align-items-center",
            ),
        ], align="center", className="mb-3"),

        dbc.Row([
            dbc.Col(controls, width=3, className="border-end pe-3",
                    style={"maxHeight": "85vh", "overflowY": "auto"}),
            dbc.Col(
                dcc.Graph(
                    id="pd-graph",
                    figure=_build_figure(cfg, df, params, scalar_obs) if not df.empty
                           else _msg_fig("No data — add data sources to this plot."),
                    config={"displayModeBar": True,
                            "toImageButtonOptions": {"format": "png", "scale": 2,
                                                     "filename": plot.name}},
                    style={"height": f"{graph_height}px"},
                ),
                width=9,
            ),
        ]),

        # Stores
        dcc.Store(id="pd-plot-id",     data=plot_id),
        dcc.Store(id="pd-config-store", data=cfg),
        dcc.Store(id="pd-sync-dummy",  data=None),
        dcc.Location(id="pd-nav", refresh=True),

        # Delete modal
        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle("Delete plot?")),
            dbc.ModalBody([
                f'Delete the named plot "{plot.name}"? ',
                html.Span("This only removes the saved plot configuration. "
                          "No sweeps, runs, or data are deleted.",
                          className="text-muted"),
            ]),
            dbc.ModalFooter([
                dbc.Button("Cancel", id="pd-cancel-delete-btn",
                           color="secondary", outline=True, size="sm"),
                dbc.Button("Delete", id="pd-confirm-delete-btn",
                           color="danger", size="sm"),
            ]),
        ], id="pd-delete-modal", is_open=False),
    ])


# ── Callbacks ─────────────────────────────────────────────────────────────────

@callback(
    Output("pd-config-store", "data"),
    Input("pd-plot-type",   "value"),
    Input("pd-x-axis",      "value"),
    Input("pd-y-axis",      "value"),
    Input("pd-y-multi",     "value"),
    Input("pd-y2-axis",     "value"),
    Input("pd-color",       "value"),
    Input("pd-x-scale",     "value"),
    Input("pd-y-scale",     "value"),
    Input("pd-colorscale",  "value"),
    Input("pd-height",      "value"),
    Input("pd-filter-expr", "value"),
    Input("pd-note",        "value"),
    State("pd-config-store", "data"),
    prevent_initial_call=True,
)
def update_pd_config(pt, x, y, y_multi, y2, color, x_scale, y_scale,
                     colorscale, height, filter_expr, note, current):
    cfg = dict(current or {})
    cfg.update({
        "plot_type":   pt          or "scatter",
        "x":           x           or "",
        "y":           y           or "",
        "y_multi":     y_multi     or [],
        "y2":          y2          or "",
        "color":       color       or "",
        "x_scale":     x_scale     or "linear",
        "y_scale":     y_scale     or "linear",
        "colorscale":  colorscale  or "Viridis",
        "height":      height,
        "filter_expr": filter_expr or "",
        "note":        note        or "",
    })
    return cfg


@callback(
    Output("pd-graph", "figure"),
    Output("pd-graph", "style"),
    Input("pd-config-store", "data"),
    State("pd-plot-id", "data"),
    prevent_initial_call=False,
)
def render_pd_figure(cfg, plot_id):
    if not cfg or not plot_id or not state.store:
        return _msg_fig("No data"), {"height": "420px"}
    plot = state.store.get_named_plot(plot_id)
    if not plot:
        return _msg_fig("Plot not found"), {"height": "420px"}
    df, params, scalar_obs = _load_plot_df(plot.id)
    fig = _build_figure(cfg, df, params, scalar_obs) if not df.empty \
        else _msg_fig("No data sources — pin this plot from a sweep or run page to add one.")
    raw_h = cfg.get("height", _AR_DEFAULT)
    try:
        raw_h = float(raw_h)
    except (TypeError, ValueError):
        raw_h = _AR_DEFAULT
    aspect_ratio = raw_h if raw_h <= 4.0 else round(raw_h / _REF_WIDTH, 4)
    height_px = max(300, int(aspect_ratio * _REF_WIDTH))
    return fig, {"height": f"{height_px}px"}


@callback(
    Output("pd-sync-dummy", "data"),
    Output("pd-page-title", "children"),
    Input("pd-config-store", "data"),
    Input("pd-name", "value"),
    State("pd-plot-id", "data"),
    prevent_initial_call=True,
)
def sync_pd_to_db(cfg, name, plot_id):
    if not plot_id or not state.store:
        return dash.no_update, dash.no_update
    plot = state.store.get_named_plot(plot_id)
    if not plot:
        return dash.no_update, dash.no_update
    new_name = (name or "").strip() or plot.name
    new_cfg  = cfg or json.loads(plot.config_json)
    try:
        state.store.upsert_named_plot(
            catalogue_id=state.catalogue_id,
            name=new_name, config=new_cfg,
            bookmarked=plot.bookmarked, uuid=plot_id,
        )
    except Exception:
        pass
    pt = new_cfg.get("plot_type", "scatter")
    title = [
        new_name,
        html.Span("  "),
        dbc.Badge(pt.replace("_", " "), color="secondary", pill=True, className="align-middle"),
        *([html.Span(" 📌", className="text-warning ms-2")] if plot.bookmarked else []),
    ]
    return dash.no_update, title


@callback(
    Output("pd-delete-modal", "is_open"),
    Input("pd-delete-btn",        "n_clicks"),
    Input("pd-cancel-delete-btn", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_delete_modal(open_n, cancel_n):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update
    return ctx.triggered_id == "pd-delete-btn"


@callback(
    Output("pd-nav", "href"),
    Input("pd-confirm-delete-btn", "n_clicks"),
    State("pd-plot-id", "data"),
    prevent_initial_call=True,
)
def confirm_delete(n, plot_id):
    if not n or not plot_id or not state.store:
        return dash.no_update
    state.store.delete_named_plot(plot_id)
    return "/plots"


def _render_refs_list(plot_uuid: str) -> dbc.ListGroup:
    """Re-render the data-sources list group for a plot identified by UUID."""
    if not state.store:
        return dbc.ListGroup([], flush=True, className="mb-2")
    plot = state.store.get_named_plot(plot_uuid)
    if plot is None:
        return dbc.ListGroup([], flush=True, className="mb-2")
    refs = state.store.list_plot_refs(plot.id)
    items = [
        dbc.ListGroupItem(_ref_badge(ref), className="py-2 px-3") for ref in refs
    ] or [dbc.ListGroupItem(
        html.Small("No data sources yet", className="text-muted"),
        className="py-2 px-3",
    )]
    return dbc.ListGroup(items, flush=True, className="mb-2")


@callback(
    Output("pd-refs-list",    "children"),
    Output("pd-config-store", "data", allow_duplicate=True),
    Input({"type": "remove-ref-btn", "index": dash.ALL}, "n_clicks"),
    State("pd-plot-id", "data"),
    State("pd-config-store", "data"),
    prevent_initial_call=True,
)
def remove_ref_from_plot(remove_ns, plot_id, cfg):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update, dash.no_update
    tid = ctx.triggered_id
    if not isinstance(tid, dict) or tid.get("type") != "remove-ref-btn":
        return dash.no_update, dash.no_update
    ref_id = tid["index"]
    if state.store:
        state.store.remove_plot_ref(ref_id)
    # Reload graph data by bumping config store (triggers render_pd_figure)
    return _render_refs_list(plot_id), dict(cfg or {})
