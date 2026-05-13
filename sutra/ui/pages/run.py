from __future__ import annotations

import json as _json
from pathlib import Path

import numpy as np
import pandas as pd
import dash
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, State, callback, dcc, html

from sutra.ui import state
from sutra.ui.callbacks import _copy_btn
from sutra.ui.plot_utils import (
    _PLOT_TYPES, _COLORSCALES, _SCALES, _HEIGHTS,
    _AR_DEFAULT, _AR_MIN, _AR_MAX, _AR_MARKS, _REF_WIDTH,
    _default_card, _build_figure, _msg_fig, _auto_name,
    _card_to_template, _template_to_card, _validate_card, _clean_card_refs,
    make_run_initial_store,
)

dash.register_page(__name__, path_template="/run/<run_id>", title="Sutra · Run")

_STATUS_COLOR = {
    "completed": "success",
    "harvested": "success",
    "running": "primary",
    "submitted": "info",
    "failed": "danger",
    "pending": "secondary",
}

_TEXT_TYPES = {"stdout", "stderr", "log", "text", "script", "input"}
_PREVIEW_LINES = 60


def _resource_path(res, rstore):
    if not getattr(res, "stored", True) and res.abs_path:
        return Path(res.abs_path)
    return rstore.get_path(res.file_hash)


