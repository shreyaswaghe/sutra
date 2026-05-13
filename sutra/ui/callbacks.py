from __future__ import annotations

from datetime import datetime

import dash_bootstrap_components as dbc
from dash import Input, Output, callback, dcc, html

from sutra.ui import state


# ── Copy-button helper ────────────────────────────────────────────────────────

def _copy_btn(content: str, title: str = "Copy") -> dcc.Clipboard:
    """Small inline clipboard button. Use next to any piece of text."""
    return dcc.Clipboard(
        content=content,
        title=title,
        className="ms-1",
        style={
            "fontSize": "0.75rem",
            "color": "var(--bs-secondary)",
            "cursor": "pointer",
            "verticalAlign": "middle",
            "background": "none",
            "border": "none",
            "padding": "0 2px",
        },
    )


def _copyable(text: str, *, code: bool = False, title: str = "Copy") -> html.Span:
    """Inline text + copy button."""
    inner = html.Code(text, className="small user-select-all") if code \
        else html.Span(text, className="small user-select-all font-monospace")
    return html.Span([inner, _copy_btn(text, title)])


# ── Resource info modal ───────────────────────────────────────────────────────

@callback(
    Output("resource-info-modal", "is_open"),
    Output("resource-info-modal-body", "children"),
    Input("resource-info-trigger", "data"),
    prevent_initial_call=True,
)
def show_resource_info(resource_id):
    if resource_id is None:
        return False, []

    if not state.store:
        return True, dbc.Alert("Store not available.", color="warning")

    res = state.store.get_resource(int(resource_id))
    if res is None:
        return True, dbc.Alert("Resource not found.", color="danger")

    # Resolve file path
    store_path = None
    orig_path  = None   # abs_path for reference-only resources
    file_stat  = None

    if not getattr(res, "stored", True) and res.abs_path:
        # Reference-only: point at the original file
        from pathlib import Path
        orig_path = res.abs_path
        p = Path(orig_path)
        if p.exists():
            file_stat = p.stat()
    elif state.resource_store:
        from pathlib import Path
        p = state.resource_store.get_path(res.file_hash)
        if p.exists():
            store_path = str(p.resolve())
            file_stat  = p.stat()

    backlink_ids = state.store.list_run_ids_for_hash(res.file_hash)

    def row(label, content):
        return html.Tr([
            html.Th(label, className="text-muted fw-normal text-nowrap pe-3 align-top",
                    style={"width": "22%"}),
            html.Td(content),
        ])

    rows = [
        row("UUID",    _copyable(res.uuid,  title="Copy UUID")),
        row("Name",    res.name),
        row("Type",    res.resource_type),
        row("Size",    _human_size(res.file_size)),
        row("SHA-256", _copyable(res.file_hash, code=True, title="Copy hash")),
    ]

    if orig_path:
        rows.append(row("Original path",
                        html.Span([
                            html.Code(orig_path, className="small text-break user-select-all"),
                            _copy_btn(orig_path, "Copy path"),
                        ])))
    if store_path:
        rows.append(row("Store path",
                        html.Span([
                            html.Code(store_path, className="small text-break user-select-all"),
                            _copy_btn(store_path, "Copy path"),
                        ])))

    if file_stat:
        rows += [
            row("Modified", datetime.fromtimestamp(file_stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")),
            row("Created",  datetime.fromtimestamp(file_stat.st_ctime).strftime("%Y-%m-%d %H:%M:%S")),
        ]

    if backlink_ids:
        links = [
            html.A(f"Run #{rid}", href=f"/run/{rid}", className="me-2 small")
            for rid in sorted(set(backlink_ids))
        ]
        rows.append(row("Referenced by", html.Div(links)))

    body = dbc.Table(html.Tbody(rows), bordered=False, size="sm")
    return True, body


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
