from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from ..core.array_store import ArrayStore
from ..core.events import EventBus
from ..core.resource_store import ResourceStore
from ..core.store import Store
from .routes import init_stores, router

# Built React bundle (produced by `bun run build` in sutra/web/)
_WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"

# pdoc-generated API reference. Regenerate with `uv run sutra docs` (or
# pdoc directly). Served at /docs/api when the directory exists.
_DOCS_API = Path(__file__).resolve().parents[2] / "docs" / "api"


def create_app(catalogue_path: str | Path) -> FastAPI:
    root = Path(catalogue_path).resolve()
    sutra_dir = root / ".sutra"
    sutra_dir.mkdir(parents=True, exist_ok=True)

    store = Store(sutra_dir / "catalogue.db")
    array_store = ArrayStore(sutra_dir / "arrays.h5")
    resource_store = ResourceStore(sutra_dir / "resources")
    event_bus = EventBus()

    # Ensure the catalogue row exists; init_stores reads it back internally.
    if store.get_catalogue_by_path(str(root)) is None:
        store.create_catalogue(name=root.name, description=None, root_path=str(root))

    init_stores(store, array_store, resource_store, root, event_bus)

    app = FastAPI(title="Sutra", description="Research catalogue API")
    # GZip JSON responses + the JS bundle. min_size=500 skips tiny payloads
    # where compression overhead beats the bytes saved. PNG/HDF5 binaries
    # are already compressed and GZipMiddleware honors Content-Encoding so
    # it doesn't double-compress them.
    app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=5)
    app.include_router(router, prefix="/api")
    _mount_api_docs(app)
    _mount_react_bundle(app)
    return app


def _mount_api_docs(app: FastAPI) -> None:
    """Serve the pdoc-generated API reference under /docs/api when present.
    Missing dir just means the docs haven't been built yet — no error.

    Also redirects the no-trailing-slash form to the canonical /docs/api/ —
    otherwise that path falls through to the SPA catch-all and the React
    router 404s on it."""
    from fastapi.responses import RedirectResponse

    @app.get("/docs/api", include_in_schema=False)
    def _docs_api_redirect():
        return RedirectResponse("/docs/api/", status_code=308)

    if not _DOCS_API.is_dir():
        return
    app.mount("/docs/api", StaticFiles(directory=_DOCS_API, html=True), name="api-docs")


def _mount_react_bundle(app: FastAPI) -> None:
    index_html = _WEB_DIST / "index.html"
    assets_dir = _WEB_DIST / "assets"

    if not index_html.exists():
        @app.get("/{full_path:path}", include_in_schema=False)
        async def _missing_bundle(full_path: str) -> PlainTextResponse:
            return PlainTextResponse(
                "Web bundle not built.\n\n"
                "Run:\n"
                "    cd sutra/web && bun install && bun run build\n\n"
                "Or run the dev server in a separate terminal:\n"
                "    cd sutra/web && bun dev\n"
                "and visit http://127.0.0.1:5173",
                status_code=503,
            )
        return

    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="web-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def _spa_fallback(request: Request, full_path: str) -> FileResponse:
        # Try to serve a real file in dist/ (favicon, manifest, etc.); otherwise
        # return index.html so the React router can handle the path client-side.
        candidate = _WEB_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index_html)
