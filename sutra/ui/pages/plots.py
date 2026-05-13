from __future__ import annotations

import json

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, dcc, html

from sutra.ui import state

dash.register_page(__name__, path="/plots", title="Sutra · Plots")


def layout(**_kwargs):
    if state.store is None or state.catalogue_id is None:
        return html.Div("Initialising…")

    sweeps = state.store.list_sweeps(state.catalogue_id)
    sweep_opts = [{"label": sw.name, "value": sw.id} for sw in sweeps]

    return html.Div([
        dcc.Store(id="plots-page-reload", data=0),
        # ── Create new plot ──────────────────────────────────────────────
        dbc.Card(dbc.CardBody([
            html.H6("New named plot", className="fw-bold mb-2"),
            dbc.Row([
                dbc.Col(dbc.Input(id="new-plot-name", placeholder="Plot name…",
                                  size="sm"), width=4),
                dbc.Col(dbc.Button("Create", id="create-plot-btn",
                                   size="sm", color="primary", n_clicks=0), width="auto"),
            ], className="g-2"),
        ]), className="mb-3 shadow-sm"),

        # ── Plots list ───────────────────────────────────────────────────
        html.Div(id="plots-list", children=_render_plots_list()),
    ], className="p-3")


def _render_plots_list():
    if state.store is None or state.catalogue_id is None:
        return []
    plots = state.store.list_named_plots(state.catalogue_id)
    if not plots:
        return dbc.Alert(
            "No named plots yet. Create one above.",
            color="secondary", className="py-2",
        )

    sweeps = {sw.id: sw for sw in state.store.list_sweeps(state.catalogue_id)}

    cards = []
    for p in plots:
        refs = state.store.list_plot_refs(p.id)
        cfg = json.loads(p.config_json) if p.config_json else {}
        pt = cfg.get("plot_type", "scatter")

        source_badges = []
        for ref in refs:
            if ref.sweep_id and ref.sweep_id in sweeps:
                sw = sweeps[ref.sweep_id]
                label = ref.label or sw.name
                source_badges.append(
                    html.Span([
                        dbc.Badge(
                            label,
                            color="secondary", pill=True,
                            className="me-1 font-monospace small",
                            href=f"/sweep/{sw.uuid}",
                        ),
                        dbc.Button(
                            "×",
                            id={"type": "remove-ref-btn", "index": ref.id},
                            size="sm", color="danger", outline=True,
                            className="py-0 px-1 me-2 border-0",
                            n_clicks=0,
                            style={"fontSize": "0.7rem", "lineHeight": "1"},
                        ),
                    ], className="d-inline-flex align-items-center")
                )
            elif ref.run_ids_json:
                run_ids = json.loads(ref.run_ids_json)
                label = ref.label or f"{len(run_ids)} runs"
                source_badges.append(
                    html.Span([
                        dbc.Badge(
                            label,
                            color="info", pill=True,
                            className="me-1 font-monospace small",
                        ),
                        dbc.Button(
                            "×",
                            id={"type": "remove-ref-btn", "index": ref.id},
                            size="sm", color="danger", outline=True,
                            className="py-0 px-1 me-2 border-0",
                            n_clicks=0,
                            style={"fontSize": "0.7rem", "lineHeight": "1"},
                        ),
                    ], className="d-inline-flex align-items-center")
                )

        sw_opts = [{"label": sw.name, "value": sw.id} for sw in sweeps.values()]

        cards.append(dbc.Card([
            dbc.CardHeader(dbc.Row([
                dbc.Col(html.Strong(p.name), width="auto",
                        className="d-flex align-items-center"),
                dbc.Col(
                    dbc.Badge(pt.replace("_", " "), color="secondary", pill=True,
                              className="align-middle"),
                    width="auto", className="d-flex align-items-center",
                ),
                dbc.Col(
                    dbc.Button("Open →", href=f"/plots/{p.uuid}",
                               size="sm", color="primary", outline=True,
                               external_link=False, className="py-0"),
                    width="auto",
                ),
                dbc.Col(
                    dbc.Button("Delete", id={"type": "delete-plot-btn", "index": p.id},
                               size="sm", color="danger", outline=True,
                               className="py-0", n_clicks=0),
                    width="auto", className="ms-auto",
                ),
            ], align="center", className="g-2")),
            dbc.CardBody([
                html.Div(
                    source_badges or [html.Small("No data sources yet.", className="text-muted")],
                    className="mb-2",
                ),
                # Add source row
                dbc.Row([
                    dbc.Col(
                        dcc.Dropdown(
                            id={"type": "add-ref-sweep", "index": p.id},
                            options=sw_opts, placeholder="Add sweep as source…",
                            clearable=True, style={"fontSize": "0.82rem"},
                        ),
                        width=4,
                    ),
                    dbc.Col(
                        dbc.Input(
                            id={"type": "add-ref-label", "index": p.id},
                            placeholder="Label (optional)", size="sm",
                        ),
                        width=3,
                    ),
                    dbc.Col(
                        dbc.Button("+ Add source", id={"type": "add-ref-btn", "index": p.id},
                                   size="sm", color="secondary", outline=True,
                                   n_clicks=0, className="py-0"),
                        width="auto",
                    ),
                ], className="g-2"),
            ]),
        ], className="mb-3 shadow-sm"))

    return cards


