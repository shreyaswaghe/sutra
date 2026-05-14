from __future__ import annotations

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, clientside_callback, dcc, html

from ..core.array_store import ArrayStore
from ..core.resource_store import ResourceStore
from ..core.store import Store
from . import state

_CHAT_OFFCANVAS_BODY = [
    # Model badge row + Clear button
    dbc.Row([
        dbc.Col(html.Div(id="chat-model-badge", className="text-muted small"), width=True),
        dbc.Col(
            dbc.Button("Clear", id="chat-clear-btn", color="link",
                       size="sm", className="text-muted p-0", n_clicks=0),
            width="auto",
        ),
    ], className="mb-2 align-items-center"),

    # Live context bar — shows which sweep/run the user is on right now
    html.Div(id="chat-context-bar", className="mb-2"),

    # Message list — flex column, scrollable
    html.Div(
        id="chat-messages",
        style={
            "flex": "1",
            "overflowY": "auto",
            "display": "flex",
            "flexDirection": "column",
            "gap": "10px",
            "paddingRight": "4px",
            "marginBottom": "12px",
            "minHeight": "0",
        },
    ),

    # Input pinned to bottom
    html.Div([
        dbc.Textarea(
            id="chat-input",
            placeholder="Ask about this sweep or run…",
            rows=3,
            style={"resize": "none", "fontSize": "0.85rem"},
            debounce=False,
        ),
        dbc.Row([
            dbc.Col(html.Small(id="chat-status", className="text-muted"), width=True),
            dbc.Col(
                dbc.Button("Send", id="chat-send-btn", color="primary",
                           size="sm", n_clicks=0),
                width="auto",
            ),
        ], className="mt-1 align-items-center"),
    ], style={"flexShrink": "0"}),
]

_CDN = "https://cdn.jsdelivr.net/npm/bootswatch@5.3.6/dist/{}/bootstrap.min.css"

_DEFAULT_THEME = "flatly"

_THEMES = {
    "flatly":    "Flatly",
    "sandstone": "Sandstone",
    "litera":    "Litera",
    "journal":   "Journal",
    "cosmo":     "Cosmo",
    "minty":     "Minty",
    "spacelab":  "Spacelab",
    "darkly":    "Darkly ☾",
}


