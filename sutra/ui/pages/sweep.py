from __future__ import annotations

import hashlib
import json as _json
from collections import Counter

import dash
import dash_bootstrap_components as dbc
import dash_ag_grid as dag
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, callback, clientside_callback, dcc, html

from sutra.ui import state
from sutra.ui.callbacks import _copy_btn
from sutra.ui.plot_utils import (
    _PLOT_TYPES, _COLORSCALES, _SCALES, _HEIGHTS,
    _AR_DEFAULT, _AR_MIN, _AR_MAX, _AR_MARKS, _REF_WIDTH,
    _default_card, _build_figure, _build_overlay_figure,
    _build_trellis_figure, _build_field2d_figure, _msg_fig, _auto_name,
    _apply_user_vars,
    _card_to_template, _template_to_card, _validate_card, _clean_card_refs,
)

dash.register_page(__name__, path_template="/sweep/<sweep_id>", title="Sutra · Sweep")

# ── Constants ─────────────────────────────────────────────────────────────────

_STATUS_COLOR = {
    "completed": "success",
    "harvested": "success",
    "running": "primary",
    "submitted": "info",
    "failed": "danger",
    "pending": "secondary",
}

_STAT_LABELS = ["mean", "median", "min", "max", "std"]

_STAT_FN = {
    "mean":   np.mean,
    "median": np.median,
    "min":    np.min,
    "max":    np.max,
    "std":    np.std,
}


# ── Layout ────────────────────────────────────────────────────────────────────

