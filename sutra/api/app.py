from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.wsgi import WSGIMiddleware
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


def create_app(catalogue_path: str | Path) -> FastAPI:
    root = Path(catalogue_path).resolve()
    sutra_dir = root / ".sutra"
    sutra_dir.mkdir(parents=True, exist_ok=True)

    store = Store(sutra_dir / "catalogue.db")
    array_store = ArrayStore(sutra_dir / "arrays.h5")
    resource_store = ResourceStore(sutra_dir / "resources")
    event_bus = EventBus()

    # Ensure catalogue record exists
    cat = store.get_catalogue_by_path(str(root))
    if cat is None:
        cat = store.create_catalogue(name=root.name, description=None, root_path=str(root))

    init_stores(store, array_store, resource_store, root, event_bus)

    app = FastAPI(title="Sutra", description="Research catalogue API")
    app.include_router(router, prefix="/api")

    # Legacy Dash UI mounted at /legacy/ during the React port. Will be removed
    # at the end of Phase 3 (see plans/master_roadmap.md).
    from ..ui.app import create_dash_app

    dash_app = create_dash_app(
        store, array_store, cat.id,
        resource_store=resource_store,
        requests_pathname_prefix="/legacy/",
    )
    app.mount("/legacy", WSGIMiddleware(dash_app.server))

    _mount_react_bundle(app)

    return app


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