def layout(run_id: str | None = None, **_kwargs):
    if run_id is None or state.store is None:
        return html.Div("Loading…")

    if run_id.startswith("run-"):
        run = state.store.get_run_by_uuid(run_id)
    else:
        run = state.store.get_run(int(run_id))
    if run is None:
        return dbc.Alert("Run not found.", color="danger")
    rid = run.id
    run_uuid = run.uuid

    sweep = state.store.get_sweep(run.sweep_id)
    obs_map = {o.id: o for o in state.store.list_observables(run.sweep_id)}
    values = state.store.list_values_for_run(rid)
    resources = state.store.list_resources_for_run(rid)

    # ── Timing ───────────────────────────────────────────────────────────
    timing_parts = []
    if run.started_at:
        timing_parts.append(run.started_at.strftime("%Y-%m-%d %H:%M:%S UTC"))
    if run.completed_at and run.started_at:
        elapsed = (run.completed_at - run.started_at).total_seconds()
        timing_parts.append(_fmt_duration(elapsed))

    # ── Tags ─────────────────────────────────────────────────────────────
    tags = run.tags or {}
    tag_badges = [
        dbc.Badge(
            f"{k}: {v}", color="secondary", pill=True,
            className="me-1 font-monospace",
        )
        for k, v in tags.items()
    ]

    # ── Header ───────────────────────────────────────────────────────────
    badge_color = _STATUS_COLOR.get(run.status.value, "secondary")
    is_bookmarked = bool(getattr(run, "bookmarked", False))
    header = html.Div([
        dbc.Breadcrumb(items=[
            {"label": "Home", "href": "/"},
            {"label": sweep.name if sweep else f"Sweep {run.sweep_id}",
             "href": f"/sweep/{sweep.uuid}" if sweep else f"/sweep/{run.sweep_id}"},
            {"label": f"Run {run.id}", "active": True},
        ], className="mb-1"),
        dbc.Row([
            dbc.Col([
                dbc.Badge(run.status.value.upper(), color=badge_color,
                          className="me-2 fs-6"),
                html.Strong(f"Run #{run.id}", className="fs-5 me-3"),
                html.Small(" · ".join(timing_parts), className="text-muted"),
            ], width="auto"),
            dbc.Col(html.Div(tag_badges), width="auto", className="align-self-center"),
            dbc.Col(
                html.Span([
                    html.Small(
                        run.uuid,
                        className="font-monospace text-muted",
                        title="Run UUID — globally unique across all projects",
                    ),
                    _copy_btn(run.uuid, "Copy run UUID"),
                ]),
                width="auto", className="align-self-center",
            ),
            dbc.Col(
                dbc.Button(
                    "★" if is_bookmarked else "☆",
                    id="run-bookmark-btn",
                    color="link", size="sm", n_clicks=0,
                    className="py-0 px-1 " + ("text-warning" if is_bookmarked else "text-muted"),
                    style={"fontSize": "1.3rem", "lineHeight": 1},
                    title="Toggle bookmark",
                ),
                width="auto", className="align-self-center",
            ),
            dbc.Col(
                dbc.Button("Delete run", id="delete-run-btn",
                           color="danger", outline=True, size="sm"),
                width="auto", className="ms-auto align-self-center",
            ),
        ], align="center"),
    ], className="mb-2")

    # ── Parameters ───────────────────────────────────────────────────────
    param_rows = [
        html.Tr([
            html.Th(k, className="text-nowrap pe-3 text-muted fw-normal small"),
            html.Td(html.Span(str(v), className="font-monospace small")),
        ])
        for k, v in run.parameters.items()
    ]

    # ── Scalar + array observables ────────────────────────────────────────
    scalar_rows = []
    array_1d_names: list[str] = []   # names with 1D arrays → card system
    array_nd_sections: list = []     # 2D+ arrays → static heatmaps

    for val in values:
        obs = obs_map.get(val.observable_id)
        if obs is None:
            continue
        if val.scalar_value is not None:
            scalar_rows.append(html.Tr([
                html.Td(html.Span(obs.name, className="font-monospace small")),
                html.Td(html.Strong(f"{val.scalar_value:.6g}"),
                        className="font-monospace"),
                html.Td(obs.unit or "—", className="text-muted small"),
                html.Td(dbc.Badge(obs.stage, color="secondary",
                                  className="small")),
            ]))
        elif val.array_key and state.array_store:
            try:
                arr = state.array_store.read(val.array_key)
                if arr.ndim == 1:
                    array_1d_names.append(obs.name)
                else:
                    fig = _array_figure(obs.name, arr)
                    array_nd_sections.append(
                        dbc.Card([
                            dbc.CardHeader(
                                html.Span(obs.name, className="font-monospace small")),
                            dbc.CardBody(
                                dcc.Graph(figure=fig, config={"displayModeBar": True}),
                                className="p-2",
                            ),
                        ], className="mb-2")
                    )
            except Exception as exc:
                array_nd_sections.append(
                    dbc.Alert(f"Could not load {obs.name}: {exc}", color="warning")
                )

    template_plot_cards = (
        state.store.list_templates_for_sweep(run.sweep_id)
        if state.store else []
    )
    initial_run_plot_store = _make_run_initial_store(run.uuid, array_1d_names, template_plot_cards, _run_int_id=rid)

    # ── Visual observables (image / video) ────────────────────────────────
    visual_dtypes = {"image", "video"}
    visual_pairs = [
        (val, obs_map[val.observable_id])
        for val in values
        if val.observable_id in obs_map
        and obs_map[val.observable_id].dtype.value in visual_dtypes
    ]

    visual_sections = []
    for val, obs in visual_pairs:
        dtype = obs.dtype.value
        if dtype == "image" and val.resource_id:
            content = html.Img(
                src=f"/api/resources/{val.resource_id}/download",
                style={"maxWidth": "100%", "borderRadius": "4px"},
            )
        elif dtype == "video" and val.resource_id:
            res = state.store.get_resource(val.resource_id)
            mime = (res.mime_type if res else None) or "video/mp4"
            content = html.Video(
                html.Source(src=f"/api/resources/{val.resource_id}/download", type=mime),
                controls=True,
                style={"maxWidth": "100%", "borderRadius": "4px"},
            )
        else:
            continue

        visual_sections.append(
            dbc.Card([
                dbc.CardHeader(
                    html.Span(obs.name, className="font-monospace small")
                ),
                dbc.CardBody(content, className="p-2"),
            ], className="mb-2")
        )

    # ── Provenance ────────────────────────────────────────────────────────
    prov = run.provenance or {}
    prov_items = []
    if prov.get("git_commit"):
        commit = prov["git_commit"]
        short  = commit[:8]
        remote = prov.get("git_remote") or ""
        # Build commit link for GitHub/GitLab remotes
        if "github.com" in remote or "gitlab.com" in remote:
            base = remote.removesuffix(".git")
            commit_href = f"{base}/commit/{commit}"
            commit_el = html.A(short, href=commit_href, target="_blank",
                               className="font-monospace", title=commit)
        else:
            commit_el = html.Span(short, className="font-monospace", title=commit)

        dirty = prov.get("git_dirty", False)
        prov_items.append(html.Tr([
            html.Th("git commit", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td([
                commit_el,
                html.Span(f"  {prov.get('git_branch', '')}",
                          className="text-muted small ms-2"),
                *([] if not dirty else [
                    dbc.Badge("dirty", color="warning", className="ms-2 small"),
                ]),
            ]),
        ]))
    if prov.get("argv"):
        prov_items.append(html.Tr([
            html.Th("argv", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(" ".join(prov["argv"]), className="small")),
        ]))
    for i, cmd in enumerate(prov.get("commands") or []):
        label = "command" if i == 0 else ""
        prov_items.append(html.Tr([
            html.Th(label, className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(cmd, className="small")),
        ]))
    if prov.get("slurm_job_id"):
        prov_items.append(html.Tr([
            html.Th("slurm job", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(prov["slurm_job_id"], className="small")),
        ]))
    if prov.get("slurm_script"):
        script_path = prov["slurm_script"]
        prov_items.append(html.Tr([
            html.Th("sbatch script", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td([
                html.Code(script_path, className="small me-2"),
                dbc.Button(
                    "view", id="slurm-script-btn", size="sm",
                    color="secondary", outline=True, className="py-0 small",
                    n_clicks=0,
                ),
            ]),
        ]))

    env = prov.get("env") or {}
    if env.get("hostname"):
        prov_items.append(html.Tr([
            html.Th("host", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(env["hostname"], className="small")),
        ]))
    if env.get("os"):
        prov_items.append(html.Tr([
            html.Th("os", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(env["os"], className="small")),
        ]))
    if env.get("python"):
        prov_items.append(html.Tr([
            html.Th("python", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Code(env["python"], className="small")),
        ]))
    cpu = env.get("cpu_count")
    ram = env.get("ram_gb")
    if cpu or ram:
        parts = []
        if cpu:
            parts.append(f"{cpu} CPUs")
        if ram:
            parts.append(f"{ram} GB RAM")
        prov_items.append(html.Tr([
            html.Th("hardware", className="text-muted fw-normal small pe-3 text-nowrap"),
            html.Td(html.Small("  ·  ".join(parts), className="text-muted")),
        ]))

    slurm_script_path = prov.get("slurm_script")

    packages = env.get("packages") or {}
    if packages:
        pkg_text = "\n".join(f"{k}=={v}" for k, v in sorted(packages.items()))
        packages_section = [
            dbc.Button(
                f"▶ {len(packages)} packages",
                id="prov-pkgs-toggle", size="sm", color="link",
                className="ps-0 text-muted small", n_clicks=0,
            ),
            dbc.Collapse(
                html.Pre(pkg_text, className="small bg-light p-2 mt-1",
                         style={"maxHeight": "200px", "overflowY": "auto",
                                "fontSize": "0.72rem"}),
                id="prov-pkgs-collapse", is_open=False,
            ),
        ]
    else:
        packages_section = [
            html.Div([
                dbc.Button(id="prov-pkgs-toggle", n_clicks=0, style={"display": "none"}),
                dbc.Collapse(id="prov-pkgs-collapse", is_open=False,
                             style={"display": "none"}),
            ]),
        ]

    provenance_section = ([
        html.H6("Provenance", className="text-muted text-uppercase small fw-bold mb-2 mt-1"),
        dbc.Table([html.Tbody(prov_items)],
                  bordered=False, size="sm", className="mb-3 w-auto"),
        *packages_section,
    ] if prov_items else [
        html.Div([
            dbc.Button(id="prov-pkgs-toggle", n_clicks=0, style={"display": "none"}),
            dbc.Collapse(id="prov-pkgs-collapse", is_open=False,
                         style={"display": "none"}),
        ]),
    ])

    params_col = dbc.Col([
        html.H6("Parameters", className="text-muted text-uppercase small fw-bold mb-2"),
        dbc.Table(
            [html.Tbody(param_rows)],
            bordered=False, size="sm", className="mb-0 w-auto",
        ) if param_rows else html.Span("—", className="text-muted"),
    ], md=4)

    scalars_col = dbc.Col([
        html.H6("Scalar Observables",
                className="text-muted text-uppercase small fw-bold mb-2"),
        dbc.Table(
            [
                html.Thead(html.Tr([
                    html.Th("Name"), html.Th("Value"),
                    html.Th("Unit"), html.Th("Stage"),
                ])),
                html.Tbody(scalar_rows),
            ],
            bordered=False, size="sm", hover=True, className="mb-0",
        ) if scalar_rows else dbc.Alert("No scalar values recorded.", color="secondary",
                                        className="py-2"),
    ], md=8)

    # ── Resources ─────────────────────────────────────────────────────────
    resource_sections = []
    for r in resources:
        is_text = _is_text_resource(r)
        preview = _text_preview(r) if is_text else None

        resource_sections.append(
            dbc.Card([
                dbc.CardHeader(
                    dbc.Row([
                        dbc.Col([
                            dbc.Badge(r.resource_type,
                                      color=_resource_color(r.resource_type),
                                      className="me-2"),
                            html.Strong(r.name),
                            html.Small(f"  {_human_size(r.file_size)}",
                                       className="text-muted ms-2"),
                        ], width="auto"),
                        dbc.Col(
                            dbc.Row([
                                dbc.Col(
                                    html.A(
                                        "↓ download",
                                        href=f"/api/resources/{r.id}/download",
                                        download=r.name,
                                        className="btn btn-outline-secondary btn-sm py-0 small",
                                    ),
                                    width="auto",
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        "ℹ info",
                                        id={"type": "resource-info-btn", "index": r.id},
                                        size="sm", color="secondary", outline=True,
                                        className="py-0", n_clicks=0,
                                    ),
                                    width="auto",
                                ),
                            ], className="g-1"),
                            width="auto", className="ms-auto",
                        ),
                    ], align="center"),
                ),
                dbc.CardBody(
                    html.Pre(
                        preview,
                        className="mb-0 small",
                        style={
                            "maxHeight": "320px",
                            "overflowY": "auto",
                            "background": "var(--bs-secondary-bg, #f8f9fa)",
                            "padding": "0.75rem",
                            "borderRadius": "4px",
                            "fontFamily": "monospace",
                            "whiteSpace": "pre-wrap",
                            "wordBreak": "break-word",
                        },
                    ),
                    className="p-2",
                ) if preview is not None else None,
            ], className="mb-2")
        )

    # ── Always-visible tags editor ────────────────────────────────────────
    tags_str_edit = ", ".join(f"{k}={v}" for k, v in tags.items())
    tags_area = dbc.Row([
        dbc.Col(
            html.Small("Tags", className="text-muted fw-bold text-uppercase text-nowrap"),
            width="auto", className="d-flex align-items-start pt-1",
        ),
        dbc.Col(
            dbc.Input(
                id="run-tags-input",
                value=tags_str_edit,
                placeholder="key=val, key2=val2",
                debounce=False,
                size="sm",
                style={"fontSize": "0.85rem", "fontFamily": "var(--bs-font-monospace)"},
            ),
        ),
        dbc.Col([
            dbc.Button("Save", id="save-tags-btn", size="sm",
                       color="primary", outline=True, className="mb-1 text-nowrap"),
            html.Div(id="tags-feedback", className="small text-success"),
        ], width="auto", className="d-flex flex-column align-items-start ps-2"),
    ], className="mb-2 g-2 align-items-center")

    # ── Always-visible notes area ─────────────────────────────────────────
    notes_area = dbc.Row([
        dbc.Col(
            html.Small("Notes", className="text-muted fw-bold text-uppercase text-nowrap"),
            width="auto", className="d-flex align-items-start pt-1",
        ),
        dbc.Col(
            dbc.Textarea(
                id="run-notes-input",
                value=run.notes or "",
                placeholder="Add notes about this run…",
                rows=2,
                style={"fontSize": "0.85rem", "resize": "vertical"},
            ),
        ),
        dbc.Col([
            dbc.Button("Save", id="save-notes-btn", size="sm",
                       color="primary", outline=True, className="mb-1 text-nowrap"),
            html.Div(id="notes-feedback", className="small text-success"),
        ], width="auto", className="d-flex flex-column align-items-start ps-2"),
    ], className="mb-3 g-2 align-items-start")

    # ── Details pane ─────────────────────────────────────────────────────
    details_pane = [
        dbc.Row([params_col, scalars_col], className="mb-4"),
        *provenance_section,
        *([
            html.H6("Resources",
                    className="text-muted text-uppercase small fw-bold mb-2 mt-2"),
            *resource_sections,
        ] if resource_sections else []),
    ]

    # ── Plots pane ────────────────────────────────────────────────────────
    plots_pane = [
        *([
            dbc.Row([
                dbc.Col(
                    dbc.Button("＋ Add plot", id="run-add-plot-btn", size="sm",
                               color="primary", outline=True),
                    width="auto",
                ),
                dbc.Col(
                    dbc.Button("↺ Reset plots", id="reset-run-plots-btn", size="sm",
                               color="secondary", outline=True),
                    width="auto",
                ),
                dbc.Col(
                    dbc.RadioItems(
                        id="run-layout-cols-select",
                        options=[{"label": "1 col", "value": 1},
                                 {"label": "2 cols", "value": 2}],
                        value=1, inline=True,
                        inputClassName="me-1", className="small",
                    ),
                    width="auto", className="ms-auto",
                ),
            ], align="center", className="mb-2"),
            html.Div(id="run-plot-cards-area"),
        ] if array_1d_names else [
            dbc.Alert("No 1D array observables recorded.", color="secondary",
                      className="py-2"),
            html.Div([
                dbc.Button(id="run-add-plot-btn", style={"display": "none"}),
                dbc.Button(id="reset-run-plots-btn", style={"display": "none"}),
                dbc.RadioItems(id="run-layout-cols-select", value=1,
                               style={"display": "none"}),
                html.Div(id="run-plot-cards-area"),
            ], style={"display": "none"}),
        ]),
        *([
            html.H6("2D Array Observables",
                    className="text-muted text-uppercase small fw-bold mb-2 mt-3"),
            *array_nd_sections,
        ] if array_nd_sections else []),
    ]

    return html.Div([
        dcc.Location(id="run-location"),
        dcc.Store(id="run-page-run-id", data=run_uuid),
        dcc.Store(id="run-page-sweep-id", data=run.sweep_id),
        dcc.Store(id="run-plot-cards-store", data=initial_run_plot_store),
        header,
        tags_area,
        notes_area,

        dbc.Tabs([
            dbc.Tab(details_pane, label="Details", tab_id="tab-details",
                    className="pt-3"),
            dbc.Tab(plots_pane,   label="Plots",   tab_id="tab-plots",
                    className="pt-3"),
            *([] if not visual_sections else [
                dbc.Tab(
                    visual_sections, label=f"Visuals ({len(visual_sections)})",
                    tab_id="tab-visuals", className="pt-3",
                ),
            ]),
            dbc.Tab(html.Div(id="run-named-plots-content"), label="Named plots", tab_id="tab-named-plots",
                    className="pt-3"),
        ], id="run-tabs", active_tab="tab-details"),

        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle("Delete run?")),
            dbc.ModalBody(
                f"Permanently delete Run #{rid} and all its values, resources, and array data. "
                "Stored files shared with other runs will not be removed."
            ),
            dbc.ModalFooter([
                dbc.Button("Cancel", id="cancel-delete-run-btn",
                           color="secondary", outline=True, className="me-2"),
                dbc.Button("Delete", id="confirm-delete-run-btn", color="danger"),
            ]),
        ], id="delete-run-modal", is_open=False),

        dbc.Modal([
            dbc.ModalHeader(dbc.ModalTitle("sbatch script")),
            dbc.ModalBody(
                html.Pre(id="slurm-script-content",
                         className="small mb-0",
                         style={"maxHeight": "60vh", "overflowY": "auto",
                                "background": "#f8f9fa", "padding": "0.75rem",
                                "borderRadius": "4px", "whiteSpace": "pre"}),
            ),
        ], id="slurm-script-modal", is_open=False, size="lg"),

        dcc.Store(id="slurm-script-path-store", data=slurm_script_path),
        dcc.Store(id="run-popout-trigger", data=None),
        dcc.Store(id="run-bookmark-sync-store", data=None),

        # Datalist for column-name autocomplete on filter inputs
        html.Datalist(id="run-cols-datalist", children=[
            html.Option(value=c) for c in (["index"] + array_1d_names)
        ]),

        dbc.Modal([
            dbc.ModalHeader(
                dbc.ModalTitle(id="run-popout-title"),
                close_button=True,
            ),
            dbc.ModalBody([
                dcc.Graph(
                    id="run-popout-graph",
                    config={"displayModeBar": True,
                            "toImageButtonOptions": {"format": "png", "scale": 2}},
                    style={"height": "82vh"},
                ),
                html.Div(id="run-popout-note", className="mt-2 px-1"),
            ], className="p-1", style={"overflowY": "auto"}),
        ], id="run-popout-modal", fullscreen=True, is_open=False),
    ])