def layout(sweep_id: str | None = None, **_kwargs):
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
    scalar_obs    = [o.name for o in observables if o.dtype.value == "scalar"]
    array_obs     = [o.name for o in observables if o.dtype.value == "array_1d"]
    array_2d_obs  = [o.name for o in observables if o.dtype.value == "array_2d"]
    visual_obs    = [o for o in observables if o.dtype.value in ("image", "video")]
    params = list(sweep.parameter_schema.keys())

    initial_store = _make_initial_store(sid, params, scalar_obs, array_obs, array_2d_obs)

    _num_fmt = {"function": "params.value == null ? '—' : typeof params.value === 'number' ? parseFloat(params.value.toPrecision(5)).toString() : String(params.value)"}
    _status_style = {"function": "({'completed':{backgroundColor:'#198754',color:'white',borderRadius:'4px',padding:'1px 5px'},'harvested':{backgroundColor:'#198754',color:'white',borderRadius:'4px',padding:'1px 5px'},'running':{backgroundColor:'#0d6efd',color:'white',borderRadius:'4px',padding:'1px 5px'},'submitted':{backgroundColor:'#0dcaf0',color:'#000',borderRadius:'4px',padding:'1px 5px'},'failed':{backgroundColor:'#dc3545',color:'white',borderRadius:'4px',padding:'1px 5px'},'pending':{backgroundColor:'#6c757d',color:'white',borderRadius:'4px',padding:'1px 5px'}})[params.value] || {}"}
    _range_filter_params = {
        "filterOptions": ["inRange", "greaterThan", "lessThan", "equals", "blank", "notBlank"],
        "defaultOption": "inRange",
        "inRangeInclusive": True,
    }

    # Determine which params are numeric from the schema
    schema = sweep.parameter_schema
    numeric_params = {p for p in params if schema.get(p) and all(isinstance(v, (int, float)) for v in schema[p])}

    col_defs = [
        {
            "field": "_bookmarked", "headerName": "★", "width": 50,
            "pinned": "left", "sortable": True, "resizable": False,
            "filter": "agNumberColumnFilter", "floatingFilter": False,
            "cellStyle": {"function": "params.value ? {color:'#f0ad4e',cursor:'pointer',textAlign:'center',fontSize:'1rem'} : {color:'#adb5bd',cursor:'pointer',textAlign:'center',fontSize:'1rem'}"},
            "valueFormatter": {"function": "params.value ? '★' : '☆'"},
        },
        {
            "field": "run_uuid", "headerName": "UUID", "width": 200,
            "pinned": "left", "filter": "agTextColumnFilter",
            "checkboxSelection": True, "headerCheckboxSelection": True,
        },
        {
            "field": "_run_href", "headerName": "↗", "width": 44,
            "pinned": "left", "sortable": False, "filter": False, "floatingFilter": False,
            "resizable": False, "cellRenderer": "RunLink",
            "cellStyle": {"textAlign": "center"},
        },
        {
            "field": "status", "headerName": "Status", "width": 115,
            "filter": "agSetColumnFilter", "cellStyle": _status_style,
        },
        {
            "field": "_duration", "headerName": "Duration", "width": 100,
            "filter": "agNumberColumnFilter", "filterParams": _range_filter_params,
            "valueFormatter": {"function": "params.value == null ? '—' : params.value < 60 ? params.value.toFixed(1)+'s' : Math.floor(params.value/60)+'m '+String(Math.floor(params.value%60)).padStart(2,'0')+'s'"},
        },
        *[
            {
                "colId": p, "headerName": p, "width": 120,
                "filter": "agNumberColumnFilter" if p in numeric_params else "agSetColumnFilter",
                **( {"filterParams": _range_filter_params} if p in numeric_params else {} ),
                "valueGetter": {"function": f"params.data['{p}']"},
                "valueFormatter": _num_fmt,
            }
            for p in params
        ],
        *[
            {
                "colId": o, "headerName": o, "width": 130,
                "filter": "agNumberColumnFilter", "filterParams": _range_filter_params,
                "valueGetter": {"function": f"params.data['{o}']"},
                "valueFormatter": _num_fmt,
            }
            for o in scalar_obs
        ],
        {"field": "_tags_str",  "headerName": "Tags",  "width": 160},
        {"field": "_files_str", "headerName": "Files", "width": 160},
        {"field": "_uuid",  "headerName": "UUID",  "width": 300, "hide": True},
        {"field": "_notes", "headerName": "Notes", "width": 200, "hide": True},
    ]

    optional_cols = (
        [{"label": "Duration", "value": "_duration"}]
        + [{"label": p, "value": p} for p in params]
        + [{"label": o, "value": o} for o in scalar_obs]
        + [
            {"label": "Tags",  "value": "_tags_str"},
            {"label": "Files", "value": "_files_str"},
            {"label": "UUID",  "value": "_uuid"},
            {"label": "Notes", "value": "_notes"},
        ]
    )
    default_visible = ["_duration"] + params + scalar_obs + ["_tags_str", "_files_str"]

    runs_pane = [
        html.Div(id="status-area", className="mb-2"),
        dbc.Row([
            dbc.Col(
                html.Div([
                    dcc.Download(id="sweep-export-csv"),
                    dbc.InputGroup([
                        dbc.InputGroupText("🔍", className="py-0 px-2 small"),
                        dcc.Input(
                            id="run-list-search",
                            placeholder="Quick filter all columns…",
                            debounce=False,
                            className="form-control form-control-sm",
                        ),
                    ], size="sm"),
                    dbc.Button("↓ CSV", id="sweep-export-btn", size="sm",
                               color="secondary", outline=True, className="ms-2"),
                ], className="d-flex align-items-center"),
                width=4,
            ),
            dbc.Col(
                html.Div([
                    html.Small("Stats: ", className="text-muted me-1"),
                    dcc.Checklist(
                        id="stats-select",
                        options=[{"label": s, "value": s} for s in _STAT_LABELS],
                        value=[],
                        inline=True,
                        inputClassName="me-1 ms-2",
                        labelClassName="me-1 small",
                        className="d-inline",
                    ),
                ], className="d-flex align-items-center"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("⊞ Columns", id="toggle-cols-btn", size="sm",
                           color="secondary", outline=True),
                width="auto", className="ms-auto",
            ),
            dbc.Col(
                html.Div([
                    dbc.Button("◻ Selected", id="toggle-selected-btn", size="sm",
                               color="primary", outline=True),
                    dbc.Button("⇄ Diff", id="run-diff-btn", size="sm", color="info",
                               outline=True, className="ms-1", n_clicks=0,
                               style={"display": "none"}),
                ], className="d-flex align-items-center"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("☆ Bookmarks", id="toggle-bookmarks-btn", size="sm",
                           color="warning", outline=True),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("📝 Notes", id="toggle-notes-btn", size="sm",
                           color="info", outline=True),
                width="auto",
            ),
        ], align="center", className="mb-2 g-2"),

        dbc.Collapse(
            dbc.Card(dbc.CardBody(
                dcc.Checklist(
                    id="col-visibility-checklist",
                    options=optional_cols,
                    value=default_visible,
                    inline=True,
                    inputClassName="me-1 ms-3",
                    labelClassName="me-2 small",
                ),
            className="py-2 px-1"), className="mb-2"),
            id="cols-collapse", is_open=False,
        ),

        dag.AgGrid(
            id="runs-grid",
            columnDefs=col_defs,
            rowData=[],
            getRowId="params.data.run_uuid",
            defaultColDef={"sortable": True, "resizable": True, "filter": True, "floatingFilter": False},
            dashGridOptions={
                "rowSelection": "multiple",
                "suppressRowClickSelection": False,
                "animateRows": False,
                "rowHeight": 34,
                "pagination": True,
                "paginationPageSize": 25,
                "paginationPageSizeSelector": [10, 25, 50, 100, 250],
                "domLayout": "autoHeight",
            },
            style={},
            className="ag-theme-balham",
        ),
        dbc.Collapse(
            dbc.Card(dbc.CardBody([
                html.Span(id="bulk-selected-count", className="me-3 text-muted small"),
                dbc.Button("🗑 Delete", id="bulk-delete-btn", color="danger", size="sm", outline=True, className="me-1"),
                dbc.InputGroup([
                    dbc.Input(id="bulk-tag-input", placeholder="key=value", size="sm"),
                    dbc.Button("＋ Tag", id="bulk-tag-btn", color="secondary", size="sm", outline=True),
                ], size="sm", className="d-inline-flex me-2", style={"width": "220px"}),
                dbc.Select(id="bulk-status-select", options=[
                    {"label": "Mark pending",   "value": "pending"},
                    {"label": "Mark running",   "value": "running"},
                    {"label": "Mark completed", "value": "completed"},
                    {"label": "Mark failed",    "value": "failed"},
                ], size="sm", placeholder="Mark as...", style={"width": "140px", "display": "inline-block"}),
                dbc.Button("Apply", id="bulk-status-btn", color="primary", size="sm", outline=True, className="ms-1"),
                dbc.Modal([
                    dbc.ModalHeader("Delete runs"),
                    dbc.ModalBody(html.Span(id="bulk-delete-confirm-msg")),
                    dbc.ModalFooter([
                        dbc.Button("Cancel", id="bulk-delete-cancel-btn", color="secondary", size="sm"),
                        dbc.Button("Delete", id="bulk-delete-confirm-btn", color="danger", size="sm"),
                    ]),
                ], id="bulk-delete-modal", is_open=False),
            ], className="d-flex align-items-center flex-wrap gap-2"), className="mb-2"),
            id="bulk-actions-collapse", is_open=False,
        ),
    ]

    plots_pane = [
        dbc.Row([
            dbc.Col(
                dbc.Button("＋ Add plot", id="add-plot-btn", size="sm",
                           color="primary", outline=True),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("↺ Reset plots", id="reset-sweep-plots-btn", size="sm",
                           color="secondary", outline=True),
                width="auto",
            ),
            # ghost — keeps add-all-arrays-btn in DOM so its Input never goes missing
            html.Div(dbc.Button(id="add-all-arrays-btn", style={"display": "none"}),
                     style={"display": "none"}),
            dbc.Col(
                dbc.RadioItems(
                    id="layout-cols-select",
                    options=[
                        {"label": "1 col",  "value": 1},
                        {"label": "2 cols", "value": 2},
                    ],
                    value=1,
                    inline=True,
                    inputClassName="me-1",
                    className="small",
                ),
                width="auto", className="ms-auto",
            ),
        ], align="center", className="mb-2"),

        html.Div(id="plot-cards-area"),
    ]

    # ── All Arrays pane ──────────────────────────────────────────────────
    initial_uvars = state.store.get_user_vars(sid)
    uvar_names_layout = [v["name"] for v in initial_uvars if v.get("name") and v.get("expr")]
    param_opts_aa = [{"label": p, "value": p}
                     for p in params + [n for n in uvar_names_layout if n not in params]]
    _none_opt = [{"label": "— none —", "value": ""}]
    all_arrays_pane = [
        dcc.Store(id="all-arrays-view", data="overlay"),
        # ── top toolbar ──────────────────────────────────────────────────
        dbc.Row([
            dbc.Col([
                dbc.ButtonGroup([
                    dbc.Button("Overlay", id="all-arrays-view-overlay", size="sm",
                               color="primary", outline=False, n_clicks=0),
                    dbc.Button("Trellis", id="all-arrays-view-trellis", size="sm",
                               color="primary", outline=True,  n_clicks=0),
                ]),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                html.Small("Filter", className="text-muted me-1"),
                dbc.Input(
                    id="all-arrays-filter",
                    placeholder="e.g. Re > 1e5",
                    size="sm", debounce=True,
                    style={"width": "240px", "fontFamily": "var(--bs-font-monospace)"},
                ),
            ], width="auto", className="d-flex align-items-center"),
        ], align="center", className="mb-2 g-2"),
        # ── overlay-mode controls ─────────────────────────────────────────
        dbc.Row([
            dbc.Col([
                html.Small("Color by", className="text-muted me-1"),
                dcc.Dropdown(
                    id="all-arrays-color",
                    options=_none_opt + param_opts_aa,
                    value="", clearable=True,
                    style={"width": "180px", "display": "inline-block",
                           "verticalAlign": "middle"},
                ),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                html.Small("X scale", className="text-muted me-1"),
                dcc.RadioItems(
                    id="all-arrays-overlay-xscale",
                    options=[{"label": "linear", "value": "linear"},
                             {"label": "log", "value": "log"}],
                    value="linear", inline=True,
                    inputClassName="me-1", className="small",
                ),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                html.Small("Y scale", className="text-muted me-1"),
                dcc.RadioItems(
                    id="all-arrays-overlay-yscale",
                    options=[{"label": "linear", "value": "linear"},
                             {"label": "log", "value": "log"}],
                    value="linear", inline=True,
                    inputClassName="me-1", className="small",
                ),
            ], width="auto", className="d-flex align-items-center"),
        ], id="all-arrays-overlay-ctrls", align="center", className="mb-3 g-2"),
        # ── trellis-mode controls ─────────────────────────────────────────
        dbc.Row([
            # Row axis
            dbc.Col([
                html.Small("Row", className="text-muted me-1"),
                dbc.Input(id="all-arrays-rows", type="text", debounce=True,
                          placeholder="param or expression",
                          size="sm", style={"width": "170px",
                                            "fontFamily": "var(--bs-font-monospace)"}),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                dbc.Input(id="all-arrays-row-bins", type="number",
                          min=0, max=50, step=1, value=0, debounce=True,
                          placeholder="bins", size="sm", style={"width": "56px"}),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                dbc.Checklist(id="all-arrays-row-log",
                              options=[{"label": "log", "value": "log"}],
                              value=[], switch=False, inline=True,
                              className="small"),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col(html.Div("│", className="text-muted"), width="auto",
                    className="d-flex align-items-center"),
            # Col axis
            dbc.Col([
                html.Small("Col", className="text-muted me-1"),
                dbc.Input(id="all-arrays-cols", type="text", debounce=True,
                          placeholder="param or expression",
                          size="sm", style={"width": "170px",
                                            "fontFamily": "var(--bs-font-monospace)"}),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                dbc.Input(id="all-arrays-col-bins", type="number",
                          min=0, max=50, step=1, value=0, debounce=True,
                          placeholder="bins", size="sm", style={"width": "56px"}),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                dbc.Checklist(id="all-arrays-col-log",
                              options=[{"label": "log", "value": "log"}],
                              value=[], switch=False, inline=True,
                              className="small"),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col(html.Div("│", className="text-muted"), width="auto",
                    className="d-flex align-items-center"),
            # Color + max page size
            dbc.Col([
                html.Small("Color", className="text-muted me-1"),
                dcc.Dropdown(
                    id="all-arrays-trellis-color",
                    options=_none_opt + param_opts_aa,
                    value="", clearable=True,
                    style={"width": "140px", "display": "inline-block",
                           "verticalAlign": "middle"},
                ),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                html.Small("Max", className="text-muted me-1"),
                dbc.Input(id="all-arrays-max-rows", type="number",
                          min=1, max=20, step=1, value=5, debounce=True,
                          size="sm", style={"width": "52px"}),
                html.Small("×", className="text-muted mx-1"),
                dbc.Input(id="all-arrays-max-cols", type="number",
                          min=1, max=20, step=1, value=6, debounce=True,
                          size="sm", style={"width": "52px"}),
            ], width="auto", className="d-flex align-items-center"),
        ], id="all-arrays-trellis-ctrls", align="center",
           className="mb-2 g-2", style={"display": "none"}),
        # ── pagination bar (trellis) ──────────────────────────────────────
        dcc.Store(id="all-arrays-row-page", data=0),
        dcc.Store(id="all-arrays-col-page", data=0),
        dcc.Store(id="all-arrays-page-meta", data={"nr": 1, "nc": 1}),
        dbc.Row([
            dbc.Col([
                dbc.ButtonGroup([
                    dbc.Button("←", id="all-arrays-row-prev", size="sm",
                               color="secondary", outline=True, n_clicks=0),
                    dbc.Button(id="all-arrays-row-page-label", size="sm",
                               color="secondary", outline=True, disabled=True,
                               style={"minWidth": "80px"}),
                    dbc.Button("→", id="all-arrays-row-next", size="sm",
                               color="secondary", outline=True, n_clicks=0),
                ]),
            ], width="auto", className="d-flex align-items-center"),
            dbc.Col([
                dbc.ButtonGroup([
                    dbc.Button("←", id="all-arrays-col-prev", size="sm",
                               color="secondary", outline=True, n_clicks=0),
                    dbc.Button(id="all-arrays-col-page-label", size="sm",
                               color="secondary", outline=True, disabled=True,
                               style={"minWidth": "80px"}),
                    dbc.Button("→", id="all-arrays-col-next", size="sm",
                               color="secondary", outline=True, n_clicks=0),
                ]),
            ], width="auto", className="d-flex align-items-center"),
        ], id="all-arrays-pagination", align="center",
           className="mb-3 g-2", style={"display": "none"}),
        html.Div(id="all-arrays-content"),
    ] if array_obs else [
        dbc.Alert("No 1-D array observables declared for this sweep.",
                  color="secondary", className="py-2"),
        html.Div([  # ghosts so IDs always exist for callbacks
            dcc.Store(id="all-arrays-view",       data="overlay"),
            dcc.Store(id="all-arrays-row-page",   data=0),
            dcc.Store(id="all-arrays-col-page",   data=0),
            dcc.Store(id="all-arrays-page-meta",  data={"nr": 1, "nc": 1}),
            dcc.Dropdown(id="all-arrays-color",          style={"display": "none"}),
            dcc.Dropdown(id="all-arrays-trellis-color",  style={"display": "none"}),
            dcc.RadioItems(id="all-arrays-overlay-xscale", options=[], value="linear"),
            dcc.RadioItems(id="all-arrays-overlay-yscale", options=[], value="linear"),
            dbc.Input(id="all-arrays-filter",            style={"display": "none"}),
            dbc.Input(id="all-arrays-rows",              style={"display": "none"}),
            dbc.Input(id="all-arrays-row-bins",          style={"display": "none"}),
            dbc.Input(id="all-arrays-cols",              style={"display": "none"}),
            dbc.Input(id="all-arrays-col-bins",          style={"display": "none"}),
            dbc.Input(id="all-arrays-max-rows",          style={"display": "none"}),
            dbc.Input(id="all-arrays-max-cols",          style={"display": "none"}),
            dbc.Checklist(id="all-arrays-row-log",       options=[], value=[]),
            dbc.Checklist(id="all-arrays-col-log",       options=[], value=[]),
            dbc.Button(id="all-arrays-view-overlay",     style={"display": "none"}),
            dbc.Button(id="all-arrays-view-trellis",     style={"display": "none"}),
            dbc.Button(id="all-arrays-row-prev",         style={"display": "none"}),
            dbc.Button(id="all-arrays-row-next",         style={"display": "none"}),
            dbc.Button(id="all-arrays-col-prev",         style={"display": "none"}),
            dbc.Button(id="all-arrays-col-next",         style={"display": "none"}),
            dbc.Button(id="all-arrays-row-page-label",   style={"display": "none"}),
            dbc.Button(id="all-arrays-col-page-label",   style={"display": "none"}),
            html.Div(id="all-arrays-overlay-ctrls"),
            html.Div(id="all-arrays-trellis-ctrls"),
            html.Div(id="all-arrays-pagination"),
            html.Div(id="all-arrays-content"),
        ], style={"display": "none"}),
    ]

    # ── Array Compare pane — link to the dedicated compare page ──────────
    compare_href = f"/compare/{sweep.uuid}"
    array_compare_pane = [
        dbc.Card(dbc.CardBody([
            html.H6("Array comparison", className="mb-1"),
            html.P(
                "Overlay all runs on one axis or split into a trellis grid — "
                "with X-axis selection, color-by, and style-by controls.",
                className="text-muted small mb-3",
            ),
            dbc.Button(
                "Open Array Compare →",
                href=compare_href,
                external_link=False,
                color="primary",
                outline=True,
                size="sm",
            ),
        ]), className="mt-2 shadow-sm", style={"maxWidth": "480px"}),
    ]

    # ── Compare pane (visual observables) ────────────────────────────────
    compare_pane = [
        dbc.Row([
            dbc.Col(
                dcc.Dropdown(
                    id="compare-obs-select",
                    options=[
                        {"label": f"{o.name} ({o.dtype.value})", "value": o.name}
                        for o in visual_obs
                    ],
                    placeholder="Select a visual observable…",
                    clearable=True,
                    className="small",
                ),
                md=6,
            ),
        ], className="mb-3"),
        html.Div(id="compare-grid"),
    ] if visual_obs else [
        dbc.Alert(
            "No image or video observables declared for this sweep.",
            color="secondary", className="py-2",
        )
    ]

    return html.Div([
        dbc.Breadcrumb(items=[
            {"label": "Home", "href": "/"},
            {"label": sweep.name, "active": True},
        ], className="mb-1"),
        dbc.Row([
            dbc.Col(html.H4(sweep.name, className="mb-0"), width="auto"),
            dbc.Col(
                html.Span([
                    html.Small(sweep.uuid, className="font-monospace text-muted",
                               title="Sweep UUID"),
                    _copy_btn(sweep.uuid, "Copy sweep UUID"),
                ]),
                width="auto", className="align-self-center ms-2",
            ),
        ], align="center", className="mb-0"),
        dbc.Textarea(
            id="sweep-desc-input",
            value=sweep.description or "",
            placeholder="Add a description…",
            debounce=True,
            rows=2,
            style={"resize": "vertical", "fontSize": "0.82rem",
                   "color": "var(--bs-secondary)", "border": "none",
                   "background": "transparent", "padding": "2px 0",
                   "width": "100%"},
            className="mb-0 p-0",
        ),

        dcc.Store(id="sweep-id-store",    data=sid),
        dcc.Store(id="plot-cards-store",  data=initial_store, storage_type="local"),
        dcc.Store(id="user-vars-store",   data=state.store.get_user_vars(sid)),
        dcc.Store(id="run-sort-store",    data={"col": None, "asc": True}),
        dcc.Store(id="preset-save-source", data="layout"),
        dcc.Store(id="sweep-live-scalar-store", data=None),
        dcc.Interval(id="sweep-interval", interval=5_000, n_intervals=0),
        # Ghost components for compare tab when no visual observables exist
        *([] if visual_obs else [
            html.Div(dcc.Dropdown(id="compare-obs-select"), style={"display": "none"}),
            html.Div(id="compare-grid", style={"display": "none"}),
        ]),

        # ── Derived variables panel ───────────────────────────────────────
        dbc.Row([
            dbc.Col([
                dbc.Button(
                    "⟨ƒ⟩ Derived variables",
                    id="user-vars-toggle",
                    color="link", size="sm",
                    className="text-muted p-0 text-decoration-none",
                    n_clicks=0,
                ),
            ], width="auto"),
        ], className="mt-1 mb-0"),
        dbc.Collapse(
            dbc.Card(dbc.CardBody([
                html.Div(id="user-vars-rows"),
                dbc.Button("+ Add variable", id="user-vars-add", size="sm",
                           color="secondary", outline=True, n_clicks=0,
                           className="mt-2"),
                html.Small(
                    "Variables are available in all dropdowns, "
                    "trellis row/col fields, and filter expressions.",
                    className="text-muted d-block mt-2",
                ),
            ], className="py-2 px-3"), className="mt-1 mb-2"),
            id="user-vars-collapse", is_open=False,
        ),

        html.Hr(),

        dbc.Tabs([
            dbc.Tab(runs_pane,          label="Runs",          tab_id="tab-runs",          className="pt-3"),
            dbc.Tab(plots_pane,         label="Plots",         tab_id="tab-plots",         className="pt-3"),
            dbc.Tab(all_arrays_pane,    label="All Arrays",    tab_id="tab-all-arrays",    className="pt-3"),
            dbc.Tab(array_compare_pane, label="Array Compare", tab_id="tab-compare-arrays",className="pt-3"),
            *([] if not visual_obs else [
                dbc.Tab(compare_pane, label="Compare", tab_id="tab-compare", className="pt-3"),
            ]),
            dbc.Tab(html.Div(id="sweep-named-plots-content"), label="Named plots", tab_id="tab-named-plots", className="pt-3"),
            dbc.Tab(html.Div(id="coverage-tab-content"), label="Coverage", tab_id="tab-coverage", className="pt-3"),
        ], id="sweep-tabs", active_tab="tab-runs"),

        # ── Save-preset modal ─────────────────────────────────────────────
        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle("Save layout as preset")),
            dbc.ModalBody([
                dbc.Label("Preset name", className="small fw-bold"),
                dbc.Input(id="preset-name-input",
                          placeholder="e.g. Re sweep overview",
                          debounce=False),
                html.Div(id="preset-save-feedback", className="mt-2 small"),
            ]),
            dbc.ModalFooter([
                dbc.Button("Cancel", id="cancel-save-preset-btn",
                           color="secondary", outline=True, size="sm"),
                dbc.Button("Save", id="confirm-save-preset-btn",
                           color="primary", size="sm"),
            ]),
        ], id="save-preset-modal", is_open=False),

        # Datalist for column-name autocomplete (formula + filter inputs)
        html.Datalist(id="sweep-cols-datalist", children=[]),
        dcc.Store(id="expr-errors-store", data={}),
        dcc.Store(id="bookmark-refresh-trigger", data=0),
        dcc.Store(id="show-bookmarks-store", data=False),
        dcc.Store(id="show-notes-store", data=False),
        dcc.Store(id="runs-filter-store", data={}, storage_type="local"),
        dcc.Store(id="sweep-popout-trigger", data=None),
        dcc.Store(id="bookmark-sync-store", data=None),
        dcc.Store(id="show-selected-store", data=False),
        dcc.Store(id="selected-run-ids-store", data=[]),
        dbc.Modal([
            dbc.ModalHeader(
                dbc.ModalTitle(id="sweep-popout-title"),
                close_button=True,
            ),
            dbc.ModalBody([
                dcc.Graph(
                    id="sweep-popout-graph",
                    config={"displayModeBar": True,
                            "toImageButtonOptions": {"format": "png", "scale": 2}},
                    style={"height": "82vh"},
                ),
                html.Div(id="sweep-popout-note", className="mt-2 px-1"),
            ], className="p-1", style={"overflowY": "auto"}),
        ], id="sweep-popout-modal", fullscreen=True, is_open=False),

        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle("Run comparison"), close_button=True),
            dbc.ModalBody(html.Div(id="run-diff-body")),
        ], id="run-diff-modal", size="xl", is_open=False, scrollable=True),
    ])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_initial_store(
    sweep_id: int,
    params: list[str],
    scalar_obs: list[str],
    array_obs: list[str] | None = None,
    array_2d_obs: list[str] | None = None,
) -> dict:
    card = _default_card(0, params, scalar_obs)
    return {"next_id": 1, "cards": [card], "cols": 1,
            "sweep_id": sweep_id, "params": params, "scalar_obs": scalar_obs,
            "array_obs": array_obs or [], "array_2d_obs": array_2d_obs or []}


def _resource_color(resource_type: str) -> str:
    _MAP = {
        "stdout": "success", "stderr": "danger", "log": "warning",
        "input": "info",
        "surface_mesh": "primary", "volume_mesh": "primary",
        "solver_output": "secondary", "text": "secondary",
    }
    return _MAP.get(resource_type.lower(), "secondary")