def create_dash_app(
    store: Store, arr_store: ArrayStore, catalogue_id: int,
    resource_store: ResourceStore | None = None,
    requests_pathname_prefix: str | None = None,
) -> dash.Dash:
    state.store = store
    state.array_store = arr_store
    state.resource_store = resource_store
    state.catalogue_id = catalogue_id

    kwargs: dict = {
        "use_pages": True,
        "external_stylesheets": [],   # Bootstrap injected manually via index_string
        "suppress_callback_exceptions": True,
        "title": "Sutra",
    }
    # Client-side URL prefix when mounted behind a WSGI subpath (e.g. /legacy/
    # under FastAPI). routes_pathname_prefix stays at default "/" because
    # FastAPI strips the mount prefix before delegating to Flask.
    if requests_pathname_prefix:
        kwargs["requests_pathname_prefix"] = requests_pathname_prefix
        kwargs["routes_pathname_prefix"] = "/"

    app = dash.Dash(__name__, **kwargs)

    # Inject Bootstrap link with a known id so JS can swap it
    app.index_string = f"""
<!DOCTYPE html>
<html>
    <head>
        {{%metas%}}
        <title>{{%title%}}</title>
        {{%favicon%}}
        <link id="sutra-theme" rel="stylesheet"
              href="{_CDN.format(_DEFAULT_THEME)}">
        {{%css%}}
    </head>
    <body>
        {{%app_entry%}}
        <footer>
            {{%config%}}
            {{%scripts%}}
            {{%renderer%}}
        </footer>
    </body>
</html>
"""

    app.layout = dbc.Container(
        [
            dbc.Navbar(
                dbc.Container(
                    dbc.Row([
                        dbc.Col(
                            dbc.NavbarBrand(
                                html.Span([
                                    html.Strong("Sutra"),
                                    html.Span(" · research catalogue",
                                              className="text-muted ms-1 fw-light"),
                                ]),
                                href="/",
                            ),
                            width="auto",
                        ),
                        dbc.Col(
                            dbc.Nav([
                                dbc.NavItem(dbc.NavLink("Plots", href="/plots",
                                                        className="text-light px-2 py-1")),
                            ], navbar=True),
                            width="auto",
                        ),
                        dbc.Col(
                            dbc.Select(
                                id="theme-select",
                                options=[
                                    {"label": label, "value": key}
                                    for key, label in _THEMES.items()
                                ],
                                value=_DEFAULT_THEME,
                                size="sm",
                                style={"width": "140px", "opacity": "0.85"},
                            ),
                            width="auto", className="ms-auto d-flex align-items-center",
                        ),
                    ], align="center", className="w-100"),
                    fluid=True,
                ),
                color="dark",
                dark=True,
                className="mb-4",
            ),

            dash.page_container,

            # ── Chat floating button (fixed corner) ──────────────────────
            html.Div(
                dbc.Button(
                    "✦ Ask AI",
                    id="chat-open-btn",
                    color="dark",
                    size="sm",
                    n_clicks=0,
                    style={
                        "borderRadius": "20px",
                        "boxShadow": "0 2px 10px rgba(0,0,0,0.3)",
                        "fontSize": "0.8rem",
                        "padding": "7px 16px",
                        "letterSpacing": "0.02em",
                    },
                ),
                style={
                    "position": "fixed",
                    "bottom": "28px",
                    "right": "28px",
                    "zIndex": "9999",
                },
            ),

            # ── Chat panel ───────────────────────────────────────────────
            dbc.Offcanvas(
                _CHAT_OFFCANVAS_BODY,
                id="chat-offcanvas",
                title="Sutra AI",
                placement="end",
                is_open=False,
                style={"width": "420px", "display": "flex",
                       "flexDirection": "column", "height": "100%"},
            ),

            # ── Global stores & modals ────────────────────────────────────
            dcc.Location(id="chat-url", refresh=False),
            dcc.Store(id="chat-history-store", data=[]),
            dcc.Store(id="chat-stream-store",  data={"streaming": False, "buffer": ""}),
            dcc.Store(id="theme-store", data=_DEFAULT_THEME, storage_type="local"),
            dcc.Store(id="resource-info-trigger", data=None),
            # Presets live globally so they survive page nav & server restarts
            dcc.Store(id="plot-presets-store", data=[], storage_type="local"),
            # Per-sweep plot layouts keyed by sweep_id — survive cross-sweep navigation
            dcc.Store(id="global-sweep-plot-store", data={}, storage_type="local"),
            # Per-sweep run-page plot layouts keyed by sweep_id
            dcc.Store(id="global-run-plot-store", data={}, storage_type="local"),
            # Last-active tab preferences
            dcc.Store(id="sweep-tab-pref", data="tab-runs", storage_type="local"),
            dcc.Store(id="run-tab-pref",   data="tab-details", storage_type="local"),
            dbc.Modal(
                [
                    dbc.ModalHeader(dbc.ModalTitle("Resource info"), close_button=True),
                    dbc.ModalBody(id="resource-info-modal-body"),
                ],
                id="resource-info-modal",
                size="lg",
                is_open=False,
            ),
        ],
        fluid=True,
    )

    # Clientside: swap Bootstrap href + keep select in sync with stored theme
    clientside_callback(
        f"""
        function(theme) {{
            var t = theme || '{_DEFAULT_THEME}';
            var link = document.getElementById('sutra-theme');
            if (link) {{
                link.href = '{_CDN}'.replace('{{}}', t);
            }}
            return t;
        }}
        """,
        Output("theme-select", "value"),
        Input("theme-store", "data"),
    )

    # Server: persist select choice to localStorage store
    @app.callback(
        Output("theme-store", "data"),
        Input("theme-select", "value"),
        State("theme-store", "data"),
        prevent_initial_call=True,
    )
    def _save_theme(theme, current):
        if not theme or theme == current:
            return dash.no_update
        return theme

    # ── Chat callbacks ────────────────────────────────────────────────────

    @app.callback(
        Output("chat-offcanvas", "is_open"),
        Input("chat-open-btn", "n_clicks"),
        State("chat-offcanvas", "is_open"),
        prevent_initial_call=True,
    )
    def _toggle_chat(n, is_open):
        return not is_open

    @app.callback(
        Output("chat-model-badge", "children"),
        Input("chat-offcanvas", "is_open"),
        prevent_initial_call=True,
    )
    def _chat_model_badge(is_open):
        if not is_open:
            return dash.no_update
        from ..llm.config import LLMConfig
        cfg = LLMConfig.load()
        return f"model: {cfg.model}"

    @app.callback(
        Output("chat-context-bar", "children"),
        Input("chat-url", "pathname"),
    )
    def _update_context_bar(pathname):
        import re
        if not pathname or not state.store:
            return None

        # /sweep/<uuid>
        m = re.match(r"^/sweep/(sweep-[^/?]+)", pathname)
        if m:
            sw = state.store.get_sweep_by_uuid(m.group(1))
            if sw:
                runs = state.store.list_runs(sw.id)
                n_done = sum(1 for r in runs if r.status.value in ("completed", "harvested"))
                params = list(sw.parameter_schema.keys()) if sw.parameter_schema else []
                return dbc.Alert(
                    [html.Strong("Sweep: "), f"{sw.name}",
                     html.Span(f" · {n_done}/{len(runs)} done · params: {', '.join(params)}",
                               className="ms-1 text-muted small")],
                    color="info", className="py-1 px-2 mb-0",
                    style={"fontSize": "0.78rem"},
                )

        # /run/<uuid>
        m = re.match(r"^/run/(run-[^/?]+)", pathname)
        if m:
            run = state.store.get_run_by_uuid(m.group(1))
            if run:
                sw = state.store.get_sweep(run.sweep_id)
                sweep_name = sw.name if sw else run.uuid
                params_str = ", ".join(f"{k}={v}" for k, v in run.parameters.items())
                return dbc.Alert(
                    [html.Strong("Run: "), f"{run.uuid} · {run.status.value}",
                     html.Span(f" · {sweep_name} · {params_str}",
                               className="ms-1 text-muted small")],
                    color="info", className="py-1 px-2 mb-0",
                    style={"fontSize": "0.78rem"},
                )

        return None

    @app.callback(
        Output("chat-history-store", "data", allow_duplicate=True),
        Input("chat-clear-btn", "n_clicks"),
        prevent_initial_call=True,
    )
    def _clear_chat(_n):
        return []

    @app.callback(
        Output("chat-messages", "children"),
        Output("chat-status", "children"),
        Input("chat-history-store", "data"),
        Input("chat-stream-store", "data"),
    )
    def _render_chat_messages(history, stream_state):
        import dash_bootstrap_components as _dbc
        from dash import dcc as _dcc, html as _html
        bubbles = []
        for msg in (history or []):
            role = msg.get("role", "user")
            content = msg.get("content", "")
            is_user = role == "user"
            bubbles.append(
                _html.Div(
                    _dcc.Markdown(
                        content,
                        style={"margin": "0", "fontSize": "0.85rem"},
                        dangerously_allow_html=False,
                    ),
                    style={
                        "background":    "#0d6efd" if is_user else "#f1f3f5",
                        "color":         "white"   if is_user else "#212529",
                        "borderRadius":  "12px",
                        "padding":       "8px 12px",
                        "maxWidth":      "90%",
                        "alignSelf":     "flex-end" if is_user else "flex-start",
                        "wordBreak":     "break-word",
                    },
                )
            )

        streaming = stream_state and stream_state.get("streaming")
        buffer    = (stream_state or {}).get("buffer", "")

        if streaming and buffer:
            bubbles.append(
                _html.Div(
                    _dcc.Markdown(
                        buffer + " ▌",
                        style={"margin": "0", "fontSize": "0.85rem"},
                        dangerously_allow_html=False,
                    ),
                    style={
                        "background": "#f1f3f5", "color": "#212529",
                        "borderRadius": "12px", "padding": "8px 12px",
                        "maxWidth": "90%", "alignSelf": "flex-start",
                        "wordBreak": "break-word",
                    },
                )
            )
        status = "Thinking…" if streaming else ""
        return bubbles, status

    # Async clientside callback — sends message and streams SSE response
    app.clientside_callback(
        """
async function sendChatMessage(nClicks, inputVal, history, streamState, pathname) {
    if (!nClicks || !inputVal || !inputVal.trim()) {
        return window.dash_clientside.no_update;
    }

    // Extract sweep_uuid / run_uuid from URL path
    let sweepUuid = null, runUuid = null;
    const sweepMatch = pathname.match(/\\/sweep\\/(sweep-[^/?]+)/);
    const runMatch   = pathname.match(/\\/run\\/(run-[^/?]+)/);
    if (sweepMatch) sweepUuid = sweepMatch[1];
    if (runMatch)   runUuid   = runMatch[1];

    const userMsg    = {role: "user", content: inputVal.trim()};
    const newHistory = [...(history || []), userMsg];

    return (async () => {
        let buffer = "";
        try {
            const resp = await fetch("/api/chat", {
                method:  "POST",
                headers: {"Content-Type": "application/json"},
                body:    JSON.stringify({
                    messages:   newHistory,
                    sweep_uuid: sweepUuid,
                    run_uuid:   runUuid,
                }),
            });

            if (!resp.ok) {
                const txt = await resp.text();
                return [
                    [...newHistory, {role: "assistant", content: "⚠️ Error " + resp.status + ": " + txt}],
                    {streaming: false, buffer: ""},
                    "",
                ];
            }

            const reader  = resp.body.getReader();
            const decoder = new TextDecoder();
            let partial   = "";

            while (true) {
                const {done, value} = await reader.read();
                if (done) break;
                partial += decoder.decode(value, {stream: true});
                const lines = partial.split("\\n");
                partial = lines.pop();
                for (const line of lines) {
                    if (!line.startsWith("data: ")) continue;
                    let evt;
                    try { evt = JSON.parse(line.slice(6)); } catch { continue; }
                    if (evt.type === "token") {
                        buffer += evt.content;
                    } else if (evt.type === "error") {
                        buffer += "\\n\\n⚠️ " + evt.content;
                        break;
                    } else if (evt.type === "done") {
                        break;
                    }
                }
            }
        } catch(e) {
            buffer = "⚠️ Network error: " + e.message;
        }

        const finalHistory = [
            ...newHistory,
            {role: "assistant", content: buffer || "(no response)"},
        ];
        return [finalHistory, {streaming: false, buffer: ""}, ""];
    })();
}
""",
        Output("chat-history-store", "data"),
        Output("chat-stream-store",  "data"),
        Output("chat-input",         "value"),
        Input("chat-send-btn",   "n_clicks"),
        State("chat-input",      "value"),
        State("chat-history-store", "data"),
        State("chat-stream-store",  "data"),
        State("chat-url",        "pathname"),
        prevent_initial_call=True,
    )

    # Attach Enter-to-send keydown listener when the panel opens
    app.clientside_callback(
        """
        function(isOpen) {
            if (!isOpen) return window.dash_clientside.no_update;
            setTimeout(function() {
                var ta = document.getElementById('chat-input');
                if (ta && !ta._sutraKbd) {
                    ta._sutraKbd = true;
                    ta.addEventListener('keydown', function(e) {
                        if (e.key === 'Enter' && !e.shiftKey) {
                            e.preventDefault();
                            var btn = document.getElementById('chat-send-btn');
                            if (btn) btn.click();
                        }
                    });
                }
            }, 250);
            return window.dash_clientside.no_update;
        }
        """,
        Output("chat-status", "children", allow_duplicate=True),
        Input("chat-offcanvas", "is_open"),
        prevent_initial_call=True,
    )

    # Register global callbacks (must come after app is created)
    from . import callbacks  # noqa: F401

    # Eagerly merge global callbacks into app.callback_map so concurrent
    # requests through WSGIMiddleware don't race on _setup_server.
    with app.server.app_context():
        app._setup_server()

    return app