# ── Callbacks: persist active tab ────────────────────────────────────────────

@callback(
    Output("run-tabs", "active_tab"),
    Input("run-tab-pref", "data"),
)
def restore_run_tab(pref):
    return pref or "tab-details"


@callback(
    Output("run-tab-pref", "data"),
    Input("run-tabs", "active_tab"),
    prevent_initial_call=True,
)
def save_run_tab(active_tab):
    return active_tab


# ── Callback: save tags ───────────────────────────────────────────────────────

def _parse_tags(raw: str) -> dict:
    result = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if "=" in part:
            k, _, v = part.partition("=")
            k = k.strip()
            if k:
                result[k] = v.strip()
    return result


@callback(
    Output("tags-feedback", "children"),
    Input("save-tags-btn", "n_clicks"),
    State("run-tags-input", "value"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def save_tags(n_clicks, raw, run_id):
    if not n_clicks or run_id is None or state.store is None:
        return dash.no_update
    state.store.update_run_tags_by_uuid(run_id, _parse_tags(raw))
    return "Saved ✓"


# ── Callback: save notes ──────────────────────────────────────────────────────

@callback(
    Output("notes-feedback", "children"),
    Input("save-notes-btn", "n_clicks"),
    State("run-notes-input", "value"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def save_notes(n_clicks, notes, run_id):
    if not n_clicks or run_id is None or state.store is None:
        return dash.no_update
    state.store.update_run_notes_by_uuid(run_id, notes or "")
    return "Saved ✓"


# ── Callback: named plots tab ─────────────────────────────────────────────────

@callback(
    Output("run-named-plots-content", "children"),
    Input("run-tabs", "active_tab"),
    Input("run-plot-cards-store", "data"),
    State("run-page-run-id", "data"),
    prevent_initial_call=False,
)
def refresh_run_named_plots(_tab, _store, run_id):
    if not run_id or not state.store:
        return html.Div()
    run = state.store.get_run_by_uuid(run_id)
    if run is None:
        return html.Div()
    return _run_named_plots_section(run.id)


# ── Callback: bookmark toggle ────────────────────────────────────────────────

@callback(
    Output("run-bookmark-btn", "children"),
    Output("run-bookmark-btn", "className"),
    Input("run-bookmark-btn", "n_clicks"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def toggle_run_bookmark_btn(n_clicks, run_id):
    if not n_clicks or run_id is None or not state.store:
        return dash.no_update, dash.no_update
    try:
        new_state = state.store.toggle_run_bookmark_by_uuid(run_id)
    except Exception:
        return dash.no_update, dash.no_update
    cls = "py-0 px-1 text-warning" if new_state else "py-0 px-1 text-muted"
    return ("★" if new_state else "☆"), cls


# ── Callbacks: delete run ─────────────────────────────────────────────────────

@callback(
    Output("delete-run-modal", "is_open"),
    Input("delete-run-btn", "n_clicks"),
    Input("cancel-delete-run-btn", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_delete_modal(_open, _cancel):
    return dash.callback_context.triggered_id == "delete-run-btn"


@callback(
    Output("run-location", "pathname"),
    Input("confirm-delete-run-btn", "n_clicks"),
    State("run-page-run-id", "data"),
    State("run-page-sweep-id", "data"),
    prevent_initial_call=True,
)
def execute_delete_run(n_clicks, run_id, sweep_id):
    if not n_clicks or run_id is None:
        return dash.no_update
    if state.store:
        run = state.store.get_run_by_uuid(run_id)
        if run:
            safe_hashes = state.store.delete_run(run.id)
            if state.array_store:
                state.array_store.delete_run(run.id)
            if state.resource_store:
                for fhash in safe_hashes:
                    state.resource_store.delete_file(fhash)
        if sweep_id:
            s = state.store.get_sweep(int(sweep_id))
            if s:
                return f"/sweep/{s.uuid}"
    return f"/sweep/{sweep_id}"


# ── Callback: show sbatch script ─────────────────────────────────────────────

@callback(
    Output("slurm-script-modal", "is_open"),
    Output("slurm-script-content", "children"),
    Input("slurm-script-btn", "n_clicks"),
    State("slurm-script-path-store", "data"),
    prevent_initial_call=True,
)
def show_slurm_script(n_clicks, script_path):
    if not n_clicks or not script_path:
        return False, ""
    try:
        content = Path(script_path).read_text()
    except Exception as exc:
        content = f"Could not read {script_path}:\n{exc}"
    return True, content


# ── Callback: toggle packages collapse ───────────────────────────────────────

@callback(
    Output("prov-pkgs-collapse", "is_open"),
    Input("prov-pkgs-toggle", "n_clicks"),
    State("prov-pkgs-collapse", "is_open"),
    prevent_initial_call=True,
)
def toggle_prov_pkgs(n, is_open):
    return not is_open


# ── Callback: open resource info modal ────────────────────────────────────────

@callback(
    Output("resource-info-trigger", "data"),
    Input({"type": "resource-info-btn", "index": dash.ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def open_resource_info(_n_clicks):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update
    tid = ctx.triggered_id
    if isinstance(tid, dict) and tid.get("type") == "resource-info-btn":
        return tid["index"]
    return dash.no_update


# ── Run-page plot card system ─────────────────────────────────────────────────

def _make_run_initial_store(
    run_id: int,
    array_names: list[str],
    template_cards=None,
) -> dict:
    return make_run_initial_store(run_id, array_names, template_cards)


def _render_run_card(cfg, df, all_cols, params, scalar_obs, none_opt, n_cols=1, sweep_id=None, *, context_prefix: str = ""):
    cid = cfg["id"]
    col_opts = [{"label": c, "value": c} for c in all_cols]
    obs_opts  = [{"label": c, "value": c} for c in scalar_obs]
    pt = cfg.get("plot_type", "line")
    raw_h = cfg.get("height", _AR_DEFAULT)
    # migrate old pixel-height configs (ints like 300/450/650) to aspect-ratio
    try:
        raw_h = float(raw_h)
    except (TypeError, ValueError):
        raw_h = _AR_DEFAULT
    aspect_ratio = raw_h if raw_h <= 4.0 else round(raw_h / _REF_WIDTH, 4)
    graph_height = max(150, int(aspect_ratio * _REF_WIDTH))
    controls_open = cfg.get("controls_open", False)
    minimized = cfg.get("minimized", False)

    ctrl_width  = 4 if n_cols == 2 else 3
    graph_width = 12 if not controls_open else (8 if n_cols == 2 else 9)

    def dd(ctrl, opts, val, placeholder="", **kw):
        return dcc.Dropdown(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": ctrl},
            options=opts, value=val or None,
            placeholder=placeholder, clearable=True, className="mb-2", **kw,
        )

    def label(txt):
        return html.Small(txt, className="text-muted d-block mt-1")

    needs_single_y = pt not in ("histogram", "subplots")
    needs_multi_y  = pt == "subplots"
    color_label    = "Color variable" if pt != "heatmap" else "Value (color)"
    y_label        = (
        "Y left axis" if pt == "dual_y"
        else ("Y axis" if pt != "heatmap" else "Y parameter")
    )
    effective_name = cfg.get("name") or _auto_name(cfg, context_prefix)

    controls = dbc.Col([
        label("Plot name"),
        dbc.Input(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "name"},
            value=cfg.get("name", ""),
            placeholder=effective_name,
            debounce=True,
            size="sm",
            className="mb-2",
            style={"fontSize": "0.82rem", "fontFamily": "var(--bs-font-monospace)"},
        ),

        label("Plot type"),
        dcc.Dropdown(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "plot_type"},
            options=_PLOT_TYPES, value=pt, clearable=False, className="mb-2",
        ),
        label("X axis (shared)") if needs_multi_y else label("X axis"),
        dd("x", col_opts, cfg.get("x"), "X axis"),

        *([
            label("Y series — each gets its own panel"),
            dcc.Checklist(
                id={"type": "run-card-ctrl", "index": cid, "ctrl": "y_multi"},
                options=[{"label": c, "value": c} for c in all_cols],
                value=cfg.get("y_multi") or [],
                labelStyle={"display": "block", "fontSize": "0.85em"},
                inputClassName="me-1", className="mb-2",
            ),
            dbc.Checklist(
                id={"type": "run-card-ctrl", "index": cid, "ctrl": "overlay"},
                options=[{"label": "Overlay on one axis", "value": "on"}],
                value=cfg.get("overlay") or [],
                switch=True, className="mb-2 small",
            ),
        ] if needs_multi_y else []),

        *([
            label(y_label),
            dd("y", obs_opts if pt not in ("heatmap", "dual_y") else col_opts,
               cfg.get("y"), "Y axis"),
        ] if needs_single_y else []),

        # Dual-Y right axis + per-axis scale/color
        *([
            label("Y right axis"),
            dd("y2", col_opts, cfg.get("y2"), "Y right axis"),
            dbc.Row([
                dbc.Col([
                    label("Left Y scale"),
                    dcc.RadioItems(
                        id={"type": "run-card-ctrl", "index": cid, "ctrl": "y_scale"},
                        options=_SCALES, value=cfg.get("y_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
                dbc.Col([
                    label("Right Y scale"),
                    dcc.RadioItems(
                        id={"type": "run-card-ctrl", "index": cid, "ctrl": "y2_scale"},
                        options=_SCALES, value=cfg.get("y2_scale", "linear"),
                        inline=True, inputClassName="me-1", className="mb-2 small",
                    ),
                ], width=6),
            ]),
            dbc.Row([
                dbc.Col([
                    label("Left axis color"),
                    dbc.Input(
                        id={"type": "run-card-ctrl", "index": cid, "ctrl": "y1_color"},
                        type="color", value=cfg.get("y1_color", "#636EFA"),
                        style={"height": "30px", "width": "48px", "padding": "2px",
                               "cursor": "pointer"},
                        className="mb-2",
                    ),
                ], width=6),
                dbc.Col([
                    label("Right axis color"),
                    dbc.Input(
                        id={"type": "run-card-ctrl", "index": cid, "ctrl": "y2_color"},
                        type="color", value=cfg.get("y2_color", "#EF553B"),
                        style={"height": "30px", "width": "48px", "padding": "2px",
                               "cursor": "pointer"},
                        className="mb-2",
                    ),
                ], width=6),
            ]),
        ] if pt == "dual_y" else []),

        label(color_label),
        dd("color", none_opt + (obs_opts if pt == "heatmap" else col_opts),
           cfg.get("color")),

        *([dbc.Row([
            dbc.Col([
                label("X scale"),
                dcc.RadioItems(
                    id={"type": "run-card-ctrl", "index": cid, "ctrl": "x_scale"},
                    options=_SCALES, value=cfg.get("x_scale", "linear"),
                    inline=True, inputClassName="me-1", className="mb-2 small",
                ),
            ], width=6),
            dbc.Col([
                label("Y scale"),
                dcc.RadioItems(
                    id={"type": "run-card-ctrl", "index": cid, "ctrl": "y_scale"},
                    options=_SCALES, value=cfg.get("y_scale", "linear"),
                    inline=True, inputClassName="me-1", className="mb-2 small",
                ),
            ], width=6),
        ])] if pt != "dual_y" else []),

        label("Colorscale"),
        dcc.Dropdown(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "colorscale"},
            options=[{"label": c, "value": c} for c in _COLORSCALES],
            value=cfg.get("colorscale", "Viridis"),
            clearable=False, className="mb-2",
        ),

        label("Aspect ratio"),
        dcc.Slider(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "height"},
            min=_AR_MIN, max=_AR_MAX, step=0.01,
            value=aspect_ratio,
            marks=_AR_MARKS,
            tooltip={"placement": "bottom", "always_visible": True,
                     "template": "{value:.2f}"},
            className="mb-4",
        ),

        label("Filter  (pandas query syntax)"),
        dbc.Textarea(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "filter_expr"},
            value=cfg.get("filter_expr", ""),
            placeholder="e.g. index < 500",
            debounce=True,
            rows=2,
            style={"resize": "none", "fontSize": "0.82rem",
                   "fontFamily": "var(--bs-font-monospace)"},
            className="mb-1",
        ),
        dcc.Dropdown(
            id={"type": "run-card-col-insert", "index": cid},
            options=col_opts,
            value=None,
            placeholder="⊕ column name…",
            clearable=True,
            searchable=True,
            className="mb-2",
            style={"fontSize": "0.8rem"},
        ),

        *([
            html.Small("Marker size", className="text-muted d-block mt-1"),
            dcc.Slider(
                id={"type": "run-card-ctrl", "index": cid, "ctrl": "marker_size"},
                min=3, max=20, step=1, value=cfg.get("marker_size", 8),
                marks={3: "3", 10: "10", 20: "20"}, className="mb-3",
            ),
        ] if pt in ("scatter", "line") else []),

        *([
            html.Small("Bins", className="text-muted d-block mt-1"),
            dcc.Slider(
                id={"type": "run-card-ctrl", "index": cid, "ctrl": "nbins"},
                min=5, max=100, step=5, value=cfg.get("nbins", 20),
                marks={5: "5", 50: "50", 100: "100"}, className="mb-3",
            ),
        ] if pt == "histogram" else []),

    ], width=ctrl_width, className="border-end pe-3")

    note_val  = cfg.get("note", "")
    note_open = cfg.get("note_open", bool(note_val))
    note_cls  = "py-0 px-1 text-warning" if note_val else "py-0 px-1 text-muted"
    bm_cls    = "py-0 px-1 text-warning" if cfg.get("bookmarked") else "py-0 px-1 text-muted"
    tmpl_badge = (
        [dbc.Badge("template", color="info", pill=True,
                   className="ms-2 small", title=f"From template: {cfg.get('template_name','')}")]
        if cfg.get("from_template") else []
    )

    # Minimized header — skip figure entirely
    if minimized:
        cx = cfg.get("x") or ""
        if pt == "subplots":
            summary = f"  {cx} × [{', '.join(cfg.get('y_multi') or [])}]" if cx else ""
        elif pt == "histogram":
            summary = f"  {cx}" if cx else ""
        elif pt == "dual_y":
            summary = (
                f"  {cx}: {cfg.get('y','')} / {cfg.get('y2','')}" if cx else ""
            )
        else:
            summary = f"  {cx} vs {cfg.get('y', '')}" if cx else ""
        name_badge = (
            [html.Span(f"  {cfg.get('name','')}", className="text-info small ms-1 font-monospace")]
            if cfg.get("name") else []
        )
        return dbc.Card([dbc.CardHeader(dbc.Row([
            dbc.Col(html.Span([
                html.Span(f"Plot {cid + 1}", className="fw-semibold"),
                *name_badge,
                html.Span(summary, className="text-muted small ms-1"),
                *tmpl_badge,
            ]), width="auto"),
            dbc.Col(
                dbc.Button("▼", id={"type": "run-minimize-card-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-2 text-muted", title="Restore"),
                width="auto",
            ),
            dbc.Col(dbc.Button("📌", id={"type": "run-card-bookmark-btn", "index": cid},
                               size="sm", color="link", n_clicks=0,
                               className=bm_cls, title="Pin plot"),
                    width="auto"),
            dbc.Col(dbc.Button("⤢", id={"type": "run-card-popout-btn", "index": cid},
                               size="sm", color="link", n_clicks=0,
                               className="py-0 px-1 text-muted", title="Pop out"),
                    width="auto"),
            dbc.Col(dbc.Button("📝", id={"type": "run-card-note-btn", "index": cid},
                               size="sm", color="link", n_clicks=0,
                               className=note_cls, title="Toggle note"),
                    width="auto"),
            dbc.Col(
                dbc.Button("×", id={"type": "run-remove-card-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-2 text-muted"),
                width="auto", className="ms-auto",
            ),
        ], align="center", className="g-2"))], className="mb-2 shadow-sm")

    fig = _build_figure(cfg, df, params, scalar_obs)

    graph_col = dbc.Col(
        dcc.Graph(
            id={"type": "run-card-graph", "index": cid},
            figure=fig,
            config={
                "displayModeBar": True,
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
    y_obs = cfg.get("y", "")
    compare_link = (
        html.A("⇉", href=f"/compare/{sweep_id}?obs={y_obs}",
               className="btn btn-sm btn-link py-0 px-1 text-info",
               title="Compare across runs", target="_self")
        if sweep_id and y_obs else html.Span()
    )
    header = dbc.CardHeader(dbc.Row([
        dbc.Col(html.Span([
            html.Span(f"Plot {cid + 1}", className="fw-semibold"),
            *(
                [html.Span(f"  {name_val_disp}",
                           className="text-info small ms-1 font-monospace")]
                if name_val_disp else []
            ),
            *tmpl_badge,
        ]), width="auto"),
        dbc.Col(
            dbc.Button(toggle_label,
                       id={"type": "run-toggle-controls-btn", "index": cid},
                       size="sm", color="secondary", outline=True, n_clicks=0,
                       className="py-0 px-2"),
            width="auto",
        ),
        dbc.Col(compare_link, width="auto"),
        dbc.Col(dbc.Button("📌", id={"type": "run-card-bookmark-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className=bm_cls, title="Pin plot"),
                width="auto"),
        dbc.Col(dbc.Button("⤢", id={"type": "run-card-popout-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className="py-0 px-1 text-muted", title="Pop out"),
                width="auto"),
        dbc.Col(dbc.Button("📝", id={"type": "run-card-note-btn", "index": cid},
                           size="sm", color="link", n_clicks=0,
                           className=note_cls, title="Toggle note"),
                width="auto"),
        dbc.Col(
            dbc.Button("▲", id={"type": "run-minimize-card-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className="py-0 px-2 text-muted", title="Minimize"),
            width="auto",
        ),
        dbc.Col(
            dbc.Button("×", id={"type": "run-remove-card-btn", "index": cid},
                       size="sm", color="link", n_clicks=0,
                       className="py-0 px-2 text-muted"),
            width="auto", className="ms-auto",
        ),
    ], align="center", className="g-2"))

    footer = dbc.CardFooter(
        dbc.Textarea(
            id={"type": "run-card-ctrl", "index": cid, "ctrl": "note"},
            value=note_val, placeholder="Add a note about this plot…",
            debounce=True, rows=3,
            style={"resize": "vertical", "fontSize": "0.82rem"},
        ), className="p-2",
    ) if note_open else html.Span()

    body = [controls, graph_col] if controls_open else [graph_col]
    return dbc.Card([header, dbc.CardBody(dbc.Row(body)), footer], className="mb-4 shadow-sm")


@callback(
    Output("run-plot-cards-store", "data"),
    Input("run-add-plot-btn", "n_clicks"),
    Input("run-layout-cols-select", "value"),
    Input({"type": "run-remove-card-btn",       "index": dash.ALL}, "n_clicks"),
    Input({"type": "run-minimize-card-btn",     "index": dash.ALL}, "n_clicks"),
    Input({"type": "run-toggle-controls-btn",   "index": dash.ALL}, "n_clicks"),
    Input({"type": "run-card-note-btn",         "index": dash.ALL}, "n_clicks"),
    Input({"type": "run-card-bookmark-btn",     "index": dash.ALL}, "n_clicks"),
    Input({"type": "run-card-ctrl", "index": dash.ALL, "ctrl": dash.ALL}, "value"),
    State("run-plot-cards-store", "data"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def update_run_plot_store(_add, _cols, _removes, _mins, _toggles, _note_btns, _bm_btns, _vals, store, run_id):
    ctx = dash.callback_context
    if not ctx.triggered or store is None:
        return dash.no_update
    tid = ctx.triggered_id

    if tid == "run-layout-cols-select":
        new_cols = ctx.triggered[0]["value"] or 1
        return {**store, "cols": new_cols} if store.get("cols") != new_cols else dash.no_update

    if tid == "run-add-plot-btn":
        new_id = store["next_id"]
        params     = store.get("params", [])
        scalar_obs = store.get("scalar_obs", [])
        return {**store, "next_id": new_id + 1,
                "cards": store["cards"] + [
                    _default_card(new_id, params, scalar_obs,
                                  controls_open=True, plot_type="line",
                                  x=params[0] if params else "")
                ]}

    if isinstance(tid, dict) and tid.get("type") == "run-remove-card-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        return {**store, "cards": [c for c in store["cards"] if c["id"] != tid["index"]]}

    if isinstance(tid, dict) and tid.get("type") == "run-toggle-controls-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        return {**store, "cards": [
            {**c, "controls_open": not c.get("controls_open", False)} if c["id"] == cid else c
            for c in store["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "run-card-note-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        return {**store, "cards": [
            {**c, "note_open": not c.get("note_open", False)} if c["id"] == cid else c
            for c in store["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "run-card-bookmark-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        card = next((c for c in store["cards"] if c["id"] == cid), None)
        if card is None or not state.store:
            return dash.no_update
        currently_bm = card.get("bookmarked", False)
        db_id = card.get("db_id")
        existing_plot = state.store.get_named_plot(db_id) if db_id else None
        if currently_bm and existing_plot:
            updated = state.store.toggle_named_plot_bookmark(db_id)
            new_bm, new_db_id = updated.bookmarked, db_id
        else:
            ctx_prefix = f"run{run_id}_" if run_id else ""
            name = card.get("name") or _auto_name(card, ctx_prefix)
            clean = {k: v for k, v in card.items() if k not in ("id", "db_id", "bookmarked")}
            clean["name"] = name
            saved = state.store.upsert_named_plot(
                catalogue_id=state.catalogue_id,
                name=name, config=clean, bookmarked=True, uuid=db_id,
            )
            if run_id:
                existing = state.store.list_plot_refs(saved.id)
                _run_ref_obj = state.store.get_run_by_uuid(run_id)
                rid_int = _run_ref_obj.id if _run_ref_obj else None
                if rid_int is not None:
                    already_ref = any(
                        rid_int in (_json.loads(r.run_ids_json) if r.run_ids_json else [])
                        for r in existing
                    )
                    if not already_ref:
                        state.store.set_plot_refs(saved.id, [
                            *({"sweep_id": r.sweep_id} if r.sweep_id else {"run_ids": _json.loads(r.run_ids_json or "[]"), "label": r.label, "aliases": _json.loads(r.aliases_json or "{}")} for r in existing),
                            {"run_ids": [rid_int]},
                        ])
            new_bm, new_db_id = True, saved.uuid
        return {**store, "cards": [
            {**c, "bookmarked": new_bm, "db_id": new_db_id,
             "name": c.get("name") or _auto_name(c, f"run{run_id}_" if run_id else "")}
            if c["id"] == cid else c
            for c in store["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "run-minimize-card-btn":
        if not ctx.triggered[0]["value"]:
            return dash.no_update
        cid = tid["index"]
        return {**store, "cards": [
            {**c, "minimized": not c.get("minimized", False)} if c["id"] == cid else c
            for c in store["cards"]
        ]}

    if isinstance(tid, dict) and tid.get("type") == "run-card-ctrl":
        cid  = tid["index"]
        ctrl = tid["ctrl"]
        new_val = ctx.triggered[0]["value"]
        if new_val is None:
            new_val = [] if ctrl in ("y_multi", "overlay") else ""
        updated = []
        changed = False
        for c in store["cards"]:
            if c["id"] == cid:
                stored = c.get(ctrl)
                if stored is None:
                    stored = [] if ctrl in ("y_multi", "overlay") else ""
                if stored != new_val:
                    c = {**c, ctrl: new_val}
                    changed = True
            updated.append(c)
        return {**store, "cards": updated} if changed else dash.no_update

    return dash.no_update


@callback(
    Output("run-plot-cards-area", "children"),
    Input("run-plot-cards-store", "data"),
    State("run-page-run-id", "data"),
    State("run-page-sweep-id", "data"),
    prevent_initial_call=False,
)
def render_run_plot_cards(store, run_id, sweep_id):
    if not store or not run_id or not state.store:
        return []

    # Load 1D arrays fresh from HDF5 and build DataFrame
    array_names = store.get("scalar_obs", [])
    params      = store.get("params", [])
    df = pd.DataFrame()
    if array_names and state.array_store:
        arrays: dict[str, np.ndarray] = {}
        _run_obj = state.store.get_run_by_uuid(run_id)
        obs_map = {o.id: o for o in state.store.list_observables(
            _run_obj.sweep_id
        )} if _run_obj else {}
        values = state.store.list_values_for_run(_run_obj.id) if _run_obj else []
        for val in values:
            obs = obs_map.get(val.observable_id)
            if obs and obs.name in array_names and val.array_key:
                try:
                    arr = state.array_store.read(val.array_key)
                    if arr.ndim == 1:
                        arrays[obs.name] = arr
                except Exception:
                    pass
        if arrays:
            max_len = max(len(a) for a in arrays.values())
            df_data: dict = {"index": list(range(max_len))}
            for name, arr in arrays.items():
                padded = [float(arr[i]) if i < len(arr) else None for i in range(max_len)]
                df_data[name] = padded
            df = pd.DataFrame(df_data)

    all_cols  = ["index"] + [n for n in array_names if n != "index"]
    none_opt  = [{"label": "— none —", "value": ""}]
    n_cols    = store.get("cols", 1)
    col_width = 12 // n_cols

    ctx_prefix = f"run{run_id}_" if run_id else ""
    card_cols = [
        dbc.Col(_render_run_card(cfg, df, all_cols, params, array_names, none_opt, n_cols,
                                 sweep_id=sweep_id, context_prefix=ctx_prefix),
                width=col_width)
        for cfg in store["cards"]
    ]
    rows_out = []
    for i in range(0, len(card_cols), n_cols):
        rows_out.append(dbc.Row(card_cols[i: i + n_cols], className="mb-0"))
    return rows_out


# ── Callback: column-name insert for run filter inputs ───────────────────────

@callback(
    Output({"type": "run-card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "value"),
    Output({"type": "run-card-col-insert", "index": dash.ALL}, "value"),
    Input({"type": "run-card-col-insert", "index": dash.ALL}, "value"),
    State({"type": "run-card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "value"),
    State({"type": "run-card-col-insert", "index": dash.ALL}, "id"),
    State({"type": "run-card-ctrl", "index": dash.ALL, "ctrl": "filter_expr"}, "id"),
    prevent_initial_call=True,
)
def insert_col_into_run_card_filter(insert_vals, filter_vals, insert_ids, filter_ids):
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


# ── Callbacks: run plot config persistence ────────────────────────────────────

@callback(
    Output("run-plot-cards-store", "data", allow_duplicate=True),
    Input("run-page-sweep-id", "data"),
    State("global-run-plot-store", "data"),
    State("run-page-run-id", "data"),
    State("run-plot-cards-store", "data"),
    prevent_initial_call="initial_duplicate",
)
def restore_run_plot_config(sweep_id, global_store, run_id, current_store):
    scalar_obs = (current_store or {}).get("scalar_obs", [])
    params = (current_store or {}).get("params", [])

    saved = (global_store or {}).get(str(sweep_id)) if sweep_id else None
    if saved:
        base = {
            **saved,
            "run_uuid": run_id if run_id else saved.get("run_uuid"),
            "scalar_obs": scalar_obs or saved.get("scalar_obs", []),
            "params": params or saved.get("params", []),
        }
    elif current_store:
        base = current_store
    else:
        return dash.no_update

    # Merge named plots saved for this run
    if run_id and state.store:
        _run_obj = state.store.get_run_by_uuid(run_id)
        _run_int_id = _run_obj.id if _run_obj else None
        db_cards = state.store.list_named_plots_for_run(_run_int_id) if _run_int_id else []
        if db_cards:
            cards = list(base.get("cards", []))
            next_id = base.get("next_id", 1)
            by_name = {c.get("name"): i for i, c in enumerate(cards) if c.get("name")}
            for pc in db_cards:
                cfg = _json.loads(pc.config_json)
                cfg["db_id"] = pc.uuid
                cfg["bookmarked"] = pc.bookmarked
                if pc.name in by_name:
                    cfg["id"] = cards[by_name[pc.name]]["id"]
                    cards[by_name[pc.name]] = cfg
                else:
                    cfg["id"] = next_id
                    next_id += 1
                    cards.append(cfg)
            base = {**base, "cards": cards,
                    "next_id": max(next_id, base.get("next_id", 1))}

    # Re-inject sweep template cards that may be absent (e.g. added after last save)
    if sweep_id and state.store:
        templates = state.store.list_templates_for_sweep(int(sweep_id))
        existing_tmpl_names = {
            c.get("template_name")
            for c in base.get("cards", [])
            if c.get("from_template")
        }
        cards = list(base.get("cards", []))
        next_id = base.get("next_id", len(cards))
        for pc in templates:
            if pc.name not in existing_tmpl_names:
                try:
                    cfg = _json.loads(pc.config_json)
                except Exception:
                    continue
                cfg["id"] = next_id
                cfg["db_id"] = None
                cfg["bookmarked"] = False
                cfg["from_template"] = True
                cfg["template_name"] = pc.name
                cards.append(cfg)
                next_id += 1
        base = {**base, "cards": cards, "next_id": next_id}

    return base


@callback(
    Output("run-bookmark-sync-store", "data"),
    Input("run-plot-cards-store", "data"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def sync_run_bookmarked_to_db(store, run_id):
    if not store or not run_id or not state.store:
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
    Output("global-run-plot-store", "data"),
    Input("run-plot-cards-store", "data"),
    State("run-page-sweep-id", "data"),
    State("global-run-plot-store", "data"),
    prevent_initial_call=True,
)
def persist_run_plot_config(store_data, sweep_id, global_store):
    if not store_data or not sweep_id:
        return dash.no_update
    updated = dict(global_store or {})
    updated[str(sweep_id)] = store_data
    return updated


@callback(
    Output("run-plot-cards-store", "data", allow_duplicate=True),
    Input("reset-run-plots-btn", "n_clicks"),
    State("run-page-run-id", "data"),
    State("run-page-sweep-id", "data"),
    State("run-plot-cards-store", "data"),
    prevent_initial_call=True,
)
def reset_run_plots(n_clicks, run_id, sweep_id, current_store):
    if not n_clicks or not run_id:
        return dash.no_update
    array_names = (current_store or {}).get("scalar_obs", [])
    templates = (
        state.store.list_templates_for_sweep(int(sweep_id))
        if sweep_id and state.store else []
    )
    _run_reset_obj = state.store.get_run_by_uuid(run_id) if state.store else None
    return _make_run_initial_store(_run_reset_obj.id if _run_reset_obj else 0, array_names, templates)


# ── Callbacks: run plot pop-out ───────────────────────────────────────────────

@callback(
    Output("run-popout-trigger", "data"),
    Input({"type": "run-card-popout-btn", "index": dash.ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def trigger_run_popout(n_clicks):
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
    Output("run-popout-modal", "is_open"),
    Output("run-popout-graph", "figure"),
    Output("run-popout-graph", "style"),
    Output("run-popout-title", "children"),
    Output("run-popout-note", "children"),
    Input("run-popout-trigger", "data"),
    State("run-plot-cards-store", "data"),
    State("run-page-run-id", "data"),
    prevent_initial_call=True,
)
def render_run_popout(card_id, store_data, run_id):
    if card_id is None or not store_data or not run_id:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    cards = store_data.get("cards", [])
    cfg = next((c for c in cards if c["id"] == card_id), None)
    if cfg is None:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    array_names = store_data.get("scalar_obs", [])
    params      = store_data.get("params", [])

    df = pd.DataFrame()
    if array_names and state.array_store:
        arrays: dict[str, np.ndarray] = {}
        _run_obj = state.store.get_run_by_uuid(run_id)
        obs_map = {o.id: o for o in state.store.list_observables(
            _run_obj.sweep_id
        )} if _run_obj else {}
        values = state.store.list_values_for_run(_run_obj.id) if _run_obj else []
        for val in values:
            obs = obs_map.get(val.observable_id)
            if obs and obs.name in array_names and val.array_key:
                try:
                    arr = state.array_store.read(val.array_key)
                    if arr.ndim == 1:
                        arrays[obs.name] = arr
                except Exception:
                    pass
        if arrays:
            max_len = max(len(a) for a in arrays.values())
            df_data: dict = {"index": list(range(max_len))}
            for name, arr in arrays.items():
                padded = [float(arr[i]) if i < len(arr) else None for i in range(max_len)]
                df_data[name] = padded
            df = pd.DataFrame(df_data)

    all_cols = ["index"] + [n for n in array_names if n != "index"]
    fig = _build_figure(cfg, df, params, array_names)

    pt    = cfg.get("plot_type", "scatter")
    x_lbl = cfg.get("x") or ""
    y_lbl = cfg.get("y") or ""
    if pt == "subplots":
        title = f"Plot {card_id + 1}  ·  {x_lbl} × [{', '.join(cfg.get('y_multi') or [])}]"
    elif pt == "histogram":
        title = f"Plot {card_id + 1}  ·  {x_lbl}"
    else:
        title = f"Plot {card_id + 1}  ·  {x_lbl} vs {y_lbl}"
    if cfg.get("name"):
        title += f"  ·  {cfg['name']}"

    note_val = cfg.get("note", "")
    note_div = html.Blockquote(
        [html.Em(note_val)],
        className="border-start border-warning ps-3 mt-2 text-muted small",
    ) if note_val else html.Span()

    return True, fig, _popout_graph_style(cfg), title, note_div


# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_text_resource(r) -> bool:
    if r.mime_type and r.mime_type.startswith("text/"):
        return True
    if r.resource_type.lower() in _TEXT_TYPES:
        return True
    suffix = r.name.rsplit(".", 1)[-1].lower() if "." in r.name else ""
    return suffix in {"txt", "log", "out", "err", "csv", "json", "yaml", "yml",
                      "sh", "py", "dat", "stdout", "stderr"}


def _text_preview(r) -> str | None:
    if state.resource_store is None:
        return None
    try:
        path = _resource_path(r, state.resource_store)
        if not path.exists():
            return None
        lines = []
        with path.open("r", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= _PREVIEW_LINES:
                    lines.append(
                        f"\n… ({r.file_size} bytes total, showing first {_PREVIEW_LINES} lines)"
                    )
                    break
                lines.append(line.rstrip("\n"))
        return "\n".join(lines)
    except Exception:
        return None


def _array_figure(name: str, arr) -> go.Figure:
    import numpy as np
    arr = np.asarray(arr)
    if arr.ndim == 1:
        fig = go.Figure(go.Scatter(y=arr.tolist(), mode="lines"))
        fig.update_layout(xaxis_title="index", yaxis_title=name,
                          height=280, template="plotly_white",
                          margin=dict(l=40, r=20, t=20, b=40))
    elif arr.ndim == 2:
        fig = go.Figure(go.Heatmap(z=arr.tolist()))
        fig.update_layout(height=360, template="plotly_white",
                          margin=dict(l=40, r=20, t=20, b=40))
    else:
        fig = go.Figure()
        fig.add_annotation(
            text=f"3D array — shape {arr.shape}",
            showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5,
        )
        fig.update_layout(height=160, template="plotly_white")
    return fig


def _run_named_plots_section(run_id: int) -> html.Div:
    if not state.store:
        return html.Div()
    plots = state.store.list_named_plots_for_run(run_id)
    if not plots:
        return html.Div(
            html.Small("No named plots reference this run yet. "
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


def _fmt_duration(secs: float) -> str:
    if secs < 60:
        return f"{secs:.1f}s"
    m, s = divmod(int(secs), 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _resource_color(resource_type: str) -> str:
    _MAP = {
        "stdout": "success", "stderr": "danger", "log": "warning",
        "input": "info",
        "surface_mesh": "primary", "volume_mesh": "primary",
        "solver_output": "secondary", "text": "secondary",
    }
    return _MAP.get(resource_type.lower(), "secondary")
