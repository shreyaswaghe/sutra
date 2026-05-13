from __future__ import annotations

import json

import dash
import dash_bootstrap_components as dbc
from dash import html

from sutra.ui import state
from sutra.ui.plot_utils import _auto_name

dash.register_page(__name__, path="/", title="Sutra · Home")

_STATUS_COLOR = {
    "completed": "success",
    "harvested": "success",
    "running": "primary",
    "submitted": "info",
    "failed": "danger",
    "pending": "secondary",
}


def _axes_summary(cfg: dict) -> str:
    pt = cfg.get("plot_type", "scatter")
    x = cfg.get("x", "")
    y = cfg.get("y", "")
    if pt == "subplots":
        ys = ", ".join((cfg.get("y_multi") or [])[:3])
        return f"{x} × [{ys}]" if x else ys
    if pt == "histogram":
        return f"hist  {x}"
    if pt == "dual_y":
        return f"{x}: {y} / {cfg.get('y2', '')}"
    if pt == "heatmap":
        return f"{x} vs {y}  (color={cfg.get('color', '')})"
    return f"{y}  vs  {x}" if (x and y) else (x or y or "")


def _pinned_section(pinned: list) -> html.Div:
    """Render bookmarked named plots with their data source refs."""
    cards = []
    for p in pinned:
        cfg  = json.loads(p.config_json)
        pt   = cfg.get("plot_type", "scatter")
        note = cfg.get("note", "")
        axes = _axes_summary(cfg)

        refs = state.store.list_plot_refs(p.id)
        ref_badges = []
        for ref in refs:
            if ref.sweep_id:
                sw = state.store.get_sweep(ref.sweep_id)
                label = sw.name if sw else f"sweep {ref.sweep_id}"
                href  = f"/sweep/{sw.uuid}" if sw else "#"
                ref_badges.append(html.A(
                    label, href=href,
                    className="badge bg-secondary me-1 text-decoration-none font-monospace small",
                ))
            elif ref.run_ids_json:
                run_ids = json.loads(ref.run_ids_json)
                label = ref.label or f"runs {', '.join(str(r) for r in run_ids[:3])}{'…' if len(run_ids) > 3 else ''}"
                ref_badges.append(html.Span(label, className="badge bg-info text-dark me-1 font-monospace small"))

        cards.append(dbc.Col(
            dbc.Card([
                dbc.CardBody([
                    html.Div([
                        html.Span("📌 ", className="text-warning"),
                        html.A(
                            p.name,
                            href=f"/plots/{p.uuid}",
                            className="fw-bold text-decoration-none",
                            style={"fontFamily": "var(--bs-font-monospace)"},
                        ),
                    ], className="mb-1"),
                    html.Div(ref_badges or [html.Small("no data sources", className="text-muted")],
                             className="mb-1"),
                    html.Div([
                        dbc.Badge(pt.replace("_", " "), color="secondary",
                                  pill=True, className="me-1 small"),
                        html.Span(axes, className="text-muted small font-monospace"),
                    ], className="mb-1"),
                    *(
                        [html.P(
                            note[:140] + ("…" if len(note) > 140 else ""),
                            className="text-muted small fst-italic mb-0 mt-1",
                        )]
                        if note else []
                    ),
                ], className="p-3"),
            ], className="h-100 shadow-sm border-warning border-start border-3"),
            md=4, sm=6, className="mb-3",
        ))

    return html.Div([
        html.H5([html.Span("📌", className="me-2"), "Pinned Plots"],
                className="mb-3 mt-1"),
        dbc.Row(cards),
        html.Hr(),
    ])


def layout(**_kwargs):
    if state.store is None or state.catalogue_id is None:
        return html.Div("Initialising…")

    sweeps = state.store.list_sweeps(state.catalogue_id)

    if not sweeps:
        return dbc.Alert(
            [
                html.Strong("No sweeps yet. "),
                "Create one with ",
                html.Code("cat.create_sweep(…)"),
                " from Python.",
            ],
            color="info",
        )

    # Pinned plots section
    pinned = state.store.list_bookmarked_named_plots()
    pinned_section = _pinned_section(pinned) if pinned else html.Div()

    rows = []
    for s in sweeps:
        runs = state.store.list_runs(s.id)
        counts: dict[str, int] = {}
        for r in runs:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1

        n_running = counts.get("running", 0) + counts.get("submitted", 0)
        pulse = dbc.Badge(n_running, color="primary", pill=True) if n_running else ""

        status_cells = html.Td(html.Span([
            dbc.Badge(
                f"{v} {k}", color=_STATUS_COLOR.get(k, "secondary"),
                pill=True, className="me-1 small",
            )
            for k, v in sorted(counts.items()) if v > 0
        ]))

        rows.append(html.Tr([
            html.Td(pulse),
            html.Td(dbc.NavLink(s.name, href=f"/sweep/{s.uuid}", className="p-0 fw-semibold")),
            html.Td(len(runs), className="text-center"),
            status_cells,
            html.Td(s.created_at.strftime("%Y-%m-%d %H:%M"), className="text-muted small"),
            html.Td(s.description or "", className="text-muted small"),
        ]))

    return html.Div([
        pinned_section,
        html.H4("Sweeps", className="mb-3"),
        dbc.Table(
            [
                html.Thead(html.Tr([
                    html.Th(""),
                    html.Th("Name"),
                    html.Th("Runs", className="text-center"),
                    html.Th("Status"),
                    html.Th("Created"),
                    html.Th("Description"),
                ])),
                html.Tbody(rows),
            ],
            bordered=False, hover=True, responsive=True, striped=True,
        ),
    ])