# ── Callbacks ─────────────────────────────────────────────────────────────────

@callback(
    Output("plots-list", "children"),
    Output("new-plot-name", "value"),
    Input("create-plot-btn", "n_clicks"),
    Input({"type": "delete-plot-btn", "index": dash.ALL}, "n_clicks"),
    Input({"type": "add-ref-btn",     "index": dash.ALL}, "n_clicks"),
    Input({"type": "remove-ref-btn",  "index": dash.ALL}, "n_clicks"),
    State("new-plot-name", "value"),
    State({"type": "add-ref-sweep", "index": dash.ALL}, "value"),
    State({"type": "add-ref-label", "index": dash.ALL}, "value"),
    prevent_initial_call=True,
)
def manage_plots(create_n, delete_ns, add_ns, remove_ns,
                 new_name, sweep_vals, label_vals):
    ctx = dash.callback_context
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return dash.no_update, dash.no_update
    tid = ctx.triggered_id

    # ── Create ────────────────────────────────────────────────────────────
    if tid == "create-plot-btn":
        name = (new_name or "").strip()
        if name and state.store and state.catalogue_id:
            state.store.create_named_plot(
                state.catalogue_id, name, {"plot_type": "scatter"}
            )
        return _render_plots_list(), ""

    # ── Delete plot ───────────────────────────────────────────────────────
    if isinstance(tid, dict) and tid.get("type") == "delete-plot-btn":
        plot_id = tid["index"]
        if state.store:
            state.store.delete_named_plot_by_id(plot_id)
        return _render_plots_list(), dash.no_update

    # ── Remove ref ────────────────────────────────────────────────────────
    if isinstance(tid, dict) and tid.get("type") == "remove-ref-btn":
        ref_id = tid["index"]
        if state.store:
            state.store.remove_plot_ref(ref_id)
        return _render_plots_list(), dash.no_update

    # ── Add source ────────────────────────────────────────────────────────
    if isinstance(tid, dict) and tid.get("type") == "add-ref-btn":
        plot_id = tid["index"]
        sweep_id = None
        label = None
        for item in ctx.inputs_list:
            if isinstance(item, list):
                for entry in item:
                    if (
                        isinstance(entry.get("id"), dict)
                        and entry["id"].get("index") == plot_id
                    ):
                        if entry["id"].get("type") == "add-ref-sweep":
                            sweep_id = entry.get("value")
                        elif entry["id"].get("type") == "add-ref-label":
                            label = entry.get("value") or None
        if sweep_id and state.store:
            state.store.add_plot_ref(plot_id, sweep_id=int(sweep_id), label=label)
        return _render_plots_list(), dash.no_update

    return dash.no_update, dash.no_update