def _named_plots_section(sweep_id: int) -> html.Div:
    """Static list of named plots that reference this sweep (rendered at layout time)."""
    if not state.store:
        return html.Div()
    plots = state.store.list_named_plots_for_sweep(sweep_id)
    if not plots:
        return html.Div(
            html.Small("No named plots reference this sweep yet. "
                       "Pin a plot card on the Plots tab to create one.",
                       className="text-muted fst-italic"),
            className="mt-2",
        )
    rows = []
    for p in plots:
        refs = state.store.list_plot_refs(p.id)
        ref_labels = []
        for ref in refs:
            if ref.sweep_id:
                sw = state.store.get_sweep(ref.sweep_id)
                ref_labels.append(html.Span(
                    sw.name if sw else f"sweep {ref.sweep_id}",
                    className="badge bg-secondary me-1 font-monospace",
                ))
            elif ref.run_ids_json:
                run_ids = _json.loads(ref.run_ids_json)
                label = ref.label or f"runs {', '.join(str(r) for r in run_ids[:3])}{'…' if len(run_ids) > 3 else ''}"
                ref_labels.append(html.Span(label, className="badge bg-info text-dark me-1 font-monospace"))
        rows.append(dbc.ListGroupItem([
            html.Div([
                html.A(
                    p.name,
                    href=f"/plots/{p.uuid}",
                    className="fw-semibold text-decoration-none me-2",
                    style={"fontFamily": "var(--bs-font-monospace)"},
                ),
                *([html.Span("📌 ", className="text-warning small")] if p.bookmarked else []),
            ], className="mb-1"),
            html.Div(ref_labels or [html.Small("no refs", className="text-muted")]),
        ], className="py-2 px-3"))
    return html.Div([
        dbc.ListGroup(rows, flush=True),
    ])


