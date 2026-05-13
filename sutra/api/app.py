from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.wsgi import WSGIMiddleware

from ..core.array_store import ArrayStore
from ..core.events import EventBus
from ..core.resource_store import ResourceStore
from ..core.store import Store
from .routes import init_stores, router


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

    # Mount Dash UI as a WSGI sub-app at root (FastAPI routes take priority)
    from ..ui.app import create_dash_app

    dash_app = create_dash_app(store, array_store, cat.id, resource_store=resource_store)
    app.mount("/", WSGIMiddleware(dash_app.server))

    return app
