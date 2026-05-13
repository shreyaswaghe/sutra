from __future__ import annotations

from ..core.array_store import ArrayStore
from ..core.resource_store import ResourceStore
from ..core.store import Store

store: Store | None = None
array_store: ArrayStore | None = None
resource_store: ResourceStore | None = None
catalogue_id: int | None = None