def _fmt_duration(secs: float | None) -> str:
    if secs is None:
        return "—"
    if secs < 60:
        return f"{secs:.1f}s"
    m, s = divmod(int(secs), 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


# ── Callbacks: derived variables panel ───────────────────────────────────────

@callback(
    Output("user-vars-collapse", "is_open"),
    Input("user-vars-toggle", "n_clicks"),
    State("user-vars-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_user_vars_panel(n, is_open):
    return not is_open


@callback(
    Output("user-vars-store", "data"),
    Input({"type": "uvar-name",    "index": dash.ALL}, "value"),
    Input({"type": "uvar-expr",    "index": dash.ALL}, "value"),
    Input({"type": "uvar-clipmin", "index": dash.ALL}, "value"),
    Input({"type": "uvar-clipmax", "index": dash.ALL}, "value"),
    Input({"type": "uvar-del",     "index": dash.ALL}, "n_clicks"),
    Input("user-vars-add", "n_clicks"),
    State("user-vars-store", "data"),
    prevent_initial_call=True,
)
def update_user_vars_store(names, exprs, clip_mins, clip_maxs, dels, _add, current):
    tid = dash.callback_context.triggered_id
    current = list(current or [])

    if tid == "user-vars-add":
        current.append({"name": "", "expr": "", "clip_min": None, "clip_max": None})
        return current

    if isinstance(tid, dict) and tid.get("type") == "uvar-del":
        idx = tid["index"]
        if 0 <= idx < len(current):
            current.pop(idx)
        return current

    updated = []
    for name, expr, cmin, cmax in zip(
        names or [], exprs or [], clip_mins or [], clip_maxs or []
    ):
        entry = {
            "name": (name or "").strip(),
            "expr": (expr or "").strip(),
            "clip_min": float(cmin) if cmin is not None and cmin != "" else None,
            "clip_max": float(cmax) if cmax is not None and cmax != "" else None,
        }
        updated.append(entry)
    return updated


@callback(
    Output("user-vars-rows", "children"),
    Input("user-vars-store", "data"),
    Input("expr-errors-store", "data"),
)
def render_user_vars_rows(user_vars, errors):
    errors = errors or {}
    if not user_vars:
        return html.Small("No derived variables defined yet.",
                          className="text-muted fst-italic")
    rows = []
    for i, var in enumerate(user_vars):
        name = var.get("name", "")
        err = errors.get(name)
        rows.append(html.Div([
            dbc.Row([
                dbc.Col(
                    dbc.Input(id={"type": "uvar-name", "index": i},
                              value=name, placeholder="name  (e.g. efficiency)",
                              size="sm", debounce=True,
                              style={"width": "150px",
                                     "fontFamily": "var(--bs-font-monospace)"}),
                    width="auto",
                ),
                dbc.Col(html.Small("=", className="text-muted"),
                        width="auto", className="d-flex align-items-center px-1"),
                dbc.Col(
                    dbc.Input(id={"type": "uvar-expr", "index": i},
                              value=var.get("expr", ""),
                              placeholder="formula  (e.g. drag_coeff / lift_coeff)",
                              size="sm", debounce=True,
                              list="sweep-cols-datalist",
                              style={"width": "300px",
                                     "fontFamily": "var(--bs-font-monospace)"}),
                    width="auto",
                ),
                dbc.Col(
                    dbc.Input(id={"type": "uvar-clipmin", "index": i},
                              value=var.get("clip_min"), placeholder="clip min",
                              type="number", size="sm", debounce=True,
                              style={"width": "88px"}),
                    width="auto",
                ),
                dbc.Col(
                    dbc.Input(id={"type": "uvar-clipmax", "index": i},
                              value=var.get("clip_max"), placeholder="clip max",
                              type="number", size="sm", debounce=True,
                              style={"width": "88px"}),
                    width="auto",
                ),
                dbc.Col(
                    dbc.Button("×", id={"type": "uvar-del", "index": i},
                               size="sm", color="secondary", outline=True,
                               n_clicks=0, className="px-2"),
                    width="auto", className="d-flex align-items-center",
                ),
            ], align="center", className="g-1"),
            *(
                [html.Div(html.Small(f"⚠ {err}", className="text-warning ms-1"),
                          className="mb-1")]
                if err else []
            ),
        ], className="mb-2"))
    return rows


@callback(
    Output("sweep-id-store", "data", allow_duplicate=True),  # dummy — side-effect only
    Input("user-vars-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def persist_user_vars(user_vars, sweep_id):
    if sweep_id and state.store:
        clean = [v for v in (user_vars or []) if v.get("name") and v.get("expr")]
        state.store.set_user_vars(int(sweep_id), clean)
    return dash.no_update


@callback(
    Output("all-arrays-color",         "options"),
    Output("all-arrays-trellis-color", "options"),
    Input("user-vars-store", "data"),
    State("plot-cards-store", "data"),
    prevent_initial_call=False,
)
def update_aa_color_options(user_vars, store_data):
    params = (store_data or {}).get("params", [])
    unames = [v["name"] for v in (user_vars or []) if v.get("name") and v.get("expr")]
    opts = ([{"label": "— none —", "value": ""}]
            + [{"label": p, "value": p} for p in params + [n for n in unames if n not in params]])
    return opts, opts


# ── Callbacks: persist active tab ────────────────────────────────────────────

@callback(
    Output("sweep-tabs", "active_tab"),
    Input("sweep-tab-pref", "data"),
)
def restore_sweep_tab(pref):
    return pref or "tab-runs"


@callback(
    Output("sweep-tab-pref", "data"),
    Input("sweep-tabs", "active_tab"),
    prevent_initial_call=True,
)
def save_sweep_tab(active_tab):
    return active_tab


# ── Callback: named plots tab ─────────────────────────────────────────────────

@callback(
    Output("sweep-named-plots-content", "children"),
    Input("sweep-tabs", "active_tab"),
    Input("plot-cards-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=False,
)
def refresh_named_plots(_tab, _store, sweep_id):
    if not sweep_id or not state.store:
        return html.Div()
    return _named_plots_section(int(sweep_id))


# ── Callbacks: all-arrays view toggle ────────────────────────────────────────

@callback(
    Output("all-arrays-view",          "data"),
    Output("all-arrays-view-overlay",  "outline"),
    Output("all-arrays-view-trellis",  "outline"),
    Output("all-arrays-overlay-ctrls", "style"),
    Output("all-arrays-trellis-ctrls", "style"),
    Output("all-arrays-row-page",      "data", allow_duplicate=True),
    Output("all-arrays-col-page",      "data", allow_duplicate=True),
    Input("all-arrays-view-overlay", "n_clicks"),
    Input("all-arrays-view-trellis", "n_clicks"),
    State("all-arrays-view", "data"),
    prevent_initial_call=True,
)
def toggle_all_arrays_view(n_ov, n_tr, current):
    view = "trellis" if dash.callback_context.triggered_id == "all-arrays-view-trellis" else "overlay"
    ov_style = {} if view == "overlay" else {"display": "none"}
    tr_style = {} if view == "trellis" else {"display": "none"}
    return view, view != "overlay", view != "trellis", ov_style, tr_style, 0, 0


# ── Callback: page navigation ─────────────────────────────────────────────────

@callback(
    Output("all-arrays-row-page", "data", allow_duplicate=True),
    Output("all-arrays-col-page", "data", allow_duplicate=True),
    Input("all-arrays-row-prev",  "n_clicks"),
    Input("all-arrays-row-next",  "n_clicks"),
    Input("all-arrays-col-prev",  "n_clicks"),
    Input("all-arrays-col-next",  "n_clicks"),
    Input("all-arrays-rows",      "value"),
    Input("all-arrays-cols",      "value"),
    Input("all-arrays-row-bins",  "value"),
    Input("all-arrays-col-bins",  "value"),
    Input("all-arrays-row-log",   "value"),
    Input("all-arrays-col-log",   "value"),
    State("all-arrays-row-page",  "data"),
    State("all-arrays-col-page",  "data"),
    State("all-arrays-page-meta", "data"),
    prevent_initial_call=True,
)
def navigate_trellis_pages(rp, rn, cp, cn,
                           _row_expr, _col_expr, _rb, _cb, _rl, _cl,
                           row_page, col_page, meta):
    tid = dash.callback_context.triggered_id
    nr = (meta or {}).get("nr", 1)
    nc = (meta or {}).get("nc", 1)
    # reset pages when axis definition changes
    if tid in ("all-arrays-rows", "all-arrays-cols",
               "all-arrays-row-bins", "all-arrays-col-bins",
               "all-arrays-row-log", "all-arrays-col-log"):
        return 0, 0
    new_rp = row_page or 0
    new_cp = col_page or 0
    if tid == "all-arrays-row-prev":
        new_rp = max(0, new_rp - 1)
    elif tid == "all-arrays-row-next":
        new_rp = min(nr - 1, new_rp + 1)
    elif tid == "all-arrays-col-prev":
        new_cp = max(0, new_cp - 1)
    elif tid == "all-arrays-col-next":
        new_cp = min(nc - 1, new_cp + 1)
    return new_rp, new_cp


clientside_callback(
    """
    function(n, is_open) {
        if (n) { return !is_open; }
        return window.dash_clientside.no_update;
    }
    """,
    Output({"type": "aa-card-collapse", "index": dash.MATCH}, "is_open"),
    Input({"type": "aa-minimize-btn",   "index": dash.MATCH}, "n_clicks"),
    State({"type": "aa-card-collapse",  "index": dash.MATCH}, "is_open"),
    prevent_initial_call=True,
)


# ── Callback: all-arrays tab ─────────────────────────────────────────────────

@callback(
    Output("all-arrays-content",        "children"),
    Output("all-arrays-page-meta",      "data"),
    Output("all-arrays-pagination",     "style"),
    Output("all-arrays-row-page-label", "children"),
    Output("all-arrays-col-page-label", "children"),
    Input("sweep-tabs",         "active_tab"),
    Input("all-arrays-view",         "data"),
    Input("all-arrays-row-page",     "data"),
    Input("all-arrays-col-page",     "data"),
    Input("all-arrays-rows",         "value"),
    Input("all-arrays-row-bins",     "value"),
    Input("all-arrays-row-log",      "value"),
    Input("all-arrays-cols",         "value"),
    Input("all-arrays-col-bins",     "value"),
    Input("all-arrays-col-log",      "value"),
    Input("all-arrays-trellis-color","value"),
    Input("all-arrays-max-rows",     "value"),
    Input("all-arrays-max-cols",     "value"),
    Input("all-arrays-color",            "value"),
    Input("all-arrays-filter",           "value"),
    Input("all-arrays-overlay-xscale",   "value"),
    Input("all-arrays-overlay-yscale",   "value"),
    Input("user-vars-store",             "data"),
    State("sweep-id-store",              "data"),
    State("plot-cards-store",            "data"),
    prevent_initial_call=True,
)
def render_all_arrays_tab(active_tab, view_mode, row_page, col_page,
                          row_expr, row_bins, row_log,
                          col_expr, col_bins, col_log,
                          trellis_color, max_rows, max_cols,
                          color_by, filter_expr,
                          overlay_xscale, overlay_yscale,
                          user_vars, sweep_id, store_data):
    _no_meta = {"nr": 1, "nc": 1}
    _hide_pager = {"display": "none"}
    _no_update_pager = dash.no_update

    if active_tab != "tab-all-arrays":
        return dash.no_update, _no_update_pager, _no_update_pager, dash.no_update, dash.no_update
    if not sweep_id or not state.store:
        return html.Div(), _no_meta, _hide_pager, "—", "—"

    array_obs = (store_data or {}).get("array_obs", [])
    if not array_obs:
        return html.Div(), _no_meta, _hide_pager, "—", "—"

    try:
        rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
        df = pd.DataFrame(rows) if rows else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()
    df, _ = _apply_user_vars(df, user_vars)

    figs = []
    final_nr = final_nc = 1

    for obs in array_obs:
        if view_mode == "trellis":
            fig, warning, nr, nc = _build_trellis_figure(
                obs, df, state.array_store,
                filter_expr=filter_expr or "",
                row_expr=row_expr or "",
                row_bins=int(row_bins or 0),
                row_log=bool(row_log),
                col_expr=col_expr or "",
                col_bins=int(col_bins or 0),
                col_log=bool(col_log),
                color_col=trellis_color or "",
                colorscale="Viridis",
                max_rows=int(max_rows or 5),
                max_cols=int(max_cols or 6),
                row_page=int(row_page or 0),
                col_page=int(col_page or 0),
            )
            final_nr, final_nc = max(final_nr, nr), max(final_nc, nc)
            card_h = fig.layout.height or 300
            extra = ([dbc.Alert(warning, color="warning",
                                className="py-1 px-2 small mb-1")]
                     if warning else [])
        else:
            cfg = {
                "array_obs": obs, "x_array_obs": "",
                "color": color_by or "",
                "colorscale": "Viridis",
                "x_scale": overlay_xscale or "linear",
                "y_scale": overlay_yscale or "linear",
                "filter_expr": filter_expr or "",
            }
            fig = _build_overlay_figure(cfg, df, state.array_store)
            card_h = 350
            extra = []

        safe_obs = obs.replace("/", "_").replace(".", "_")
        figs.append(dbc.Card([
            dbc.CardHeader(dbc.Row([
                dbc.Col(html.Span(obs, className="small font-monospace fw-semibold"),
                        className="d-flex align-items-center"),
                dbc.Col(
                    dbc.Button("−", id={"type": "aa-minimize-btn", "index": safe_obs},
                               size="sm", color="link", n_clicks=0,
                               className="py-0 px-1 text-muted float-end"),
                    width="auto",
                ),
            ], align="center", className="g-0")),
            dbc.Collapse(
                dbc.CardBody(
                    extra + [dcc.Graph(
                        figure=fig,
                        config={"displayModeBar": True,
                                "toImageButtonOptions": {"format": "png", "scale": 2,
                                                         "filename": obs}},
                        style={"height": f"{card_h}px"},
                    )],
                    className="p-1",
                ),
                id={"type": "aa-card-collapse", "index": safe_obs},
                is_open=True,
            ),
        ], className="mb-3 shadow-sm"))

    meta = {"nr": final_nr, "nc": final_nc}
    rp = int(row_page or 0)
    cp = int(col_page or 0)
    show_pager = (final_nr > 1 or final_nc > 1) and view_mode == "trellis"
    pager_style = {} if show_pager else {"display": "none"}
    row_label = f"rows {rp+1}/{final_nr}" if final_nr > 1 else "rows 1/1"
    col_label = f"cols {cp+1}/{final_nc}" if final_nc > 1 else "cols 1/1"
    return html.Div(figs), meta, pager_style, row_label, col_label


# ── Callback: status + run table ──────────────────────────────────────────────

def _build_row_data(sweep_id: int) -> tuple[list, dict]:
    runs = state.store.list_runs(sweep_id)
    counts: dict[str, int] = {}
    for r in runs:
        counts[r.status.value] = counts.get(r.status.value, 0) + 1

    scalar_rows = state.store.list_scalar_values_for_sweep(sweep_id)
    resources_by_run = state.store.list_resources_for_sweep(sweep_id)
    run_meta = {r.uuid: r for r in runs}

    row_data = []
    for row in scalar_rows:
        run_uuid = row["run_uuid"] or ""
        run = run_meta.get(run_uuid)
        duration = None
        if run and run.started_at and run.completed_at:
            duration = (run.completed_at - run.started_at).total_seconds()
        tags = (run.tags or {}) if run else {}
        files = resources_by_run.get(run.id if run else None, [])
        bookmarked = bool(getattr(run, "bookmarked", False))
        notes = (run.notes or "") if run else ""

        tags_str = ", ".join(f"{k}={v}" for k, v in tags.items()) if tags else "—"
        if files:
            type_counts = Counter(f.resource_type for f in files)
            files_str = ", ".join(
                f"{t} ×{c}" if c > 1 else t for t, c in sorted(type_counts.items())
            )
        else:
            files_str = "—"

        run_href = f"/run/{run_uuid}" if run_uuid else "#"

        r = {k: v for k, v in row.items() if not k.startswith("_")}
        r["_bookmarked"] = 1 if bookmarked else 0
        r["_duration"]   = duration
        r["_tags_str"]   = tags_str
        r["_files_str"]  = files_str
        r["_uuid"]       = run_uuid
        r["_notes"]      = notes
        r["_run_href"]   = run_href
        row_data.append(r)

    return row_data, counts


@callback(
    Output("status-area", "children"),
    Output("runs-grid", "rowData"),
    Input("bookmark-refresh-trigger", "data"),
    Input("sweep-interval", "n_intervals"),
    Input("show-selected-store", "data"),
    State("sweep-id-store", "data"),
    State("selected-run-ids-store", "data"),
    prevent_initial_call=False,
)
def update_run_grid(_bookmark_trigger, _tick, show_selected, sweep_id, selected_ids):
    if not state.store or not sweep_id:
        return "", []
    try:
        row_data, counts = _build_row_data(int(sweep_id))
    except Exception:
        return "", []

    if show_selected and selected_ids:
        selected_set = set(selected_ids)
        row_data = [r for r in row_data if r.get("run_uuid") in selected_set]

    n_total = sum(counts.values())
    badges = html.Div([
        html.Span(f"{n_total} run{'s' if n_total != 1 else ''}",
                  className="me-3 text-muted small"),
        *[
            dbc.Badge(f"{v} {k}", color=_STATUS_COLOR.get(k, "secondary"),
                      pill=True, className="me-1")
            for k, v in sorted(counts.items())
        ],
    ])
    return badges, row_data


@callback(
    Output("sweep-live-scalar-store", "data"),
    Input("sweep-interval", "n_intervals"),
    State("sweep-id-store", "data"),
    State("sweep-live-scalar-store", "data"),
    prevent_initial_call=False,
)
def update_sweep_live_scalar_store(_tick, sweep_id, current):
    """Fetch scalar data on every interval tick; only update the store when data changed."""
    if not sweep_id or not state.store:
        return dash.no_update
    try:
        rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
    except Exception:
        return dash.no_update
    sig = hashlib.md5(
        _json.dumps(rows, sort_keys=True, default=str).encode()
    ).hexdigest()[:12]
    if current and current.get("sig") == sig:
        return dash.no_update
    return {"sig": sig}


@callback(
    Output("runs-grid", "pinnedBottomRowData"),
    Input("stats-select", "value"),
    State("sweep-id-store", "data"),
    prevent_initial_call=False,
)
def update_stats_footer(stats_to_show, sweep_id):
    if not state.store or not sweep_id or not stats_to_show:
        return []
    try:
        row_data, _ = _build_row_data(int(sweep_id))
    except Exception:
        return []
    if not row_data:
        return []

    numeric_fields = [
        k for k in row_data[0]
        if not k.startswith("_") and k not in ("run_uuid", "status")
    ]
    pinned_bottom: list[dict] = []
    for stat in stats_to_show:
        fn = _STAT_FN[stat]
        stat_row: dict = {
            "run_uuid": stat, "status": "", "_bookmarked": 0,
            "_duration": None, "_tags_str": "", "_files_str": "",
            "_uuid": "", "_notes": "", "_run_href": "#",
        }
        for col in numeric_fields:
            vals = [r.get(col) for r in row_data if isinstance(r.get(col), (int, float))]
            if vals:
                try:
                    stat_row[col] = round(fn(vals), 6)
                except Exception:
                    pass
        pinned_bottom.append(stat_row)
    return pinned_bottom


# ── Callback: update plot-cards-store ─────────────────────────────────────────

@callback(
    Output("plot-cards-store", "data"),
    Input("add-plot-btn", "n_clicks"),
    Input("add-all-arrays-btn", "n_clicks"),
    Input("layout-cols-select", "value"),
    Input({"type": "remove-card-btn",       "index": dash.ALL}, "n_clicks"),
    Input({"type": "minimize-card-btn",     "index": dash.ALL}, "n_clicks"),
    Input({"type": "toggle-controls-btn",   "index": dash.ALL}, "n_clicks"),
    Input({"type": "card-note-btn",         "index": dash.ALL}, "n_clicks"),
    Input({"type": "card-bookmark-btn",     "index": dash.ALL}, "n_clicks"),
    Input({"type": "card-template-btn",     "index": dash.ALL}, "n_clicks"),
    State("plot-cards-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def update_plot_store(_add, _add_arrays, _cols_sel, _removes, _minimizes, _toggles, _note_btns, _bm_btns, _tmpl_btns, store_data, sweep_id):
    ctx = dash.callback_context
    if not ctx.triggered or store_data is None:
        return dash.no_update

    tid = ctx.triggered_id

    if tid == "layout-cols-select":
        new_cols = ctx.triggered[0]["value"] or 1
        if store_data.get("cols") == new_cols:
            return dash.no_update
        return {**store_data, "cols": new_cols}

    if tid == "add-plot-btn":
        new_id = store_data["next_id"]
        params = store_data.get("params", [])
        scalar_obs = store_data.get("scalar_obs", [])
        return {
            **store_data,
            "next_id": new_id + 1,
            "cards": store_data["cards"] + [_default_card(new_id, params, scalar_obs)],
        }

    if tid == "add-all-arrays-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        arr_obs = store_data.get("array_obs", [])
        if not arr_obs:
            return dash.no_update
        params     = store_data.get("params", [])
        scalar_obs = store_data.get("scalar_obs", [])
        next_id    = store_data["next_id"]
        new_cards  = []
        for i, obs_name in enumerate(arr_obs):
            card = _default_card(next_id + i, params, scalar_obs,
                                 controls_open=False, plot_type="array_overlay")
            card["array_obs"] = obs_name
            new_cards.append(card)
        return {
            **store_data,
            "next_id": next_id + len(new_cards),
            "cards": store_data["cards"] + new_cards,
        }

    if isinstance(tid, dict) and tid.get("type") == "card-template-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        card = next((c for c in store_data["cards"] if c["id"] == cid), None)
        if card is None or not state.store:
            return dash.no_update
        new_tmpl = not card.get("is_template", False)
        db_id    = card.get("db_id")
        ctx_prefix = f"sweep{sweep_id}_" if sweep_id else ""
        name    = card.get("name") or _auto_name(card, ctx_prefix)
        clean   = {k: v for k, v in card.items()
                   if k not in ("id", "db_id", "bookmarked", "is_template")}
        clean["name"] = name
        saved = state.store.upsert_plot_card(
            sweep_id=int(sweep_id) if sweep_id else None,
            name=name, config=clean,
            bookmarked=card.get("bookmarked", False),
            is_template=new_tmpl,
            db_id=db_id,
        )
        return {**store_data, "cards": [
            {**c, "is_template": new_tmpl, "db_id": saved.uuid}
            if c["id"] == cid else c
            for c in store_data["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "remove-card-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        return {**store_data, "cards": [c for c in store_data["cards"] if c["id"] != cid]}

    if isinstance(tid, dict) and tid.get("type") == "toggle-controls-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        updated = []
        for card in store_data["cards"]:
            if card["id"] == cid:
                card = {**card, "controls_open": not card.get("controls_open", True)}
            updated.append(card)
        return {**store_data, "cards": updated}

    if isinstance(tid, dict) and tid.get("type") == "minimize-card-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        updated = []
        for card in store_data["cards"]:
            if card["id"] == cid:
                card = {**card, "minimized": not card.get("minimized", False)}
            updated.append(card)
        return {**store_data, "cards": updated}

    if isinstance(tid, dict) and tid.get("type") == "card-note-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        return {**store_data, "cards": [
            {**c, "note_open": not c.get("note_open", False)} if c["id"] == cid else c
            for c in store_data["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "card-bookmark-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        card = next((c for c in store_data["cards"] if c["id"] == cid), None)
        if card is None or not state.store:
            return dash.no_update
        currently_bm = card.get("bookmarked", False)
        db_id = card.get("db_id")
        existing_plot = state.store.get_named_plot(db_id) if db_id else None
        if currently_bm and existing_plot:
            updated = state.store.toggle_named_plot_bookmark(db_id)
            new_bm, new_db_id = updated.bookmarked, db_id
        else:
            ctx_prefix = f"sweep{sweep_id}_" if sweep_id else ""
            name = card.get("name") or _auto_name(card, ctx_prefix)
            clean = {k: v for k, v in card.items() if k not in ("id", "db_id", "bookmarked")}
            clean["name"] = name
            saved = state.store.upsert_named_plot(
                catalogue_id=state.catalogue_id,
                name=name, config=clean, bookmarked=True, uuid=db_id,
            )
            if sweep_id:
                existing = state.store.list_plot_refs(saved.id)
                if not any(r.sweep_id == int(sweep_id) for r in existing):
                    state.store.set_plot_refs(saved.id, [
                        *({"sweep_id": r.sweep_id} if r.sweep_id else {"run_ids": _json.loads(r.run_ids_json or "[]"), "label": r.label, "aliases": _json.loads(r.aliases_json or "{}")} for r in existing),
                        {"sweep_id": int(sweep_id)},
                    ])
            new_bm, new_db_id = True, saved.uuid
        return {**store_data, "cards": [
            {**c, "bookmarked": new_bm, "db_id": new_db_id,
             "name": c.get("name") or _auto_name(c, f"sweep{sweep_id}_" if sweep_id else "")}
            if c["id"] == cid else c
            for c in store_data["cards"]
        ]}

    return dash.no_update


@callback(
    Output("plot-cards-store", "data", allow_duplicate=True),
    Input({"type": "card-ctrl", "index": dash.ALL, "ctrl": dash.ALL}, "value"),
    State("plot-cards-store", "data"),
    prevent_initial_call=True,
)
def update_card_ctrl(_ctrl_vals, store_data):
    ctx = dash.callback_context
    if not ctx.triggered or store_data is None:
        return dash.no_update
    tid = ctx.triggered_id
    if not (isinstance(tid, dict) and tid.get("type") == "card-ctrl"):
        return dash.no_update
    cid  = tid["index"]
    ctrl = tid["ctrl"]
    new_val = ctx.triggered[0]["value"]
    _list_ctrls   = ("y_multi", "overlay", "symmetric", "use_selection", "diff")
    _nullable_num = ("vmin", "vmax", "x_min", "x_max", "y_min", "y_max")
    if new_val is None:
        if ctrl in _list_ctrls:
            new_val = []
        elif ctrl not in _nullable_num:
            new_val = ""
    updated = []
    changed = False
    for card in store_data["cards"]:
        if card["id"] == cid:
            stored_val = card.get(ctrl)
            if stored_val is None and ctrl not in _nullable_num:
                stored_val = [] if ctrl in _list_ctrls else ""
            if stored_val != new_val:
                card = {**card, ctrl: new_val}
                changed = True
        updated.append(card)
    if not changed:
        return dash.no_update
    return {**store_data, "cards": updated}


# ── Callbacks: plot presets ───────────────────────────────────────────────────

@callback(
    Output("save-preset-modal", "is_open"),
    Output("preset-save-source", "data"),
    Input({"type": "save-card-preset-btn", "index": dash.ALL}, "n_clicks"),
    Input("cancel-save-preset-btn", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_save_modal(_cards, _cancel):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update, dash.no_update
    tid = ctx.triggered_id
    if tid == "cancel-save-preset-btn":
        return False, dash.no_update
    if isinstance(tid, dict) and tid.get("type") == "save-card-preset-btn":
        return True, str(tid["index"])
    return dash.no_update, dash.no_update


@callback(
    Output("plot-presets-store", "data"),
    Output("save-preset-modal", "is_open", allow_duplicate=True),
    Output("preset-save-feedback", "children"),
    Input("confirm-save-preset-btn", "n_clicks"),
    State("plot-presets-store", "data"),
    State("plot-cards-store", "data"),
    State("preset-name-input", "value"),
    State("preset-save-source", "data"),
    prevent_initial_call=True,
)
def save_preset(n_clicks, presets, cards_store, name, source):
    if not n_clicks:
        return dash.no_update, dash.no_update, dash.no_update
    name = (name or "").strip()
    if not name:
        return dash.no_update, dash.no_update, dbc.Alert(
            "Enter a name.", color="warning", className="py-1 mb-0 small",
        )
    presets = [p for p in (presets or []) if p.get("name") != name]
    all_cards = (cards_store or {}).get("cards", [])
    if source == "layout" or source is None:
        template_cards = [_card_to_template(c) for c in all_cards]
    else:
        cid = int(source)
        card = next((c for c in all_cards if c["id"] == cid), None)
        template_cards = [_card_to_template(card)] if card else []
    presets.append({"name": name, "cards": template_cards})
    return presets, False, ""


@callback(
    Output("plot-cards-store", "data", allow_duplicate=True),
    Output("preset-warnings-area", "children"),
    Input("apply-preset-btn", "n_clicks"),
    State("load-preset-select", "value"),
    State("plot-presets-store", "data"),
    State("plot-cards-store", "data"),
    prevent_initial_call=True,
)
def apply_global_preset(n_clicks, preset_name, presets, cards_store):
    if not n_clicks or not preset_name:
        return dash.no_update, dash.no_update
    preset = next((p for p in (presets or []) if p.get("name") == preset_name), None)
    if not preset:
        return dash.no_update, dash.no_update

    params = (cards_store or {}).get("params", [])
    scalar_obs = (cards_store or {}).get("scalar_obs", [])
    available = set(params + scalar_obs)
    next_id = (cards_store or {}).get("next_id", 0)

    new_cards, all_warnings = [], []
    for i, tmpl in enumerate(preset["cards"]):
        w = _validate_card(tmpl, available)
        if w:
            all_warnings.append(f"Card {i + 1}: {', '.join(w)}")
        new_cards.append(_template_to_card(_clean_card_refs(tmpl, available), next_id + i))

    new_store = {**(cards_store or {}), "next_id": next_id + len(new_cards), "cards": new_cards}
    warning_ui = dbc.Alert(
        [html.Strong("Column mismatches — "), html.Span("; ".join(all_warnings))],
        color="warning", dismissable=True, className="py-2 small mb-0",
    ) if all_warnings else ""
    return new_store, warning_ui


@callback(
    Output("plot-cards-store", "data", allow_duplicate=True),
    Input({"type": "card-preset-apply-btn", "index": dash.ALL}, "n_clicks"),
    State({"type": "card-preset-select", "index": dash.ALL}, "value"),
    State("plot-presets-store", "data"),
    State("plot-cards-store", "data"),
    prevent_initial_call=True,
)
def apply_card_preset(_n_clicks, _preset_vals, presets, cards_store):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update
    tid = ctx.triggered_id
    if not isinstance(tid, dict):
        return dash.no_update
    cid = tid["index"]

    preset_name = next(
        (s["value"] for s in ctx.states_list[0] if s["id"]["index"] == cid),
        None,
    )
    if not preset_name:
        return dash.no_update

    preset = next((p for p in (presets or []) if p["name"] == preset_name), None)
    if not preset or not preset.get("cards"):
        return dash.no_update

    params = (cards_store or {}).get("params", [])
    scalar_obs = (cards_store or {}).get("scalar_obs", [])
    available = set(params + scalar_obs)

    cleaned = _clean_card_refs(preset["cards"][0], available)
    updated = [
        {**cleaned, "id": cid} if card["id"] == cid else card
        for card in (cards_store or {}).get("cards", [])
    ]
    return {**cards_store, "cards": updated}


# ── Callbacks: plot config persistence ───────────────────────────────────────

def _merge_db_cards(store: dict, db_cards: list) -> dict:
    import json as _j
    if not db_cards:
        return store
    cards = list(store.get("cards", []))
    next_id = store.get("next_id", 1)
    by_name = {c.get("name"): i for i, c in enumerate(cards) if c.get("name")}
    for pc in db_cards:
        cfg = _j.loads(pc.config_json)
        cfg["db_id"] = pc.uuid
        cfg["bookmarked"] = pc.bookmarked
        cfg["is_template"] = pc.is_template
        if pc.name in by_name:
            cfg["id"] = cards[by_name[pc.name]]["id"]
            cards[by_name[pc.name]] = cfg
        else:
            cfg["id"] = next_id
            next_id += 1
            cards.append(cfg)
    return {**store, "cards": cards, "next_id": max(next_id, store.get("next_id", 1))}


@callback(
    Output("plot-cards-store", "data", allow_duplicate=True),
    Input("sweep-id-store", "data"),
    State("plot-cards-store", "data"),
    State("global-sweep-plot-store", "data"),
    prevent_initial_call="initial_duplicate",
)
def sync_store_to_sweep(sweep_id, store_data, global_store):
    if not sweep_id or not state.store:
        return dash.no_update
    sid = int(sweep_id)
    if store_data and store_data.get("sweep_id") == sid:
        db_cards = state.store.list_named_plots_for_sweep(sid)
        merged = _merge_db_cards(store_data, db_cards)
        return merged if merged != store_data else dash.no_update
    # Restore previously saved layout for this sweep
    saved = (global_store or {}).get(str(sweep_id))
    base = saved if (saved and saved.get("sweep_id") == sid) else None
    if base is None:
        sweep = state.store.get_sweep(sid)
        if not sweep:
            return dash.no_update
        observables = state.store.list_observables(sid)
        scalar_obs   = [o.name for o in observables if o.dtype.value == "scalar"]
        array_obs    = [o.name for o in observables if o.dtype.value == "array_1d"]
        array_2d_obs = [o.name for o in observables if o.dtype.value == "array_2d"]
        params = list(sweep.parameter_schema.keys())
        base = _make_initial_store(sid, params, scalar_obs, array_obs, array_2d_obs)
    db_cards = state.store.list_named_plots_for_sweep(sid)
    return _merge_db_cards(base, db_cards)


@callback(
    Output("bookmark-sync-store", "data"),
    Input("plot-cards-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def sync_bookmarked_to_db(store, sweep_id):
    if not store or not sweep_id or not state.store:
        return dash.no_update
    for card in store.get("cards", []):
        if card.get("bookmarked") and card.get("db_id"):
            clean = {k: v for k, v in card.items() if k not in ("id", "db_id", "bookmarked")}
            try:
                state.store.upsert_named_plot(
                    catalogue_id=state.catalogue_id,
                    name=card.get("name") or "",
                    config=clean, bookmarked=True, uuid=card["db_id"],
                )
            except Exception:
                pass
    return dash.no_update


@callback(
    Output("global-sweep-plot-store", "data"),
    Input("plot-cards-store", "data"),
    State("sweep-id-store", "data"),
    State("global-sweep-plot-store", "data"),
    prevent_initial_call=True,
)
def persist_sweep_plot_config(store_data, sweep_id, global_store):
    if not store_data or not sweep_id:
        return dash.no_update
    updated = dict(global_store or {})
    updated[str(sweep_id)] = store_data
    return updated


@callback(
    Output("plot-cards-store", "data", allow_duplicate=True),
    Input("reset-sweep-plots-btn", "n_clicks"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def reset_sweep_plots(n_clicks, sweep_id):
    if not n_clicks or not sweep_id or not state.store:
        return dash.no_update
    sweep = state.store.get_sweep(int(sweep_id))
    if not sweep:
        return dash.no_update
    observables = state.store.list_observables(int(sweep_id))
    scalar_obs   = [o.name for o in observables if o.dtype.value == "scalar"]
    array_obs    = [o.name for o in observables if o.dtype.value == "array_1d"]
    array_2d_obs = [o.name for o in observables if o.dtype.value == "array_2d"]
    params = list(sweep.parameter_schema.keys())
    return _make_initial_store(int(sweep_id), params, scalar_obs, array_obs, array_2d_obs)


# Overlay figures are expensive to rebuild (HDF5 reads + large Plotly JSON).
# Arrays only change at harvest time, not every poll tick.  Cache the last
# figure for each card and reuse it on interval ticks; rebuild only when the
# card config or the run roster changes.
_overlay_fig_cache: dict[tuple, object] = {}


def _overlay_cache_key(cfg: dict, run_ids: list[str]) -> tuple:
    return (
        cfg.get("array_obs", ""),
        cfg.get("x_array_obs", ""),
        cfg.get("color", ""),
        cfg.get("colorscale", "Viridis"),
        cfg.get("y_scale", "linear"),
        cfg.get("x_scale", "linear"),
        cfg.get("filter_expr", ""),
        tuple(sorted(run_ids)),
    )


# ── Callback: render plot cards ───────────────────────────────────────────────

@callback(
    Output("plot-cards-area", "children"),
    Output("expr-errors-store", "data"),
    Input("plot-cards-store", "data"),
    Input("sweep-live-scalar-store", "data"),
    State("plot-presets-store", "data"),
    State("selected-run-ids-store", "data"),
    State("sweep-id-store", "data"),
    State("user-vars-store", "data"),
    prevent_initial_call=False,
)
def render_plot_cards(store_data, _live_data, presets, selected_ids, sweep_id, user_vars):
    if not store_data or not sweep_id or not state.store:
        return [], {}

    interval_tick = False

    try:
        rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
        df = pd.DataFrame(rows) if rows else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()

    # Apply sweep-level derived variables (with clip) — errors shown in the panel
    df, expr_errors = _apply_user_vars(df, user_vars)
    uvar_names = [v["name"] for v in (user_vars or [])
                  if v.get("name") and v.get("expr")]

    params       = store_data.get("params", [])
    scalar_obs   = store_data.get("scalar_obs", [])
    array_obs    = store_data.get("array_obs", [])
    array_2d_obs = store_data.get("array_2d_obs", [])

    scalar_obs_ext = list(scalar_obs)
    for n in uvar_names:
        if n not in scalar_obs_ext:
            scalar_obs_ext.append(n)
    all_cols = params + [o for o in scalar_obs_ext if o not in params]
    none_opt = [{"label": "— none —", "value": ""}]
    preset_opts = [{"label": p["name"], "value": p["name"]} for p in (presets or [])]
    n_cols = store_data.get("cols", 1)
    col_width = 12 // n_cols

    ctx_prefix = f"sweep{sweep_id}_" if sweep_id else ""
    run_uuids = df["run_uuid"].tolist() if not df.empty and "run_uuid" in df.columns else []
    card_cols = [
        dbc.Col(
            _render_card(cfg, df, all_cols, params, scalar_obs_ext, none_opt, n_cols,
                         preset_opts, context_prefix=ctx_prefix,
                         array_obs=array_obs, array_2d_obs=array_2d_obs,
                         array_store=state.array_store,
                         interval_tick=interval_tick, run_ids=run_uuids,
                         selected_ids=selected_ids or []),
            width=col_width,
        )
        for cfg in store_data["cards"]
    ]

    rows_out = []
    for i in range(0, len(card_cols), n_cols):
        rows_out.append(dbc.Row(card_cols[i : i + n_cols], className="mb-0"))

    return rows_out, expr_errors


# ── Card renderer ─────────────────────────────────────────────────────────────

def _render_card(
    cfg: dict,
    df: pd.DataFrame,
    all_cols: list[str],
    params: list[str],
    scalar_obs: list[str],
    none_opt: list[dict],
    n_cols: int = 1,
    preset_opts: list[dict] | None = None,
    *,
    context_prefix: str = "",
    array_obs: list[str] | None = None,
    array_2d_obs: list[str] | None = None,
    array_store: object = None,
    interval_tick: bool = False,
    run_ids: list[str] | None = None,
    selected_ids: list[str] | None = None,
) -> dbc.Card:
    cid = cfg["id"]
    col_opts = [{"label": c, "value": c} for c in all_cols]
    obs_opts  = [{"label": c, "value": c} for c in scalar_obs]
    pt = cfg.get("plot_type", "scatter")
    raw_h = cfg.get("height", _AR_DEFAULT)
    # migrate old pixel-height configs (ints like 300/450/650) to aspect-ratio
    try:
        raw_h = float(raw_h)
    except (TypeError, ValueError):
        raw_h = _AR_DEFAULT
    aspect_ratio = raw_h if raw_h <= 4.0 else round(raw_h / _REF_WIDTH, 4)
    graph_height = max(150, int(aspect_ratio * _REF_WIDTH))
    controls_open = cfg.get("controls_open", True)
    minimized = cfg.get("minimized", False)

    ctrl_width  = 4 if n_cols == 2 else 3
    graph_width = 12 if not controls_open else (8 if n_cols == 2 else 9)

    def dd(ctrl, opts, val, placeholder="", **kw):
        return dcc.Dropdown(
            id={"type": "card-ctrl", "index": cid, "ctrl": ctrl},
            options=opts,
            value=val or None,
            placeholder=placeholder,
            clearable=True,
            className="mb-2",
            **kw,
        )

    def label(txt):
        return html.Small(txt, className="text-muted d-block mt-1")

    is_overlay  = (pt == "array_overlay")
    is_field2d  = (pt == "field_2d")
    is_array_type = is_overlay or is_field2d
    needs_single_y = pt not in ("histogram", "subplots", "array_overlay", "field_2d")
    needs_multi_y  = pt == "subplots"
    color_label = "Color variable" if pt != "heatmap" else "Value (color)"
    y_label = (
        "Y left axis" if pt == "dual_y"
        else ("Y axis" if pt != "heatmap" else "Y parameter")
    )
    effective_name = cfg.get("name") or _auto_name(cfg, context_prefix)

    array_obs_opts    = [{"label": o, "value": o} for o in (array_obs    or [])]
    array_2d_obs_opts = [{"label": o, "value": o} for o in (array_2d_obs or [])]
    none_array_opt    = [{"label": "— none (use index) —", "value": ""}]
    param_opts        = [{"label": p, "value": p} for p in params]

    # Build run selector options from the current df (used by field_2d)
    run_select_opts = []
    if not df.empty and "run_uuid" in df.columns:
        for _, row in df.iterrows():
            ruuid = row["run_uuid"]
            param_str = "  ".join(
                f"{p}={row[p]}" for p in params[:4] if p in row
            )
            run_select_opts.append({"label": f"run {ruuid}  {param_str}", "value": ruuid})

    controls = dbc.Col([
        label("Plot name"),
        dbc.Input(
            id={"type": "card-ctrl", "index": cid, "ctrl": "name"},
            value=cfg.get("name", ""),
            placeholder=effective_name,
            debounce=True,
            size="sm",
            className="mb-2",
            style={"fontSize": "0.82rem", "fontFamily": "var(--bs-font-monospace)"},
        ),

        label("Plot type"),
        dcc.Dropdown(
            id={"type": "card-ctrl", "index": cid, "ctrl": "plot_type"},
            options=_PLOT_TYPES,
            value=pt,
            clearable=False,
            className="mb-2",
        ),

        # ── Array overlay controls (replaces X/Y axis section) ───────────────
        *([
            label("Array observable (Y)"),
            dd("array_obs", array_obs_opts, cfg.get("array_obs"), "Select 1-D array…"),
            label("X array (optional — use index if empty)"),
            dd("x_array_obs", none_array_opt + array_obs_opts, cfg.get("x_array_obs"), "— use index —"),
            label("Color by parameter"),
            dd("color", none_opt + param_opts, cfg.get("color")),
            label("Colorscale"),
            dcc.Dropdown(
                id={"type": "card-ctrl", "index": cid, "ctrl": "colorscale"},
                options=[{"label": c, "value": c} for c in _COLORSCALES],
                value=cfg.get("colorscale", "Viridis"),
                clearable=False, className="mb-2",
            ),
            dbc.Row([
                dbc.Col([
                    label("X scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "x_scale"},
                        options=_SCALES, value=cfg.get("x_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
                dbc.Col([
                    label("Y scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y_scale"},
                        options=_SCALES, value=cfg.get("y_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
            ]),
            label("Aspect ratio"),
            dcc.Slider(
                id={"type": "card-ctrl", "index": cid, "ctrl": "height"},
                min=_AR_MIN, max=_AR_MAX, step=0.01,
                value=aspect_ratio,
                marks=_AR_MARKS,
                tooltip={"placement": "bottom", "always_visible": True,
                         "template": "{value:.2f}"},
                className="mb-4",
            ),
            dbc.Checklist(
                id={"type": "card-ctrl", "index": cid, "ctrl": "use_selection"},
                options=[{"label": "Use selected runs only", "value": "on"}],
                value=cfg.get("use_selection") or [],
                switch=True, className="mb-2 small",
            ),
            label("Filter  (pandas query on run params)"),
            dbc.Textarea(
                id={"type": "card-ctrl", "index": cid, "ctrl": "filter_expr"},
                value=cfg.get("filter_expr", ""),
                placeholder="e.g. Re > 1e5 and aoa <= 10",
                debounce=True,
                rows=2,
                style={"resize": "none", "fontSize": "0.82rem",
                       "fontFamily": "var(--bs-font-monospace)"},
                className="mb-1",
            ),
            html.Hr(className="my-2"),
            html.Small("Card preset", className="text-muted fw-bold d-block mb-1"),
            dcc.Dropdown(
                id={"type": "card-preset-select", "index": cid},
                placeholder="Select preset…",
                options=preset_opts or [],
                clearable=True,
                className="mb-1",
                style={"fontSize": "0.82rem"},
            ),
            dbc.Row([
                dbc.Col(dbc.Button("Apply to card",
                                   id={"type": "card-preset-apply-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
                dbc.Col(dbc.Button("Save card",
                                   id={"type": "save-card-preset-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
            ], className="g-1"),
        ] if is_overlay else []),

        # ── Field 2D controls ─────────────────────────────────────────────────
        *([
            label("Array observable (2-D)"),
            dd("array_obs", array_2d_obs_opts, cfg.get("array_obs"), "Select 2-D array…"),
            label("Run"),
            dd("run_select", run_select_opts, cfg.get("run_select"), "— first run —"),
            dbc.Checklist(
                id={"type": "card-ctrl", "index": cid, "ctrl": "diff"},
                options=[{"label": "Diff mode  (run − reference)", "value": "on"}],
                value=cfg.get("diff") or [],
                switch=True, className="mb-2 small",
            ),
            label("Reference run (subtracted)"),
            dd("ref_run", run_select_opts, cfg.get("ref_run"), "— auto (first other run) —"),
            label("Colorscale"),
            dcc.Dropdown(
                id={"type": "card-ctrl", "index": cid, "ctrl": "colorscale"},
                options=[{"label": c, "value": c} for c in _COLORSCALES],
                value=cfg.get("colorscale", "RdBu_r"),
                clearable=False, className="mb-2",
            ),
            label("Color range"),
            dbc.Row([
                dbc.Col(dbc.Input(
                    id={"type": "card-ctrl", "index": cid, "ctrl": "vmin"},
                    type="number", value=cfg.get("vmin"), placeholder="min",
                    debounce=True, size="sm", className="mb-2",
                ), width=6),
                dbc.Col(dbc.Input(
                    id={"type": "card-ctrl", "index": cid, "ctrl": "vmax"},
                    type="number", value=cfg.get("vmax"), placeholder="max",
                    debounce=True, size="sm", className="mb-2",
                ), width=6),
            ], className="g-1"),
            dbc.Checklist(
                id={"type": "card-ctrl", "index": cid, "ctrl": "symmetric"},
                options=[{"label": "Auto-symmetric  (±max|field|)", "value": "on"}],
                value=cfg.get("symmetric") or [],
                switch=True, className="mb-2 small",
            ),
            label("Aspect ratio"),
            dcc.Slider(
                id={"type": "card-ctrl", "index": cid, "ctrl": "height"},
                min=_AR_MIN, max=_AR_MAX, step=0.01,
                value=aspect_ratio,
                marks=_AR_MARKS,
                tooltip={"placement": "bottom", "always_visible": True,
                         "template": "{value:.2f}"},
                className="mb-4",
            ),
            label("Filter  (pandas query on run params)"),
            dbc.Textarea(
                id={"type": "card-ctrl", "index": cid, "ctrl": "filter_expr"},
                value=cfg.get("filter_expr", ""),
                placeholder="e.g. Re > 1e5 and aoa <= 10",
                debounce=True, rows=2,
                style={"resize": "none", "fontSize": "0.82rem",
                       "fontFamily": "var(--bs-font-monospace)"},
                className="mb-1",
            ),
            html.Hr(className="my-2"),
            html.Small("Card preset", className="text-muted fw-bold d-block mb-1"),
            dcc.Dropdown(
                id={"type": "card-preset-select", "index": cid},
                placeholder="Select preset…",
                options=preset_opts or [],
                clearable=True, className="mb-1",
                style={"fontSize": "0.82rem"},
            ),
            dbc.Row([
                dbc.Col(dbc.Button("Apply to card",
                                   id={"type": "card-preset-apply-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
                dbc.Col(dbc.Button("Save card",
                                   id={"type": "save-card-preset-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
            ], className="g-1"),
        ] if is_field2d else []),

        # ── Scalar plot controls ──────────────────────────────────────────────
        *([label("X axis (shared)") if needs_multi_y else label("X axis"),
           dd("x", col_opts, cfg.get("x"), "X axis"),
        ] if not is_array_type else []),

        # Subplots: checklist of Y series + overlay toggle
        *([
            label("Y series — each gets its own panel"),
            dcc.Checklist(
                id={"type": "card-ctrl", "index": cid, "ctrl": "y_multi"},
                options=[{"label": c, "value": c} for c in all_cols],
                value=cfg.get("y_multi") or [],
                labelStyle={"display": "block", "fontSize": "0.85em"},
                inputClassName="me-1",
                className="mb-2",
            ),
            dbc.Checklist(
                id={"type": "card-ctrl", "index": cid, "ctrl": "overlay"},
                options=[{"label": "Overlay on one axis", "value": "on"}],
                value=cfg.get("overlay") or [],
                switch=True,
                className="mb-2 small",
            ),
        ] if needs_multi_y else []),

        # Single-Y types (includes dual_y left axis) — hidden for array_overlay
        *([
            label(y_label),
            dd("y", obs_opts if pt not in ("heatmap", "dual_y") else col_opts,
               cfg.get("y"), "Y axis"),
        ] if needs_single_y and not is_array_type else []),

        # Dual-Y right axis + per-axis scale/color
        *([
            label("Y right axis"),
            dd("y2", col_opts, cfg.get("y2"), "Y right axis"),
            dbc.Row([
                dbc.Col([
                    label("Left Y scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y_scale"},
                        options=_SCALES, value=cfg.get("y_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
                dbc.Col([
                    label("Right Y scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y2_scale"},
                        options=_SCALES, value=cfg.get("y2_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
            ]),
            dbc.Row([
                dbc.Col([
                    label("Left axis color"),
                    dbc.Input(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y1_color"},
                        type="color", value=cfg.get("y1_color", "#636EFA"),
                        style={"height": "30px", "width": "48px", "padding": "2px",
                               "cursor": "pointer"},
                        className="mb-2",
                    ),
                ], width=6),
                dbc.Col([
                    label("Right axis color"),
                    dbc.Input(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y2_color"},
                        type="color", value=cfg.get("y2_color", "#EF553B"),
                        style={"height": "30px", "width": "48px", "padding": "2px",
                               "cursor": "pointer"},
                        className="mb-2",
                    ),
                ], width=6),
            ]),
        ] if pt == "dual_y" else []),

        # Scalar-plot colour/scale/filter controls (hidden for array_overlay)
        *([
            label(color_label),
            dd("color", none_opt + (obs_opts if pt == "heatmap" else col_opts),
               cfg.get("color")),

            *([dbc.Row([
                dbc.Col([
                    label("X scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "x_scale"},
                        options=_SCALES, value=cfg.get("x_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
                dbc.Col([
                    label("Y scale"),
                    dcc.RadioItems(
                        id={"type": "card-ctrl", "index": cid, "ctrl": "y_scale"},
                        options=_SCALES, value=cfg.get("y_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
            ])] if pt != "dual_y" else []),

            label("Colorscale"),
            dcc.Dropdown(
                id={"type": "card-ctrl", "index": cid, "ctrl": "colorscale"},
                options=[{"label": c, "value": c} for c in _COLORSCALES],
                value=cfg.get("colorscale", "Viridis"),
                clearable=False, className="mb-2",
            ),

            label("Aspect ratio"),
            dcc.Slider(
                id={"type": "card-ctrl", "index": cid, "ctrl": "height"},
                min=_AR_MIN, max=_AR_MAX, step=0.01,
                value=aspect_ratio,
                marks=_AR_MARKS,
                tooltip={"placement": "bottom", "always_visible": True,
                         "template": "{value:.2f}"},
                className="mb-4",
            ),

            label("Filter  (pandas query syntax)"),
            dbc.Textarea(
                id={"type": "card-ctrl", "index": cid, "ctrl": "filter_expr"},
                value=cfg.get("filter_expr", ""),
                placeholder="e.g. Re > 1e5 and aoa <= 10",
                debounce=True,
                rows=2,
                style={"resize": "none", "fontSize": "0.82rem",
                       "fontFamily": "var(--bs-font-monospace)"},
                className="mb-1",
            ),
            dcc.Dropdown(
                id={"type": "card-col-insert", "index": cid},
                options=col_opts,
                value=None,
                placeholder="⊕ column name…",
                clearable=True,
                searchable=True,
                className="mb-2",
                style={"fontSize": "0.8rem"},
            ),

            label("Axis limits  (leave blank for auto)"),
            dbc.Row([
                dbc.Col([
                    html.Small("X min", className="text-muted d-block"),
                    dbc.Input(id={"type": "card-ctrl", "index": cid, "ctrl": "x_min"},
                              type="number", value=cfg.get("x_min"), debounce=True,
                              size="sm", placeholder="auto"),
                ], width=3),
                dbc.Col([
                    html.Small("X max", className="text-muted d-block"),
                    dbc.Input(id={"type": "card-ctrl", "index": cid, "ctrl": "x_max"},
                              type="number", value=cfg.get("x_max"), debounce=True,
                              size="sm", placeholder="auto"),
                ], width=3),
                dbc.Col([
                    html.Small("Y min", className="text-muted d-block"),
                    dbc.Input(id={"type": "card-ctrl", "index": cid, "ctrl": "y_min"},
                              type="number", value=cfg.get("y_min"), debounce=True,
                              size="sm", placeholder="auto"),
                ], width=3),
                dbc.Col([
                    html.Small("Y max", className="text-muted d-block"),
                    dbc.Input(id={"type": "card-ctrl", "index": cid, "ctrl": "y_max"},
                              type="number", value=cfg.get("y_max"), debounce=True,
                              size="sm", placeholder="auto"),
                ], width=3),
            ], className="mb-2 g-1"),

            *(_marker_controls(cid, cfg) if pt in ("scatter", "line") else []),
            *(_hist_controls(cid, cfg) if pt == "histogram" else []),

            html.Hr(className="my-2"),
            html.Small("Card preset", className="text-muted fw-bold d-block mb-1"),
            dcc.Dropdown(
                id={"type": "card-preset-select", "index": cid},
                placeholder="Select preset…",
                options=preset_opts or [],
                clearable=True,
                className="mb-1",
                style={"fontSize": "0.82rem"},
            ),
            dbc.Row([
                dbc.Col(dbc.Button("Apply to card",
                                   id={"type": "card-preset-apply-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
                dbc.Col(dbc.Button("Save card",
                                   id={"type": "save-card-preset-btn", "index": cid},
                                   size="sm", color="secondary", outline=True, n_clicks=0,
                                   className="py-0 w-100")),
            ], className="g-1"),
        ] if not is_array_type else []),

    ], width=ctrl_width, className="border-end pe-3")

    # Build minimized header early — skip figure entirely if collapsed
    note_val   = cfg.get("note", "")
    note_open  = cfg.get("note_open", bool(note_val))
    note_cls   = "py-0 px-1 text-warning" if note_val else "py-0 px-1 text-muted"
    minimize_label = "▲" if not minimized else "▼"
    bm_cls  = "py-0 px-1 text-warning" if cfg.get("bookmarked") else "py-0 px-1 text-muted"
    is_tmpl = cfg.get("is_template", False)
    tmpl_cls  = "py-0 px-1 text-info"   if is_tmpl else "py-0 px-1 text-muted"
    tmpl_icon = "⭐"                     if is_tmpl else "☆"
    tmpl_title = "Remove from templates" if is_tmpl else "Save as template for all runs"
    cx = cfg.get("x") or ""
    if minimized:
        if pt == "subplots":
            y_cols_disp = cfg.get("y_multi") or []
            summary = f"  {cx} × [{', '.join(y_cols_disp)}]" if cx else ""
        elif pt == "histogram":
            summary = f"  {cx}" if cx else ""
        elif pt == "dual_y":
            summary = (
                f"  {cx}: {cfg.get('y','')} / {cfg.get('y2','')}" if cx else ""
            )
        elif pt == "array_overlay":
            obs = cfg.get("array_obs") or ""
            color = cfg.get("color") or ""
            summary = f"  {obs}" + (f"  by {color}" if color else "")
        elif pt == "field_2d":
            obs  = cfg.get("array_obs") or ""
            run  = cfg.get("run_select") or ""
            ref  = cfg.get("ref_run") or ""
            diff = bool(cfg.get("diff"))
            if diff:
                summary = f"  Δ{obs}" + (f"  run {run} − ref {ref}" if run else "")
            else:
                summary = f"  {obs}" + (f"  run {run}" if run else "")
        else:
            summary = f"  {cx} vs {cfg.get('y', '')}" if cx else ""
        name_badge = (
            [html.Span(f"  {cfg.get('name','')}", className="text-info small ms-1 font-monospace")]
            if cfg.get("name") else []
        )

        header = dbc.CardHeader(dbc.Row([
            dbc.Col(html.Span([
                html.Span(f"Plot {cid + 1}", className="fw-semibold"),
                *name_badge,
                html.Span(summary, className="text-muted small ms-1"),
            ]), width="auto"),
            dbc.Col(
                dbc.Button("📌", id={"type": "card-bookmark-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className=bm_cls, title="Pin plot"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button(tmpl_icon, id={"type": "card-template-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className=tmpl_cls, title=tmpl_title),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("⤢", id={"type": "card-popout-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-1 text-muted", title="Pop out"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("📝", id={"type": "card-note-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className=note_cls, title="Toggle note"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("▼", id={"type": "minimize-card-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-2 text-muted", title="Restore"),
                width="auto",
            ),
            dbc.Col(
                dbc.Button("×", id={"type": "remove-card-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-2 text-muted"),
                width="auto", className="ms-auto",
            ),
        ], align="center", className="g-2"))
        footer = dbc.CardFooter(
            dbc.Textarea(
                id={"type": "card-ctrl", "index": cid, "ctrl": "note"},
                value=note_val,
                placeholder="Add a note about this plot…",
                debounce=True,
                rows=3,
                style={"resize": "vertical", "fontSize": "0.82rem"},
            ),
            className="p-2",
        ) if note_open else html.Span()
        return dbc.Card([header, footer], className="mb-2 shadow-sm")

    if pt == "array_overlay":
        use_sel = bool(cfg.get("use_selection"))
        sel_set = set(selected_ids or [])
        if use_sel and sel_set:
            overlay_df = df[df["run_uuid"].isin(sel_set)] if not df.empty and "run_uuid" in df.columns else df
            effective_ids = [ruuid for ruuid in (run_ids or []) if ruuid in sel_set]
        elif use_sel and not sel_set:
            # switch is on but nothing selected — show nothing
            overlay_df = pd.DataFrame()
            effective_ids = []
        else:
            overlay_df = df
            effective_ids = run_ids or []
        cache_key = _overlay_cache_key(cfg, effective_ids)
        if interval_tick and cache_key in _overlay_fig_cache:
            fig = _overlay_fig_cache[cache_key]
        else:
            fig = _build_overlay_figure(cfg, overlay_df, array_store)
            _overlay_fig_cache[cache_key] = fig
    elif pt == "field_2d":
        fig = _build_field2d_figure(cfg, df, array_store)
    else:
        fig = _build_figure(cfg, df, params, scalar_obs)

    graph_col = dbc.Col(
        dcc.Graph(
            id={"type": "card-graph", "index": cid},
            figure=fig,
            config={
                "displayModeBar": True,
                "modeBarButtonsToAdd": ["select2d", "lasso2d"],
                "toImageButtonOptions": {
                    "format": "png", "scale": 2, "filename": effective_name,
                },
            },
            style={"height": f"{graph_height}px"},
        ),
        width=graph_width,
    )

    toggle_label = "▶ controls" if not controls_open else "◀ controls"
    name_val_disp = cfg.get("name", "")

    header = dbc.CardHeader(dbc.Row([
        dbc.Col(html.Span([
            html.Span(f"Plot {cid + 1}", className="fw-semibold"),
            *(
                [html.Span(f"  {name_val_disp}",
                           className="text-info small ms-1 font-monospace")]
                if name_val_disp else []
            ),
        ]), width="auto"),
        dbc.Col(
            dbc.Button(toggle_label,
                       id={"type": "toggle-controls-btn", "index": cid},
                       size="sm", color="secondary", outline=True, n_clicks=0,
                       className="py-0 px-2"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("📌", id={"type": "card-bookmark-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className=bm_cls, title="Pin plot"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button(tmpl_icon, id={"type": "card-template-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className=tmpl_cls, title=tmpl_title),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("⤢", id={"type": "card-popout-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className="py-0 px-1 text-muted", title="Pop out"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("📝", id={"type": "card-note-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className=note_cls, title="Toggle note"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("▲", id={"type": "minimize-card-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className="py-0 px-2 text-muted",
                       title="Minimize"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("×", id={"type": "remove-card-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className="py-0 px-2 text-muted"),
            width="auto", className="ms-auto",
        ),
    ], align="center", className="g-2"))

    footer = dbc.CardFooter(
        dbc.Textarea(
            id={"type": "card-ctrl", "index": cid, "ctrl": "note"},
            value=note_val,
            placeholder="Add a note about this plot…",
            debounce=True,
            rows=3,
            style={"resize": "vertical", "fontSize": "0.82rem"},
        ),
        className="p-2",
    ) if note_open else html.Span()

    body_children = [controls, graph_col] if controls_open else [graph_col]
    return dbc.Card(
        [header, dbc.CardBody(dbc.Row(body_children)), footer],
        className="mb-4 shadow-sm",
    )


def _marker_controls(cid: int, cfg: dict) -> list:
    return [
        html.Small("Marker size", className="text-muted d-block mt-1"),
        dcc.Slider(
            id={"type": "card-ctrl", "index": cid, "ctrl": "marker_size"},
            min=3, max=20, step=1,
            value=cfg.get("marker_size", 8),
            marks={3: "3", 10: "10", 20: "20"},
            className="mb-3",
        ),
    ]


def _hist_controls(cid: int, cfg: dict) -> list:
    return [
        html.Small("Bins", className="text-muted d-block mt-1"),
        dcc.Slider(
            id={"type": "card-ctrl", "index": cid, "ctrl": "nbins"},
            min=5, max=100, step=5,
            value=cfg.get("nbins", 20),
            marks={5: "5", 50: "50", 100: "100"},
            className="mb-3",
        ),
    ]


# ── Callback: column-name autocomplete datalist ──────────────────────────────

@callback(
    Output("sweep-cols-datalist", "children"),
    Input("plot-cards-store", "data"),
)
def update_sweep_cols_datalist(store_data):
    params     = (store_data or {}).get("params", [])
    scalar_obs = (store_data or {}).get("scalar_obs", [])
    expr_names = [e["name"] for e in (store_data or {}).get("exprs", [])]
    seen: set[str] = set()
    cols: list[str] = []
    for c in params + scalar_obs + expr_names:
        if c not in seen:
            seen.add(c)
            cols.append(c)
    return [html.Option(value=c) for c in cols]


@callback(
    Output({"type": "card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "value"),
    Output({"type": "card-col-insert", "index": dash.ALL}, "value"),
    Input({"type": "card-col-insert", "index": dash.ALL}, "value"),
    State({"type": "card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "value"),
    State({"type": "card-col-insert", "index": dash.ALL}, "id"),
    State({"type": "card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "id"),
    prevent_initial_call=True,
)
def insert_col_into_card_filter(insert_vals, filter_vals, insert_ids, filter_ids):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return [dash.no_update] * len(filter_vals), [None] * len(insert_ids)
    triggered_id = ctx.triggered_id
    if not isinstance(triggered_id, dict):
        return [dash.no_update] * len(filter_vals), [None] * len(insert_ids)
    col_name = ctx.triggered[0]["value"]
    card_id  = triggered_id["index"]
    new_filters = []
    for fid, fval in zip(filter_ids, filter_vals):
        if fid["index"] == card_id:
            current = (fval or "").rstrip()
            new_filters.append((current + " " + col_name).strip())
        else:
            new_filters.append(dash.no_update)
    return new_filters, [None] * len(insert_ids)


# ── Callbacks: row selection + "show selected" toggle ────────────────────────

@callback(
    Output("show-selected-store", "data"),
    Input("toggle-selected-btn", "n_clicks"),
    State("show-selected-store", "data"),
    prevent_initial_call=True,
)
def toggle_show_selected(_n, current):
    return not bool(current)


@callback(
    Output("toggle-selected-btn", "outline"),
    Output("toggle-selected-btn", "children"),
    Input("show-selected-store", "data"),
)
def update_selected_btn(show):
    return (not show), ("◼ Selected" if show else "◻ Selected")


@callback(
    Output("selected-run-ids-store", "data"),
    Input("runs-grid", "selectedRows"),
    State("show-selected-store", "data"),
    prevent_initial_call=True,
)
def save_selected_rows(selected_rows, show_selected):
    # Don't update while in show-selected mode: rowData is filtered, so
    # selectedRows only contains the visible subset — would erase the full set.
    if show_selected:
        return dash.no_update
    if not selected_rows:
        return []
    return [r["run_uuid"] for r in selected_rows if "run_uuid" in r]


# ── Callback: sweep description edit ─────────────────────────────────────────

@callback(
    Output("sweep-desc-input", "className"),
    Input("sweep-desc-input", "value"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def save_sweep_description(value, sweep_id):
    if sweep_id and state.store:
        state.store.update_sweep_description(int(sweep_id), value or "")
    return dash.no_update


# ── Callbacks: bookmarks panel toggle ────────────────────────────────────────

@callback(
    Output("show-bookmarks-store", "data"),
    Input("toggle-bookmarks-btn", "n_clicks"),
    State("show-bookmarks-store", "data"),
    prevent_initial_call=True,
)
def toggle_bookmarks_panel(_n, current):
    return not bool(current)


@callback(
    Output("toggle-bookmarks-btn", "outline"),
    Output("toggle-bookmarks-btn", "children"),
    Input("show-bookmarks-store", "data"),
)
def update_bookmarks_btn(show):
    return (not show), ("★ Bookmarks" if show else "☆ Bookmarks")


# ── Callbacks: notes filter toggle ───────────────────────────────────────────

@callback(
    Output("show-notes-store", "data"),
    Input("toggle-notes-btn", "n_clicks"),
    State("show-notes-store", "data"),
    prevent_initial_call=True,
)
def toggle_notes_filter(_n, current):
    return not bool(current)


@callback(
    Output("toggle-notes-btn", "outline"),
    Output("toggle-notes-btn", "children"),
    Input("show-notes-store", "data"),
)
def update_notes_btn(show):
    return (not show), ("📝 Notes" if show else "📝 Notes")


# ── Callbacks: column visibility panel ───────────────────────────────────────

@callback(
    Output("cols-collapse", "is_open"),
    Input("toggle-cols-btn", "n_clicks"),
    State("cols-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_cols_panel(_n, is_open):
    return not is_open


@callback(
    Output("runs-grid", "columnState"),
    Input("col-visibility-checklist", "value"),
    State("col-visibility-checklist", "options"),
    prevent_initial_call=False,
)
def update_col_visibility(visible_cols, all_options):
    if not all_options:
        return dash.no_update
    visible_set = set(visible_cols or [])
    return [
        {"colId": opt["value"], "hide": opt["value"] not in visible_set}
        for opt in all_options
    ]


# ── Clientside: ag-grid quick filter (no server round-trip) ──────────────────

clientside_callback(
    "function(v) { return v || ''; }",
    Output("runs-grid", "quickFilterText"),
    Input("run-list-search", "value"),
)


# ── Callbacks: filter model — persist user filters, apply bookmark overlay ────

@callback(
    Output("runs-grid", "filterModel"),
    Input("show-bookmarks-store", "data"),
    Input("show-notes-store", "data"),
    Input("runs-filter-store", "data"),
    prevent_initial_call=False,
)
def apply_filter_model(show_bookmarks, show_notes, saved_model):
    model = dict(saved_model or {})
    if show_bookmarks:
        model["_bookmarked"] = {"filterType": "number", "type": "greaterThan", "filter": 0.5}
    else:
        model.pop("_bookmarked", None)
    if show_notes:
        model["_notes"] = {"filterType": "text", "type": "notBlank"}
    else:
        model.pop("_notes", None)
    return model


@callback(
    Output("runs-filter-store", "data"),
    Input("runs-grid", "filterModel"),
    prevent_initial_call=True,
)
def save_filter_model(filter_model):
    # Exclude button-controlled filters — they're not user-set column filters
    if not filter_model:
        return {}
    return {k: v for k, v in filter_model.items() if k not in ("_bookmarked", "_notes")}


# ── Callbacks: cell click — bookmark toggle + run navigation ──────────────────

@callback(
    Output("bookmark-refresh-trigger", "data"),
    Input("runs-grid", "cellClicked"),
    State("bookmark-refresh-trigger", "data"),
    prevent_initial_call=True,
)
def toggle_bookmark(cell_clicked, trigger_data):
    if not cell_clicked or cell_clicked.get("colId") != "_bookmarked":
        return dash.no_update
    rid = (cell_clicked.get("data") or {}).get("run_uuid")
    if rid is None:
        return dash.no_update
    if state.store:
        try:
            state.store.toggle_run_bookmark_by_uuid(rid)
        except Exception:
            pass
    return (trigger_data or 0) + 1




# ── Callbacks: pop-out plot modal ─────────────────────────────────────────────

@callback(
    Output("sweep-popout-trigger", "data"),
    Input({"type": "card-popout-btn", "index": dash.ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def trigger_sweep_popout(n_clicks):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update
    return ctx.triggered_id["index"]


def _popout_graph_style(cfg: dict) -> dict:
    if cfg.get("plot_type") == "subplots" and not cfg.get("overlay"):
        n_rows = len([c for c in (cfg.get("y_multi") or []) if c])
        return {"height": f"{max(700, n_rows * 270)}px"}
    return {"height": "82vh"}


@callback(
    Output("sweep-popout-modal", "is_open"),
    Output("sweep-popout-graph", "figure"),
    Output("sweep-popout-graph", "style"),
    Output("sweep-popout-title", "children"),
    Output("sweep-popout-note", "children"),
    Input("sweep-popout-trigger", "data"),
    State("plot-cards-store", "data"),
    State("sweep-id-store", "data"),
    State("plot-presets-store", "data"),
    State("user-vars-store", "data"),
    prevent_initial_call=True,
)
def render_sweep_popout(card_id, store_data, sweep_id, _presets, user_vars):
    if card_id is None or not store_data or not sweep_id or not state.store:
        return False, _msg_fig("No data"), {"height": "82vh"}, "", ""

    cfg = next((c for c in store_data.get("cards", []) if c["id"] == card_id), None)
    if cfg is None:
        return False, _msg_fig("Card not found"), {"height": "82vh"}, "", ""

    try:
        rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
        df = pd.DataFrame(rows) if rows else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()

    params     = store_data.get("params", [])
    scalar_obs = store_data.get("scalar_obs", [])
    df, _      = _apply_user_vars(df, user_vars)
    uvar_names = [v["name"] for v in (user_vars or []) if v.get("name") and v.get("expr")]
    scalar_obs_ext = list(scalar_obs)
    for n in uvar_names:
        if n not in scalar_obs_ext:
            scalar_obs_ext.append(n)

    fig = _build_figure(cfg, df, params, scalar_obs_ext)

    cid   = cfg["id"]
    title = f"Plot {cid + 1}"
    if cfg.get("name"):
        title += f"  ·  {cfg['name']}"
    note  = cfg.get("note", "")
    note_div = html.Div([
        html.Span("📝 ", className="text-warning"),
        html.Span(note, className="text-muted small fst-italic"),
    ], className="mt-1 px-1") if note else html.Span()

    return True, fig, _popout_graph_style(cfg), title, note_div


# ── Compare tab: image / video grid ──────────────────────────────────────────

@callback(
    Output("compare-grid", "children"),
    Input("compare-obs-select", "value"),
    State("sweep-id-store", "data"),
)
def render_compare_grid(obs_name, sweep_id):
    if not obs_name or not sweep_id or not state.store:
        return dbc.Alert("Select a visual observable above.", color="secondary", className="py-2")

    pairs = state.store.list_visual_values_for_sweep(int(sweep_id), obs_name)
    if not pairs:
        return dbc.Alert("No recorded values yet.", color="secondary", className="py-2")

    obs_row = state.store.get_observable_by_name(int(sweep_id), obs_name)
    dtype = obs_row.dtype.value if obs_row else "image"

    cards = []
    for val, run in pairs:
        param_str = "  ·  ".join(f"{k}={v}" for k, v in run.parameters.items())

        if dtype == "image" and val.resource_id:
            body = html.Img(
                src=f"/api/resources/{val.resource_id}/download",
                style={"width": "100%", "borderRadius": "4px", "objectFit": "contain",
                       "maxHeight": "200px"},
            )
        elif dtype == "video" and val.resource_id:
            res = state.store.get_resource(val.resource_id)
            mime = (res.mime_type if res else None) or "video/mp4"
            body = html.Video(
                html.Source(src=f"/api/resources/{val.resource_id}/download", type=mime),
                controls=True, style={"width": "100%", "borderRadius": "4px"},
            )
        else:
            continue

        cards.append(
            dbc.Col(
                dbc.Card([
                    dbc.CardBody(body, className="p-2"),
                    dbc.CardFooter(
                        dbc.Row([
                            dbc.Col(
                                html.A(
                                    f"Run {run.uuid}",
                                    href=f"/run/{run.uuid}",
                                    className="fw-bold small text-decoration-none",
                                ),
                                width="auto",
                            ),
                            dbc.Col(
                                html.Small(param_str, className="text-muted"),
                                className="text-truncate",
                            ),
                        ], align="center", className="g-1"),
                        className="py-1 px-2",
                    ),
                ], className="h-100"),
                xs=12, sm=6, md=4, lg=3, className="mb-3",
            )
        )

    if not cards:
        return dbc.Alert("No visual data found.", color="secondary", className="py-2")

    return dbc.Row(cards, className="g-2")


# ── Callback: CSV export ──────────────────────────────────────────────────────

@callback(
    Output("sweep-export-csv", "data"),
    Input("sweep-export-btn", "n_clicks"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def export_sweep_csv(n, sweep_id):
    if not n or not sweep_id or not state.store:
        return dash.no_update
    rows = state.store.list_scalar_values_for_sweep(int(sweep_id))
    if not rows:
        return dash.no_update
    df = pd.DataFrame(rows)
    # Add run status and duration
    runs = {r.uuid: r for r in state.store.list_runs(int(sweep_id))}
    df["status"] = df["run_uuid"].map(lambda ruuid: runs[ruuid].status.value if ruuid in runs else "")
    def _dur(ruuid):
        r = runs.get(ruuid)
        if r and r.started_at and r.completed_at:
            return round((r.completed_at - r.started_at).total_seconds(), 2)
        return None
    df["duration_s"] = df["run_uuid"].map(_dur)
    sweep = state.store.get_sweep(int(sweep_id))
    fname = f"{sweep.name.replace(' ', '_')}_runs.csv" if sweep else f"sweep_{sweep_id}_runs.csv"
    return dcc.send_data_frame(df.to_csv, fname, index=False)


# ── Callback: diff button visibility ─────────────────────────────────────────

@callback(
    Output("run-diff-btn", "style"),
    Input("selected-run-ids-store", "data"),
)
def toggle_diff_btn(selected):
    return {} if len(selected or []) == 2 else {"display": "none"}


# ── Callback: render run diff modal ──────────────────────────────────────────

@callback(
    Output("run-diff-modal", "is_open"),
    Output("run-diff-body", "children"),
    Input("run-diff-btn", "n_clicks"),
    State("selected-run-ids-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def render_run_diff(n, selected, sweep_id):
    if not n or len(selected or []) != 2 or not state.store:
        return False, []
    uuid_a, uuid_b = selected[0], selected[1]
    run_a = state.store.get_run_by_uuid(uuid_a)
    run_b = state.store.get_run_by_uuid(uuid_b)
    if not run_a or not run_b:
        return False, dbc.Alert("Run not found.", color="danger")

    # Parameters diff
    params_a = run_a.parameters or {}
    params_b = run_b.parameters or {}
    all_keys = sorted(set(params_a) | set(params_b))

    def _cell(val_a, val_b, key):
        changed = str(val_a) != str(val_b)
        cls = "table-warning font-monospace small" if changed else "font-monospace small"
        return (html.Td(str(val_a) if val_a is not None else "—", className=cls),
                html.Td(str(val_b) if val_b is not None else "—", className=cls))

    param_rows = []
    for k in all_keys:
        va, vb = params_a.get(k), params_b.get(k)
        td_a, td_b = _cell(va, vb, k)
        param_rows.append(html.Tr([
            html.Th(k, className="text-muted fw-normal small pe-2 text-nowrap"),
            td_a, td_b,
        ]))

    # Scalar observables diff
    vals_a = {v.observable_id: v.scalar_value
              for v in state.store.list_values_for_run(run_a.id) if v.scalar_value is not None}
    vals_b = {v.observable_id: v.scalar_value
              for v in state.store.list_values_for_run(run_b.id) if v.scalar_value is not None}
    obs_map = {o.id: o for o in state.store.list_observables(run_a.sweep_id)}
    all_obs_ids = sorted(
        set(vals_a) | set(vals_b),
        key=lambda i: obs_map.get(i, type("", (), {"name": ""})()).name,
    )

    obs_rows = []
    for oid in all_obs_ids:
        obs = obs_map.get(oid)
        name = obs.name if obs else str(oid)
        va, vb = vals_a.get(oid), vals_b.get(oid)
        changed = va != vb
        cls = "table-warning font-monospace small" if changed else "font-monospace small"
        obs_rows.append(html.Tr([
            html.Th(name, className="text-muted fw-normal small pe-2 text-nowrap"),
            html.Td(f"{va:.6g}" if va is not None else "—", className=cls),
            html.Td(f"{vb:.6g}" if vb is not None else "—", className=cls),
        ]))

    header_row = html.Tr([
        html.Th(""),
        html.Th(f"Run {uuid_a}", className="text-center"),
        html.Th(f"Run {uuid_b}", className="text-center"),
    ])

    body = html.Div([
        html.H6("Parameters", className="text-muted text-uppercase small fw-bold mb-1"),
        dbc.Table([html.Thead(header_row), html.Tbody(param_rows)],
                  bordered=False, size="sm", hover=True, className="mb-3") if param_rows
        else dbc.Alert("No parameters.", color="secondary", className="py-1"),

        html.H6("Scalar Observables", className="text-muted text-uppercase small fw-bold mb-1 mt-2"),
        dbc.Table([
            html.Thead(header_row),
            html.Tbody(obs_rows),
        ], bordered=False, size="sm", hover=True) if obs_rows
        else dbc.Alert("No scalar observables.", color="secondary", className="py-1"),
    ])
    return True, body


# ── Callback: Coverage tab ────────────────────────────────────────────────────

@callback(
    Output("coverage-tab-content", "children"),
    Input("sweep-tabs", "active_tab"),
    Input("sweep-live-scalar-store", "data"),
    State("sweep-id-store", "data"),
    prevent_initial_call=False,
)
def render_coverage_tab(active_tab, _live, sweep_id):
    if active_tab != "tab-coverage":
        return dash.no_update
    if not sweep_id or not state.store:
        return dbc.Alert("No sweep loaded.", color="secondary")

    runs = state.store.list_runs(int(sweep_id))
    if not runs:
        return dbc.Alert("No runs found.", color="secondary")

    # Collect all parameter names across all runs
    all_param_names: list[str] = []
    seen: set[str] = set()
    for run in runs:
        for k in (run.parameters or {}):
            if k not in seen:
                seen.add(k)
                all_param_names.append(k)
    all_param_names.sort()

    if len(all_param_names) < 2:
        return dbc.Alert("Need at least 2 parameters for coverage view.", color="info")

    param_opts = [{"label": p, "value": p} for p in all_param_names]
    default_x = all_param_names[0]
    default_y = all_param_names[1]

    return html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("X axis parameter", className="small text-muted"),
                dcc.Dropdown(
                    id="coverage-x-param",
                    options=param_opts,
                    value=default_x,
                    clearable=False,
                ),
            ], width=3),
            dbc.Col([
                html.Label("Y axis parameter", className="small text-muted"),
                dcc.Dropdown(
                    id="coverage-y-param",
                    options=param_opts,
                    value=default_y,
                    clearable=False,
                ),
            ], width=3),
        ], className="mb-3"),
        dcc.Graph(id="coverage-graph"),
    ])


@callback(
    Output("coverage-graph", "figure"),
    Input("coverage-x-param", "value"),
    Input("coverage-y-param", "value"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def update_coverage_graph(x_param, y_param, sweep_id):
    if not x_param or not y_param or not sweep_id or not state.store:
        return go.Figure()

    runs = state.store.list_runs(int(sweep_id))
    if not runs:
        return go.Figure()

    # Collect unique sorted values for each axis
    x_vals_set: set = set()
    y_vals_set: set = set()
    for run in runs:
        params = run.parameters or {}
        if x_param in params:
            x_vals_set.add(params[x_param])
        if y_param in params:
            y_vals_set.add(params[y_param])

    x_vals = sorted(x_vals_set, key=lambda v: (str(type(v)), v))
    y_vals = sorted(y_vals_set, key=lambda v: (str(type(v)), v))

    if not x_vals or not y_vals:
        return go.Figure()

    x_idx = {v: i for i, v in enumerate(x_vals)}
    y_idx = {v: i for i, v in enumerate(y_vals)}

    # count matrices: total runs and completed/harvested runs per cell
    total = [[0] * len(x_vals) for _ in range(len(y_vals))]
    done  = [[0] * len(x_vals) for _ in range(len(y_vals))]
    status_counts: dict[tuple, dict] = {}

    for run in runs:
        params = run.parameters or {}
        xv = params.get(x_param)
        yv = params.get(y_param)
        if xv not in x_idx or yv not in y_idx:
            continue
        xi = x_idx[xv]
        yi = y_idx[yv]
        total[yi][xi] += 1
        st = str(run.status.value) if hasattr(run.status, "value") else str(run.status)
        if st in ("completed", "harvested"):
            done[yi][xi] += 1
        key = (xi, yi)
        sc = status_counts.setdefault(key, {})
        sc[st] = sc.get(st, 0) + 1

    # Build z (fraction completed) and hover text
    z = []
    text = []
    for yi in range(len(y_vals)):
        z_row = []
        t_row = []
        for xi in range(len(x_vals)):
            t = total[yi][xi]
            d = done[yi][xi]
            if t == 0:
                z_row.append(None)
                t_row.append("No runs")
            else:
                frac = d / t
                z_row.append(frac)
                sc = status_counts.get((xi, yi), {})
                parts = [f"{cnt} {st}" for st, cnt in sorted(sc.items())]
                t_row.append(f"{t} run{'s' if t!=1 else ''}: " + ", ".join(parts))
        z.append(z_row)
        text.append(t_row)

    x_labels = [str(v) for v in x_vals]
    y_labels = [str(v) for v in y_vals]

    fig = go.Figure(go.Heatmap(
        z=z,
        x=x_labels,
        y=y_labels,
        text=text,
        hovertemplate="%{text}<extra></extra>",
        colorscale="RdYlGn",
        zmin=0,
        zmax=1,
        colorbar=dict(title="Completion"),
    ))
    fig.update_layout(
        xaxis_title=x_param,
        yaxis_title=y_param,
        margin=dict(l=80, r=40, t=40, b=80),
    )
    return fig


# ── Callbacks: Bulk actions ───────────────────────────────────────────────────

@callback(
    Output("bulk-actions-collapse", "is_open"),
    Output("bulk-selected-count", "children"),
    Input("runs-grid", "selectedRows"),
    prevent_initial_call=True,
)
def update_bulk_panel(selected):
    if not selected:
        return False, ""
    n = len(selected)
    return True, f"{n} run{'s' if n != 1 else ''} selected"


@callback(
    Output("bulk-delete-modal", "is_open"),
    Output("bulk-delete-confirm-msg", "children"),
    Input("bulk-delete-btn", "n_clicks"),
    Input("bulk-delete-cancel-btn", "n_clicks"),
    Input("bulk-delete-confirm-btn", "n_clicks"),
    State("runs-grid", "selectedRows"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def handle_bulk_delete(del_btn, cancel_btn, confirm_btn, selected, sweep_id):
    tid = dash.callback_context.triggered_id
    if tid == "bulk-delete-btn":
        n = len(selected or [])
        return True, f"Delete {n} run{'s' if n != 1 else ''}? This removes all their values and resources."
    if tid == "bulk-delete-confirm-btn" and selected and state.store:
        run_uuids = [r["run_uuid"] for r in selected]
        int_ids = [state.store.get_run_by_uuid(u).id for u in run_uuids if state.store.get_run_by_uuid(u)]
        state.store.bulk_delete_runs(int_ids)
    return False, ""


@callback(
    Output("bulk-tag-input", "value"),
    Input("bulk-tag-btn", "n_clicks"),
    State("bulk-tag-input", "value"),
    State("runs-grid", "selectedRows"),
    prevent_initial_call=True,
)
def handle_bulk_tag(n, tag_text, selected):
    if not n or not tag_text or not selected or not state.store:
        return dash.no_update
    if "=" not in tag_text:
        return dash.no_update
    k, _, v = tag_text.partition("=")
    new_tag = {k.strip(): v.strip()}
    for row in selected:
        run = state.store.get_run_by_uuid(row["run_uuid"])
        if run:
            merged = {**(run.tags or {}), **new_tag}
            state.store.update_run_tags_by_uuid(row["run_uuid"], merged)
    return ""


@callback(
    Output("bulk-status-select", "value"),
    Input("bulk-status-btn", "n_clicks"),
    State("bulk-status-select", "value"),
    State("runs-grid", "selectedRows"),
    State("sweep-id-store", "data"),
    prevent_initial_call=True,
)
def handle_bulk_status(n, status_val, selected, sweep_id):
    from sutra.core.models import RunStatus
    if not n or not status_val or not selected or not state.store:
        return dash.no_update
    for row in selected:
        state.store.update_run_status_by_uuid(row["run_uuid"], RunStatus(status_val))
    return None

