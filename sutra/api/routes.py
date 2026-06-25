from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from ..core.array_store import ArrayStore
from ..core.events import EventBus, RunEvent
from ..core.models import RunStatus
from ..core.resource_store import ResourceStore
from ..core.store import Store
from . import plot_exec

router = APIRouter()

_store: Store | None = None
_array_store: ArrayStore | None = None
_resource_store: ResourceStore | None = None
_root_path: Path | None = None
_event_bus: EventBus | None = None
_catalogue_id: int | None = None


def init_stores(
    store: Store,
    array_store: ArrayStore,
    resource_store: ResourceStore,
    root: Path,
    event_bus: EventBus,
) -> None:
    global _store, _array_store, _resource_store, _root_path, _event_bus, _catalogue_id
    _store = store
    _array_store = array_store
    _resource_store = resource_store
    _root_path = root
    _event_bus = event_bus
    cat = store.get_catalogue_by_path(str(root))
    _catalogue_id = cat.id if cat else None


# ── Request/response models ────────────────────────────────────────────────

class CreateCatalogueRequest(BaseModel):
    name: str
    description: str | None = None
    root_path: str


class ObservableDecl(BaseModel):
    name: str
    stage: str = "result"
    dtype: str = "scalar"
    unit: str | None = None
    description: str | None = None


class CreateSweepRequest(BaseModel):
    catalogue_id: int
    name: str
    description: str | None = None
    parameter_schema: dict
    tags: dict = {}
    observables: list[ObservableDecl] = []


class CreateRunRequest(BaseModel):
    sweep_id: int
    parameters: dict
    tags: dict = {}


class UpdateRunStatusRequest(BaseModel):
    status: RunStatus


class RecordScalarRequest(BaseModel):
    observable_name: str
    value: float


# ── Catalogues ────────────────────────────────────────────────────────────

@router.post("/catalogues")
def create_catalogue(req: CreateCatalogueRequest):
    return _store.create_catalogue(req.name, req.description, req.root_path)


@router.get("/catalogues")
def list_catalogues():
    return _store.list_catalogues()


@router.get("/catalogues/{catalogue_id}/sweeps")
def list_sweeps(catalogue_id: int):
    return _store.list_sweeps(catalogue_id)


@router.get("/catalogues/{catalogue_id}/observable-coverage")
def observable_coverage(catalogue_id: int):
    """Rank scalar observables by how many sweeps in the catalogue record them.

    Powers the "+ new plot" smart-default flow — the topmost scalar (and a
    parameter shared by the sweeps recording it) seeds a plot whose
    auto-derived source set spans the most sweeps possible, instead of the
    one-sweep grid the naive first-observable default tends to produce.
    """
    sweeps = _store.list_sweeps(catalogue_id)
    by_name: dict[str, dict] = {}
    for sw in sweeps:
        sw_params = set((sw.parameter_schema or {}).keys())
        for obs in _store.list_observables(sw.id):
            if _dtype_str(obs.dtype) != "scalar":
                continue
            entry = by_name.setdefault(obs.name, {
                "name": obs.name,
                "unit": obs.unit,
                "n_sweeps": 0,
                "sweep_ids": [],
                # Per-param count: how many of this obs's recording sweeps
                # also have each parameter. `top_param` will be argmax.
                "_param_counts": {},
            })
            entry["n_sweeps"] += 1
            entry["sweep_ids"].append(sw.id)
            for p in sw_params:
                entry["_param_counts"][p] = entry["_param_counts"].get(p, 0) + 1
    out = []
    for entry in by_name.values():
        counts = entry.pop("_param_counts")
        # Pair x = the parameter shared by the most of this obs's recording
        # sweeps; alphabetical tie-break. None if no sweep recording this obs
        # has any parameter at all.
        top = max(counts.items(), key=lambda kv: (kv[1], -ord(kv[0][0])), default=None)
        entry["top_param"] = (
            {"name": top[0], "n_sweeps": top[1]} if top else None
        )
        out.append(entry)
    out.sort(key=lambda e: (-e["n_sweeps"], e["name"]))
    return out


# ── Sweeps ────────────────────────────────────────────────────────────────

@router.post("/sweeps")
def create_sweep(req: CreateSweepRequest):
    sweep = _store.create_sweep(
        req.catalogue_id, req.name, req.description, req.parameter_schema, req.tags
    )
    for obs in req.observables:
        _store.create_observable(
            catalogue_id=req.catalogue_id,
            sweep_id=sweep.id,
            name=obs.name,
            stage=obs.stage,
            dtype=obs.dtype,
            unit=obs.unit,
            description=obs.description,
        )
    return sweep


def _resolve_sweep(sweep_uuid: str):
    """Look up a sweep by uuid; 404 if missing. Use this everywhere a sweep
    is named in the URL — UUIDs are the public identifier and integer ids
    stay behind the SDK / store layer."""
    sweep = _store.get_sweep_by_uuid(sweep_uuid)
    if sweep is None:
        raise HTTPException(404, "Sweep not found")
    return sweep


def _resolve_run(run_uuid: str):
    run = _store.get_run_by_uuid(run_uuid)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


def _dtype_str(dtype) -> str:
    """Observable dtype is sometimes an Enum, sometimes already a string
    (sqlmodel quirks across paths). Normalize once."""
    return dtype.value if hasattr(dtype, "value") else dtype


def _resource_uuid(resource_id):
    """Best-effort id→uuid lookup; returns None for missing rows so the
    frontend can still render a placeholder cell."""
    if resource_id is None:
        return None
    r = _store.get_resource(resource_id)
    return r.uuid if r else None


def _lookup_artifact(kind: str, artifact_id: int):
    """Resolve any lineage endpoint to (uuid, display_name). Returns None,None
    for kinds without a dedicated id-based getter so the UI can still render
    a stub row."""
    from sqlmodel import select
    from ..core.models import ObservableValue, NamedPlot, Observable

    if kind == "run":
        row = _store.get_run(artifact_id)
        if row is None:
            return None, None
        # Compose a stable label from the parameters dict — keeps the lineage
        # row readable when the user lands here from elsewhere in the catalogue.
        label = ", ".join(f"{k}={v}" for k, v in (row.parameters or {}).items()) or row.uuid[:16]
        return row.uuid, label
    if kind == "resource":
        row = _store.get_resource(artifact_id)
        if row is None:
            return None, None
        return row.uuid, row.name
    if kind == "observable_value":
        with _store.session() as s:
            v = s.get(ObservableValue, artifact_id)
            if v is None:
                return None, None
            obs = s.get(Observable, v.observable_id)
        return v.uuid, obs.name if obs else f"obs#{v.observable_id}"
    if kind == "named_plot":
        with _store.session() as s:
            p = s.get(NamedPlot, artifact_id)
        if p is None:
            return None, None
        return p.uuid, p.name
    return None, None


def _enrich_lineage_edge(edge, *, direction: str):
    """Augment a raw ArtifactEdge with the "other side"'s uuid + display name.

    `direction="up"` means the edge is incoming to the focal artifact, so the
    parent is the other side; `direction="down"` is the reverse. The original
    fields stay so existing callers keep working; new fields are
    `other_kind`, `other_uuid`, `other_name`.
    """
    if direction == "up":
        other_kind = edge.parent_kind.value if hasattr(edge.parent_kind, "value") else edge.parent_kind
        other_id = edge.parent_id
    else:
        other_kind = edge.child_kind.value if hasattr(edge.child_kind, "value") else edge.child_kind
        other_id = edge.child_id
    uuid, name = _lookup_artifact(other_kind, other_id)
    other_path = None
    if other_kind == "resource":
        res = _store.get_resource(other_id)
        other_path = _resource_path(res) if res else None
    return {
        # Raw edge fields kept verbatim so the existing TS interface still
        # validates; the UI can pivot to the enriched fields gradually.
        "id": edge.id,
        "uuid": edge.uuid,
        "parent_kind": edge.parent_kind.value if hasattr(edge.parent_kind, "value") else edge.parent_kind,
        "parent_id": edge.parent_id,
        "child_kind": edge.child_kind.value if hasattr(edge.child_kind, "value") else edge.child_kind,
        "child_id": edge.child_id,
        "relation": edge.relation,
        "role": edge.role,
        "name": edge.name,
        "created_at": edge.created_at,
        # Enrichment for rendering — these are what the UI actually shows.
        "other_kind": other_kind,
        "other_uuid": uuid,
        "other_name": name,
        # Resource-only — lets the ResourceLink context menu offer
        # 'Copy filesystem path' when the lineage edge points at a resource.
        "other_path": other_path,
    }


@router.get("/sweeps/{sweep_uuid}")
def get_sweep(sweep_uuid: str):
    return _resolve_sweep(sweep_uuid)


@router.get("/sweeps/{sweep_uuid}/runs")
def list_runs(sweep_uuid: str):
    return _store.list_runs(_resolve_sweep(sweep_uuid).id)


@router.get("/sweeps/{sweep_uuid}/observables")
def list_observables(sweep_uuid: str):
    return _store.list_observables(_resolve_sweep(sweep_uuid).id)


@router.get("/sweeps/{sweep_uuid}/summary")
def sweep_summary(sweep_uuid: str):
    """Aggregate table: one row per run with parameters + scalar observable values."""
    return _store.list_scalar_values_for_sweep(_resolve_sweep(sweep_uuid).id)


@router.get("/sweeps/{sweep_uuid}/named-plots")
def list_named_plots_for_sweep_route(sweep_uuid: str):
    """Named plots whose auto-derived sources include this sweep. Used by
    the sweep page to render backlinks ("plots that use this sweep")."""
    sweep = _resolve_sweep(sweep_uuid)
    out: list[dict] = []
    for plot in _store.list_named_plots(sweep.catalogue_id):
        if sweep.id in _auto_sources_for_plot(plot.catalogue_id,
                                              json.loads(plot.config_json) if plot.config_json else {}):
            out.append(_serialize_named_plot(plot))
    return out


@router.get("/sweeps/{sweep_uuid}/detail")
def sweep_detail(sweep_uuid: str):
    """One-shot payload for the Sweep Detail page.

    Includes sweep metadata, the visible observable list, all runs with
    parameters + scalar values separated, and the studies this sweep belongs to.
    """
    sweep = _resolve_sweep(sweep_uuid)
    observables = _store.list_observables(sweep.id)
    obs_by_id = {o.id: o for o in observables}
    runs = _store.list_runs(sweep.id)

    values_by_run: dict[int, dict[str, float]] = {r.id: {} for r in runs}
    for r in runs:
        for v in _store.list_values_for_run(r.id):
            if v.scalar_value is None:
                continue
            obs = obs_by_id.get(v.observable_id)
            if obs is None:
                continue
            values_by_run[r.id][obs.name] = v.scalar_value

    run_payload = [
        {
            "id": r.id,
            "uuid": r.uuid,
            "status": r.status.value,
            "parameters": r.parameters,
            "scalars": values_by_run.get(r.id, {}),
            "tags": r.tags,
            "notes": r.notes,
            "bookmarked": r.bookmarked,
            "is_stale": r.is_stale,
            "started_at": r.started_at,
            "completed_at": r.completed_at,
        }
        for r in runs
    ]

    studies_for_sweep = _store.list_studies_for_sweep(sweep.id)

    return {
        "sweep": sweep,
        "observables": observables,
        "runs": run_payload,
        "studies": studies_for_sweep,
    }


# ── Runs ──────────────────────────────────────────────────────────────────

@router.post("/runs")
def create_run(req: CreateRunRequest):
    return _store.create_run(req.sweep_id, req.parameters, req.tags)


@router.get("/runs/{run_uuid}")
def get_run(run_uuid: str):
    return _resolve_run(run_uuid)


def _run_nav(
    run, *, sort_by: str | None, sort_desc: bool, q: str | None
) -> dict:
    """Compute prev/next within this run's sweep, honouring the same sort +
    filter the sweep table is using. Falls back to creation order when no
    sort_by is supplied."""
    rows = _store.list_scalar_values_for_sweep(run.sweep_id)
    # rows have uuid, _run_id, status, **params, **scalars. Index by run id.
    runs_by_id = {r.id: r for r in _store.list_runs(run.sweep_id)}

    def col(row: dict, key: str):
        if key == "id":         return row["_run_id"]
        if key == "uuid":       return row["run_uuid"]
        if key == "status":     return row.get("status")
        if key == "bookmarked": return 1 if runs_by_id.get(row["_run_id"]) and runs_by_id[row["_run_id"]].bookmarked else 0
        if key.startswith("p:"): return row.get(key[2:])
        if key.startswith("o:"): return row.get(key[2:])
        return None

    qq = (q or "").strip().lower()
    if qq:
        def keep(row: dict) -> bool:
            run_obj = runs_by_id.get(row["_run_id"])
            notes = (run_obj.notes or "") if run_obj else ""
            hay = " ".join([
                row["run_uuid"], row.get("status") or "",
                " ".join(f"{k}={v}" for k, v in row.items()
                         if k not in ("_run_id", "run_uuid", "status")),
                notes,
            ]).lower()
            return qq in hay
        rows = [r for r in rows if keep(r)]

    if sort_by:
        def sort_key(row: dict):
            v = col(row, sort_by)
            # Nulls sort to the end (matching the sweep table behaviour).
            null = v is None
            return (1 if null else 0, v if not null else 0)
        rows = sorted(rows, key=sort_key, reverse=sort_desc)
    else:
        rows = sorted(rows, key=lambda r: r["_run_id"])

    idx = next((i for i, r in enumerate(rows) if r["_run_id"] == run.id), -1)
    prev_row = rows[idx - 1] if idx > 0 else None
    next_row = rows[idx + 1] if 0 <= idx < len(rows) - 1 else None
    prev_run = runs_by_id.get(prev_row["_run_id"]) if prev_row else None
    next_run = runs_by_id.get(next_row["_run_id"]) if next_row else None
    return {
        "prev_id":   prev_run.id if prev_run else None,
        "prev_uuid": prev_run.uuid if prev_run else None,
        "next_id":   next_run.id if next_run else None,
        "next_uuid": next_run.uuid if next_run else None,
        "index":     idx,
        "total":     len(rows),
    }


@router.get("/runs/{run_uuid}/detail")
def run_detail(
    run_uuid: str,
    sort_by: str | None = Query(default=None),
    sort_desc: int = Query(default=0),
    filter: str | None = Query(default=None),
):
    """One-shot payload for the Run Detail page.

    sort_by / sort_desc / filter control the prev/next sequence so left/right
    nav honours whatever order + filter the user picked on the sweep page.
    `sort_by` values mirror the sweep table columns: "id" (default), "status",
    "bookmarked", "p:<param>", "o:<scalar_observable>". `filter` is a
    case-insensitive substring matched against uuid + status + params +
    scalars + notes."""
    from ..core.models import ArtifactKind

    run = _resolve_run(run_uuid)
    sweep = _store.get_sweep(run.sweep_id)
    observables = _store.list_observables(run.sweep_id)
    obs_by_id = {o.id: o for o in observables}
    studies = _store.list_studies_for_sweep(run.sweep_id) if sweep else []

    nav = _run_nav(run, sort_by=sort_by, sort_desc=bool(sort_desc), q=filter)

    values = _store.list_values_for_run(run.id)
    value_payload = []
    for v in values:
        obs = obs_by_id.get(v.observable_id)
        if obs is None:
            continue
        # For image_set values, include the linked frame resources
        members = None
        dtype = _dtype_str(obs.dtype)
        if dtype == "image_set":
            ms = _store.list_image_set_members(v.id)
            members = [
                {
                    "index": m.index,
                    "resource_id": m.resource_id,
                    "resource_uuid": _resource_uuid(m.resource_id),
                    "label": m.label,
                }
                for m in ms
            ]
        value_payload.append({
            "observable_name": obs.name,
            "observable_uuid": obs.uuid,
            "dtype": dtype,
            "unit": obs.unit,
            "stage": obs.stage,
            "scalar_value": v.scalar_value,
            "array_key": v.array_key,
            "resource_id": v.resource_id,
            "resource_uuid": _resource_uuid(v.resource_id),
            "image_set_members": members,
            "is_stale": v.is_stale,
            "recorded_at": v.recorded_at,
            "value_uuid": v.uuid,
        })

    resources = _store.list_resources_for_run(run.id)
    lineage_up = [
        _enrich_lineage_edge(e, direction="up")
        for e in _store.list_incoming_edges(ArtifactKind.run, run.id)
    ]
    lineage_down = [
        _enrich_lineage_edge(e, direction="down")
        for e in _store.list_outgoing_edges(ArtifactKind.run, run.id)
    ]

    return {
        "run": run,
        "sweep": sweep,
        "studies": studies,
        "values": value_payload,
        "resources": resources,
        "lineage_up": lineage_up,
        "lineage_down": lineage_down,
        "nav": nav,
    }


@router.patch("/runs/{run_uuid}/status")
def update_run_status(run_uuid: str, req: UpdateRunStatusRequest):
    run = _resolve_run(run_uuid)
    started_at = datetime.now(timezone.utc) if req.status == RunStatus.running else None
    completed_at = (
        datetime.now(timezone.utc)
        if req.status in (RunStatus.completed, RunStatus.failed)
        else None
    )
    _store.update_run_status(run.id, req.status, started_at, completed_at)
    _event_bus.publish(
        RunEvent(event_type=f"run_{req.status.value}", sweep_id=run.sweep_id, run_id=run.id)
    )
    return {"ok": True}


@router.post("/runs/{run_uuid}/values")
def record_value(run_uuid: str, req: RecordScalarRequest):
    run = _resolve_run(run_uuid)
    obs = _store.get_observable_by_name(run.sweep_id, req.observable_name)
    if obs is None:
        raise HTTPException(404, f"Observable '{req.observable_name}' not declared for this sweep")
    val = _store.record_value(run.id, obs.id, req.value, None)
    _event_bus.publish(
        RunEvent(
            event_type="value_recorded",
            sweep_id=run.sweep_id,
            run_id=run.id,
            data={"observable": req.observable_name},
        )
    )
    return val


@router.get("/runs/{run_uuid}/arrays/{observable_name:path}")
def get_run_array(run_uuid: str, observable_name: str):
    """Fetch an array-typed observable's data as JSON for inline rendering.

    Returns {dtype, shape, data} where data is a nested list. The catalogue
    only stores arrays up through 3D; 4D+ would be unwieldy to ship as JSON
    anyway. Callers that need raw bytes should reach for HDF5 directly.
    """
    if _array_store is None:
        raise HTTPException(500, "ArrayStore not bound")
    run = _resolve_run(run_uuid)
    obs = _store.get_observable_by_name(run.sweep_id, observable_name)
    if obs is None:
        raise HTTPException(404, f"Observable {observable_name!r} not declared on this sweep")
    array_key = None
    for v in _store.list_values_for_run(run.id):
        if v.observable_id == obs.id and v.array_key:
            array_key = v.array_key
            break
    if not array_key:
        raise HTTPException(404, "No array value recorded for this run + observable")
    arr = _array_store.read(array_key)
    return {
        "dtype": _dtype_str(obs.dtype),
        "shape": list(arr.shape),
        "unit": obs.unit,
        "data": arr.tolist(),
    }


@router.get("/runs/{run_uuid}/resources")
def list_run_resources(run_uuid: str):
    return [_with_path(r) for r in _store.list_resources_for_run(_resolve_run(run_uuid).id)]


def _resource_path(res) -> str | None:
    """Absolute filesystem path on the server for this resource. Stored
    resources live inside the catalogue's resource store; register-by-reference
    resources keep their original abs_path."""
    if not res:
        return None
    raw = _resource_store.get_path(res.file_hash) if res.stored else res.abs_path
    return str(Path(raw).resolve()) if raw else None


def _with_path(res):
    """Resource row serialised to a dict with a `path` field appended."""
    if res is None:
        return None
    d = res.model_dump() if hasattr(res, "model_dump") else dict(res)
    d["path"] = _resource_path(res)
    return d


@router.get("/runs/{run_uuid}/visuals")
def list_run_visuals(run_uuid: str):
    """Return structured data for all image/video observables on this run."""
    pairs = _store.list_visual_values_for_run(_resolve_run(run_uuid).id)
    result = []
    for val, obs in pairs:
        res = _store.get_resource(val.resource_id) if val.resource_id else None
        result.append({
            "observable": obs.name,
            "dtype": _dtype_str(obs.dtype),
            "obs_value_id": val.id,
            "resource_id": val.resource_id,
            "resource_uuid": res.uuid if res else None,
        })
    return result


@router.get("/sweeps/{sweep_uuid}/arrays/{observable_name:path}")
def list_sweep_arrays(sweep_uuid: str, observable_name: str):
    """Return every run's array data for one array_1d / array_2d observable.

    Used by the sweep page's array-overlay plot. Reads all arrays in one
    HDF5 open via ArrayStore.read_batch — single open is what makes this
    cheap enough to ship as JSON.

    Caller is responsible for picking the right observable; we don't restrict
    to 1D since callers may want to overlay 2D ⇒ each row → trace as well,
    but in practice the UI only points this at array_1d observables.
    """
    if _array_store is None:
        raise HTTPException(500, "ArrayStore not bound")
    sweep = _resolve_sweep(sweep_uuid)
    obs = _store.get_observable_by_name(sweep.id, observable_name)
    if obs is None:
        raise HTTPException(404, f"Observable {observable_name!r} not on this sweep")
    runs = _store.list_runs(sweep.id)
    # Collect (run, array_key) for every run that recorded this observable.
    keys: list[str] = []
    pairs: list[tuple] = []  # (run, key)
    for r in runs:
        for v in _store.list_values_for_run(r.id):
            if v.observable_id == obs.id and v.array_key:
                keys.append(v.array_key)
                pairs.append((r, v.array_key))
                break
    batch = _array_store.read_batch(keys)
    out: list[dict] = []
    for r, key in pairs:
        arr = batch.get(key)
        if arr is None:
            continue
        out.append({
            "run_id": r.id,
            "run_uuid": r.uuid,
            "parameters": r.parameters,
            "data": arr.tolist(),
        })
    return {
        "observable": {
            "name": obs.name,
            "dtype": _dtype_str(obs.dtype),
            "unit": obs.unit,
        },
        "runs": out,
    }


@router.get("/sweeps/{sweep_uuid}/visuals/{observable_name:path}")
def list_sweep_visuals(sweep_uuid: str, observable_name: str):
    """Return per-run visual data for one observable across an entire sweep.

    For dtype=image_set, each cell carries the ordered list of frames
    (index, resource_id, label) so the comparison grid can render a synced
    scrubber across cells.
    """
    sweep = _resolve_sweep(sweep_uuid)
    pairs = _store.list_visual_values_for_sweep(sweep.id, observable_name)
    obs_row = _store.get_observable_by_name(sweep.id, observable_name)
    dtype = _dtype_str(obs_row.dtype) if obs_row else "image"
    is_set = dtype == "image_set"
    result = []
    for val, run in pairs:
        res = _store.get_resource(val.resource_id) if val.resource_id else None
        cell = {
            "run_id": run.id,
            "run_uuid": run.uuid,
            "parameters": run.parameters,
            "obs_value_id": val.id,
            "dtype": dtype,
            "resource_id": val.resource_id,
            "resource_uuid": res.uuid if res else None,
            "frames": None,
        }
        if is_set:
            members = _store.list_image_set_members(val.id)
            cell["frames"] = [
                {
                    "index": m.index,
                    "resource_id": m.resource_id,
                    "resource_uuid": _resource_uuid(m.resource_id),
                    "label": m.label,
                }
                for m in members
            ]
        result.append(cell)
    return result


# ── Resources ─────────────────────────────────────────────────────────────

@router.post("/runs/{run_uuid}/resources")
async def attach_resource(
    run_uuid: str,
    file: UploadFile = File(...),
    name: str = Query(default=""),
    resource_type: str = Query(default="custom"),
):
    run = _resolve_run(run_uuid)
    data = await file.read()
    file_hash, rel_path, file_size = _resource_store.store_bytes(data)
    return _store.create_resource(
        run_id=run.id,
        name=name or file.filename or "resource",
        resource_type=resource_type,
        file_hash=file_hash,
        rel_path=rel_path,
        file_size=file_size,
        mime_type=file.content_type,
        metadata={},
    )


@router.get("/resources")
def list_resources_route(
    sweep_uuid: str | None = None,
    study_uuid: str | None = None,
    resource_type: str | None = None,
    q: str | None = None,
):
    """Catalogue-wide resource index with optional sweep / study / type / name filters.

    The frontend uses this as the data source for the /resources page; chips
    in the toolbar set the query params. Each row is enriched with the
    producing run + sweep so the table can show provenance inline."""
    from sqlmodel import col, select
    from ..core.models import Resource, Run, Sweep

    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")

    # Resolve study → its sweep_ids so the SQL filter stays one query.
    study_sweep_ids: set[int] | None = None
    if study_uuid:
        study = _store.get_study_by_uuid(study_uuid)
        if study is None:
            raise HTTPException(404, "Study not found")
        study_sweep_ids = {
            sw.id for sw in _store.list_sweeps_in_study(study.id)
        }

    target_sweep_id: int | None = None
    if sweep_uuid:
        sw = _store.get_sweep_by_uuid(sweep_uuid)
        if sw is None:
            raise HTTPException(404, "Sweep not found")
        target_sweep_id = sw.id

    with _store.session() as s:
        stmt = (
            select(Resource, Run, Sweep)
            .join(Run, Resource.run_id == Run.id, isouter=True)
            .join(Sweep, Run.sweep_id == Sweep.id, isouter=True)
            .where(Sweep.catalogue_id == _catalogue_id)
            .order_by(Resource.id.desc())
        )
        if target_sweep_id is not None:
            stmt = stmt.where(Run.sweep_id == target_sweep_id)
        if study_sweep_ids is not None:
            if not study_sweep_ids:
                return []
            stmt = stmt.where(col(Run.sweep_id).in_(study_sweep_ids))
        if resource_type:
            stmt = stmt.where(Resource.resource_type == resource_type)
        rows = s.exec(stmt).all()

    qq = (q or "").strip().lower()
    out: list[dict] = []
    for res, run, sweep in rows:
        if qq and qq not in res.name.lower() and qq not in (res.resource_type or "").lower():
            continue
        out.append({
            "resource": _with_path(res),
            "run": {"uuid": run.uuid, "parameters": run.parameters} if run else None,
            "sweep": {"uuid": sweep.uuid, "name": sweep.name} if sweep else None,
        })
    return out


@router.get("/resources/{resource_uuid}/detail")
def get_resource_detail(resource_uuid: str):
    """One-shot payload for the Resource Detail page: metadata + producing
    run + enriched lineage edges in both directions."""
    from ..core.models import ArtifactKind

    res = _store.get_resource_by_uuid(resource_uuid)
    if res is None:
        raise HTTPException(404, "Resource not found")
    producing_run = _store.get_run(res.run_id) if res.run_id else None
    lineage_up = [
        _enrich_lineage_edge(e, direction="up")
        for e in _store.list_incoming_edges(ArtifactKind.resource, res.id)
    ]
    lineage_down = [
        _enrich_lineage_edge(e, direction="down")
        for e in _store.list_outgoing_edges(ArtifactKind.resource, res.id)
    ]
    return {
        "resource": _with_path(res),
        "producing_run": producing_run,
        "lineage_up": lineage_up,
        "lineage_down": lineage_down,
    }


@router.get("/resources/{resource_uuid}/download")
def download_resource(resource_uuid: str, inline: bool = False):
    """Serve a resource file.

    inline=true tells the browser to render the file in place (used for
    opening logs in a new tab); default is attachment which forces download.
    """
    res = _store.get_resource_by_uuid(resource_uuid)
    if res is None:
        raise HTTPException(404, "Resource not found")
    file_path = _resource_store.get_path(res.file_hash)
    if not file_path.exists():
        raise HTTPException(404, "File not found on disk")
    # Text-typed payloads (stdout/stderr) default to text/plain so the browser
    # renders them rather than offering to download them. Fallback to the
    # stored mime type or octet-stream.
    media_type = res.mime_type
    if media_type is None:
        if res.resource_type in ("stdout", "stderr") or res.name.endswith(".txt"):
            media_type = "text/plain; charset=utf-8"
        else:
            media_type = "application/octet-stream"
    # If the stored name lacks an extension but the mime type is informative,
    # derive one so the browser saves with the right extension and double-click
    # opens it in the right app.
    filename = res.name
    if "." not in filename:
        ext = _ext_for_mime(media_type) or _ext_for_resource_type(res.resource_type)
        if ext:
            filename = f"{filename}{ext}"
    return FileResponse(
        str(file_path),
        filename=filename,
        media_type=media_type,
        content_disposition_type="inline" if inline else "attachment",
    )


_MIME_EXT = {
    "application/x-hdf5":   ".h5",
    "application/x-numpy":  ".npy",
    "application/xml":      ".xml",
    "text/yaml":            ".yaml",
    "image/png":            ".png",
    "image/jpeg":           ".jpg",
    "application/json":     ".json",
    "video/mp4":            ".mp4",
    "video/webm":           ".webm",
}
_RESOURCE_TYPE_EXT = {
    "trajectory":         ".h5",
    "graph":              ".graphml",
    "initial_condition":  ".npy",
}


def _ext_for_mime(mime: str | None) -> str | None:
    if not mime:
        return None
    return _MIME_EXT.get(mime.split(";", 1)[0].strip().lower())


def _ext_for_resource_type(rtype: str | None) -> str | None:
    return _RESOURCE_TYPE_EXT.get(rtype or "")


# ── Current catalogue ─────────────────────────────────────────────────────

@router.get("/catalogue")
def get_current_catalogue():
    """The catalogue this server process is bound to. One per `sutra serve`."""
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound to this server")
    cat = _store.get_catalogue(_catalogue_id)
    return cat


@router.get("/catalogue/summary")
def catalogue_summary():
    """Home-page payload: catalogue, sweeps with run/status counts, studies, stale count."""
    from collections import Counter
    from ..core.models import ArtifactKind

    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound to this server")

    cat = _store.get_catalogue(_catalogue_id)
    sweeps = _store.list_sweeps(_catalogue_id)
    studies = _store.list_studies(_catalogue_id)

    sweep_info = []
    sweep_to_studies: dict[int, list[str]] = {}
    # Count stale observable_values per sweep (via their run's sweep_id) in
    # one query. Named_plots aren't sweep-scoped so they stay out of the
    # per-sweep count — they show up only in the masthead pill total.
    obs_stale_by_sweep: dict[int, int] = {}
    with _store.session() as s:
        from sqlmodel import select
        from ..core.models import ObservableValue, Run
        rows = s.exec(
            select(Run.sweep_id, ObservableValue.id)
            .join(Run, ObservableValue.run_id == Run.id)
            .where(ObservableValue.is_stale == True)  # noqa: E712
        ).all()
        for sweep_id, _vid in rows:
            obs_stale_by_sweep[sweep_id] = obs_stale_by_sweep.get(sweep_id, 0) + 1
    for sw in sweeps:
        runs = _store.list_runs(sw.id)
        status_counts = Counter(r.status.value for r in runs)
        # Timestamps for the home-page activity sparkline. Use started_at when
        # set, otherwise completed_at, otherwise the sweep's created_at as a
        # weak fallback so pending-only sweeps still anchor in time. None
        # entries are filtered out on the client.
        run_timestamps = [
            (r.started_at or r.completed_at).isoformat()
            if (r.started_at or r.completed_at)
            else None
            for r in runs
        ]
        sweep_info.append({
            "id": sw.id,
            "uuid": sw.uuid,
            "name": sw.name,
            "description": sw.description,
            "tags": sw.tags,
            "parameter_keys": list(sw.parameter_schema.keys()),
            "created_at": sw.created_at,
            "n_runs": len(runs),
            "n_stale": sum(1 for r in runs if r.is_stale) + obs_stale_by_sweep.get(sw.id, 0),
            "status_counts": dict(status_counts),
            "run_timestamps": run_timestamps,
        })

    study_info = []
    for st in studies:
        member_sweeps = _store.list_sweeps_in_study(st.id)
        member_ids = {sw.id for sw in member_sweeps}
        for sid in member_ids:
            sweep_to_studies.setdefault(sid, []).append(st.uuid)
        total_runs = sum(len(_store.list_runs(sw.id)) for sw in member_sweeps)
        study_info.append({
            "id": st.id,
            "uuid": st.uuid,
            "name": st.name,
            "description": st.description,
            "tags": st.tags,
            "created_at": st.created_at,
            "n_sweeps": len(member_sweeps),
            "n_runs": total_runs,
            "sweep_uuids": [sw.uuid for sw in member_sweeps],
        })

    # Stale count across all artifact kinds with is_stale
    stale_rows = _store.list_stale(_catalogue_id)
    stale_counts: dict[str, int] = {}
    for s in stale_rows:
        stale_counts[s["kind"]] = stale_counts.get(s["kind"], 0) + 1

    return {
        "catalogue": cat,
        "sweeps": sweep_info,
        "studies": study_info,
        "sweep_studies": sweep_to_studies,   # {sweep_id: [study_uuid, ...]}
        "stale": {
            "total": sum(stale_counts.values()),
            "by_kind": stale_counts,
        },
    }


# ── Studies ───────────────────────────────────────────────────────────────

class CreateStudyRequest(BaseModel):
    name: str
    description: str | None = None
    tags: dict = {}


@router.get("/studies")
def list_studies():
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    return _store.list_studies(_catalogue_id)


@router.post("/studies")
def create_study(req: CreateStudyRequest):
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    return _store.create_study(_catalogue_id, req.name, req.description, req.tags)


@router.get("/studies/{study_uuid}")
def get_study(study_uuid: str):
    st = _store.get_study_by_uuid(study_uuid)
    if st is None:
        raise HTTPException(404, "Study not found")
    member_sweeps = _store.list_sweeps_in_study(st.id)

    # Aggregate stats via the SDK helper to avoid duplication
    from ..sdk import Study as _StudyObj
    stats = _StudyObj(st.id, _store).aggregate_stats()

    return {
        "study": st,
        "sweeps": member_sweeps,
        "aggregate_stats": stats,
    }


@router.post("/studies/{study_uuid}/sweeps/{sweep_uuid}")
def add_sweep_to_study(study_uuid: str, sweep_uuid: str):
    st = _store.get_study_by_uuid(study_uuid)
    sw = _store.get_sweep_by_uuid(sweep_uuid)
    if st is None or sw is None:
        raise HTTPException(404, "Study or sweep not found")
    _store.add_sweep_to_study(st.id, sw.id)
    return {"ok": True}


@router.delete("/studies/{study_uuid}/sweeps/{sweep_uuid}")
def remove_sweep_from_study(study_uuid: str, sweep_uuid: str):
    st = _store.get_study_by_uuid(study_uuid)
    sw = _store.get_sweep_by_uuid(sweep_uuid)
    if st is None or sw is None:
        raise HTTPException(404, "Study or sweep not found")
    _store.remove_sweep_from_study(st.id, sw.id)
    return {"ok": True}


# ── Lineage ───────────────────────────────────────────────────────────────

@router.get("/lineage")
def lineage_walk(
    uuid: str,
    direction: str = Query("down", pattern="^(up|down)$"),
    max_depth: int = 10,
):
    """Walk the lineage graph from any artifact. Kind inferred from UUID prefix."""
    from ..core.models import ArtifactKind

    prefix_map = {
        "run-": ("run", _store.get_run_by_uuid),
        "resource-": ("resource", _store.get_resource_by_uuid),
        "nplot-": ("named_plot", _store.get_named_plot),
    }
    artifact_id = None
    kind = None
    for prefix, (k, lookup) in prefix_map.items():
        if uuid.startswith(prefix):
            row = lookup(uuid)
            if row is None:
                raise HTTPException(404, f"{k} {uuid} not found")
            artifact_id, kind = row.id, k
            break
    if kind is None and uuid.startswith("obsval-"):
        from sqlmodel import select
        from ..core.models import ObservableValue
        with _store.session() as s:
            row = s.exec(select(ObservableValue).where(ObservableValue.uuid == uuid)).first()
        if row is None:
            raise HTTPException(404, f"observable_value {uuid} not found")
        artifact_id, kind = row.id, "observable_value"
    if kind is None:
        raise HTTPException(400, f"UUID {uuid!r} has no recognized prefix")

    raw_edges = _store.lineage(
        ArtifactKind(kind), artifact_id,
        direction=direction, max_depth=max_depth,
    )
    # Enrich each visited node with its uuid + display name so the UI can
    # render links and human-readable labels without a second round-trip.
    edges = []
    for e in raw_edges:
        node_uuid, node_name = _lookup_artifact(e["kind"], e["id"])
        path = None
        if e["kind"] == "resource":
            res = _store.get_resource(e["id"])
            path = _resource_path(res) if res else None
        edges.append({
            **e,
            "uuid": node_uuid,
            "display_name": node_name or e.get("name"),
            "path": path,
        })
    return {
        "kind": kind,
        "id": artifact_id,
        "uuid": uuid,
        "direction": direction,
        "edges": edges,
    }


@router.get("/stale")
def list_stale_artifacts(kind: str | None = None):
    """List stale artifacts in the catalogue, optionally filtered to one kind."""
    from ..core.models import ArtifactKind

    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    kinds = [ArtifactKind(kind)] if kind else None
    return _store.list_stale(_catalogue_id, kinds=kinds)


# ── Named plots ───────────────────────────────────────────────────────────

class CreateNamedPlotRequest(BaseModel):
    name: str
    config: dict
    sweep_id: int | None = None    # initial source (the sweep it was promoted from)


class UpdateNamedPlotRequest(BaseModel):
    name: str | None = None
    config: dict | None = None
    sweep_ids: list[int] | None = None    # replace source list


def _column_visible_to_sweep(col_key: str, sweep) -> bool:
    """Whether a plot column key (e.g. "p:Re" or "o:result.Cd") refers to a
    column visible to the given sweep."""
    if not col_key:
        return True
    if col_key.startswith("p:"):
        return col_key[2:] in (sweep.parameter_schema or {})
    if col_key.startswith("o:"):
        obs = _store.list_observables(sweep.id)
        return any(o.name == col_key[2:] for o in obs)
    return False


def _plot_columns(config: dict) -> list[str]:
    """The full set of column keys the plot config currently references."""
    raw = [
        config.get("x"),
        config.get("y"),
        config.get("color"),
        *(config.get("extraYs") or []),
    ]
    return [c for c in raw if c]


def _candidate_sweep_pool(catalogue_id: int, config: dict):
    """Resolve which sweeps are eligible to source the plot.

    The plot's config has a `sweep_uuids` field that toggles between two modes:
      - None / missing  →  *auto* mode: every sweep in the catalogue is a
                            candidate. New plots default to this.
      - list[str]       →  *curated* mode: only the listed sweeps are
                            candidates. Users opt into curation by interacting
                            with the Sources checkboxes on the detail page.

    Returns sweeps in catalogue order; the caller still filters by column
    visibility before counting them as active sources.
    """
    explicit = config.get("sweep_uuids")
    all_sweeps = _store.list_sweeps(catalogue_id)
    if explicit is None:
        return all_sweeps
    wanted = set(explicit)
    return [sw for sw in all_sweeps if sw.uuid in wanted]


def _auto_sources_for_plot(catalogue_id: int, config: dict) -> list[int]:
    """Active source sweep ids = pool ∩ column-visibility filter."""
    cols = _plot_columns(config)
    return [
        sw.id
        for sw in _candidate_sweep_pool(catalogue_id, config)
        if all(_column_visible_to_sweep(c, sw) for c in cols)
    ]


def _serialize_named_plot(p) -> dict:
    """Plain dict with config parsed from JSON and auto-derived sources."""
    config = json.loads(p.config_json) if p.config_json else {}
    auto_ids = _auto_sources_for_plot(p.catalogue_id, config)
    return {
        "id": p.id,
        "uuid": p.uuid,
        "name": p.name,
        "config": config,
        "bookmarked": p.bookmarked,
        "is_stale": p.is_stale,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        "sources": [{"sweep_id": sid, "label": None} for sid in auto_ids],
        "sweep_uuids": config.get("sweep_uuids"),
    }


@router.get("/named-plots")
def list_named_plots_route():
    """List all named plots in the catalogue with their config + sources."""
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    plots = _store.list_named_plots(_catalogue_id)
    return [_serialize_named_plot(p) for p in plots]


@router.post("/named-plots")
def create_named_plot_route(req: CreateNamedPlotRequest):
    """Create a named plot. sweep_id is informational (the sweep this plot was
    promoted from) — actual sources are auto-derived from column visibility."""
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    plot = _store.create_named_plot(_catalogue_id, req.name, req.config)
    return _serialize_named_plot(_store.get_named_plot(plot.uuid))


@router.get("/named-plots/{uuid}")
def get_named_plot_route(uuid: str):
    """Build the Plot Detail payload.

    Reports the full catalogue's sweeps as `candidate_sweeps` so the UI can
    render a checkbox list that drives `config.sweep_uuids` either direction.
    `sources_detail` is the subset of candidates that are both selected
    (by the curation pool) AND have every configured column visible — those
    contribute the actual runs in the payload.
    """
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    config = json.loads(plot.config_json) if plot.config_json else {}
    cols = _plot_columns(config)
    pool = _candidate_sweep_pool(plot.catalogue_id, config)
    pool_ids = {sw.id for sw in pool}

    sources: list[dict] = []
    runs_payload: list[dict] = []
    observables: dict[int, object] = {}
    candidate_payload: list[dict] = []

    # Build the candidate list (every catalogue sweep) so the UI knows the
    # full universe, plus per-sweep status: in-pool, columns-match, etc.
    for sweep in _store.list_sweeps(plot.catalogue_id):
        sweep_obs = _store.list_observables(sweep.id)
        in_pool = sweep.id in pool_ids
        columns_match = all(_column_visible_to_sweep(c, sweep) for c in cols)
        candidate_payload.append({
            "sweep": sweep,
            "parameter_schema": sweep.parameter_schema,
            "observable_names": [o.name for o in sweep_obs],
            "in_pool": in_pool,
            "columns_match": columns_match,
        })

        if not (in_pool and columns_match):
            continue

        sources.append({
            "sweep": sweep,
            "parameter_schema": sweep.parameter_schema,
        })
        obs_by_id = {o.id: o for o in sweep_obs}
        for o in sweep_obs:
            observables[o.id] = o
        for r in _store.list_runs(sweep.id):
            scalars: dict[str, float] = {}
            for v in _store.list_values_for_run(r.id):
                if v.scalar_value is None:
                    continue
                obs = obs_by_id.get(v.observable_id)
                if obs is None:
                    continue
                scalars[obs.name] = v.scalar_value
            runs_payload.append({
                "id": r.id,
                "uuid": r.uuid,
                "sweep_uuid": sweep.uuid,
                "status": r.status.value,
                "parameters": r.parameters,
                "scalars": scalars,
                "tags": r.tags,
                "notes": r.notes,
                "bookmarked": r.bookmarked,
                "is_stale": r.is_stale,
                "started_at": r.started_at,
                "completed_at": r.completed_at,
            })

    return {
        **_serialize_named_plot(plot),
        "sources_detail": sources,
        "candidate_sweeps": candidate_payload,
        "runs": runs_payload,
        "observables": list(observables.values()),
    }


@router.patch("/named-plots/{uuid}")
def update_named_plot_route(uuid: str, req: UpdateNamedPlotRequest):
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    if req.config is not None:
        _store.update_named_plot_config_by_id(plot.id, req.config)
    if req.name is not None and req.name != plot.name:
        _store.upsert_named_plot(
            catalogue_id=_catalogue_id,
            name=req.name,
            config=json.loads(plot.config_json) if plot.config_json else {},
            bookmarked=plot.bookmarked,
            uuid=plot.uuid,
        )
    # req.sweep_ids is legacy — sources are driven by config.sweep_uuids
    # (null = auto across all catalogue sweeps, list = curated picks).
    return _serialize_named_plot(_store.get_named_plot(uuid))


@router.delete("/named-plots/{uuid}")
def delete_named_plot_route(uuid: str):
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    _store.delete_named_plot(uuid)
    return {"ok": True}


# ── Code plots (matplotlib/seaborn exec) ──────────────────────────────────

class RenderPreviewRequest(BaseModel):
    source:       str
    sweep_uuids:  list[str] | None = None
    figsize:      tuple[float, float] = (6.0, 4.0)
    dpi:          int = 140
    # Per-run scope: when set, the payload is narrowed to just this run.
    # The script sees a one-row df + one-element array stacks.
    run_uuid:     str | None = None


class PromoteToObservableRequest(BaseModel):
    sweep_uuid:      str
    observable_name: str          # e.g. "result.bifurcation_diagram"
    description:     str | None = None


def _code_plot_payload(
    *,
    sweep_uuids: list[str] | None,
    run_uuid: str | None = None,
) -> dict:
    """Resolve the runs/arrays a code_plot will see, return the payload the
    worker needs. Pure data — no matplotlib touched here."""
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    # Resolve scope: null → every sweep in the catalogue; list → curated.
    sweeps = _store.list_sweeps(_catalogue_id)
    if sweep_uuids is not None:
        wanted = set(sweep_uuids)
        sweeps = [s for s in sweeps if s.uuid in wanted]

    df_records: list[dict] = []
    array_keys_by_obs: dict[str, list[str | None]] = {}
    status_pairs: list[tuple[int, str]] = []

    for sw in sweeps:
        observables = _store.list_observables(sw.id)
        array_obs = {o.name: o for o in observables
                     if _dtype_str(o.dtype) in ("array_1d", "array_2d", "array_3d")}

        rows = _store.list_scalar_values_for_sweep(sw.id)
        # Pull array_key per run × obs once via a single value scan.
        run_to_array_keys: dict[int, dict[str, str | None]] = {}
        if array_obs:
            from ..core.models import ObservableValue, Observable
            from sqlmodel import select, col
            with _store.session() as s:
                vals = s.exec(
                    select(ObservableValue, Observable)
                    .join(Observable, col(ObservableValue.observable_id) == col(Observable.id))
                    .where(
                        col(ObservableValue.run_id).in_([r["_run_id"] for r in rows]),
                        col(Observable.name).in_(list(array_obs)),
                        col(ObservableValue.array_key).isnot(None),
                    )
                ).all()
                for v, o in vals:
                    run_to_array_keys.setdefault(v.run_id, {})[o.name] = v.array_key

        for row in rows:
            run_id = row.pop("_run_id")
            run    = _store.get_run(run_id)
            if run is None:
                continue
            # Per-run scope: drop every record that doesn't match the focal run.
            if run_uuid is not None and run.uuid != run_uuid:
                continue
            status_pairs.append((run_id, run.status.value))

            df_records.append({
                "run_uuid":     row["run_uuid"],
                "status":       row["status"],
                "sweep_uuid":   sw.uuid,
                "sweep_name":   sw.name,
                "bookmarked":   bool(run.bookmarked),
                "is_stale":     bool(run.is_stale),
                "started_at":   run.started_at.isoformat() if run.started_at else None,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
                "notes":        run.notes,
                **{k: v for k, v in row.items()
                   if k not in ("run_uuid", "status")},
            })

            # array_keys aligned with df rows: append the key (or None) for
            # each known array observable.
            for obs_name in array_obs:
                array_keys_by_obs.setdefault(obs_name, []).append(
                    run_to_array_keys.get(run_id, {}).get(obs_name)
                )

    return {
        "df_records":         df_records,
        "array_keys_by_obs":  array_keys_by_obs,
        "status_signature":   plot_exec.status_signature(status_pairs),
    }


def _code_plot_log_path() -> "Path":
    return (_root_path or Path(".")) / ".sutra" / "code_plots.log"


def _do_render(
    *, plot_uuid: str, source: str, sweep_uuids: list[str] | None,
    figsize: tuple[float, float], dpi: int,
    run_uuid: str | None = None,
):
    """Shared render path: payload → cache → worker → audit log → Response.

    `run_uuid` narrows the payload to a single run (per-run scope). The
    cache key encodes it so per-run and sweep-scope renders don't collide.
    Returns a Response whose body is PNG bytes and whose X-Code-Plot-Stdout
    header carries the captured stdout (base64 to escape newlines)."""
    import base64
    import time as _t
    from fastapi.responses import Response

    payload = _code_plot_payload(sweep_uuids=sweep_uuids, run_uuid=run_uuid)
    key = plot_exec.cache_key(
        script=source, sweep_uuids=sweep_uuids,
        status_signature=payload["status_signature"],
    )
    cached = plot_exec.cache_get(key)
    if cached is not None:
        png, etag, stdout = cached
        return Response(
            png, media_type="image/png",
            headers={"ETag": etag,
                     "X-Code-Plot-Stdout": base64.b64encode(stdout.encode()).decode()},
        )

    t0 = _t.perf_counter()
    try:
        png, stdout = plot_exec.render_code_plot(
            script=source,
            df_records=payload["df_records"],
            array_keys_by_obs=payload["array_keys_by_obs"],
            array_store_path=str(_array_store.h5_path) if _array_store else "",
            figsize=figsize, dpi=dpi,
        )
    except plot_exec.CodePlotError as e:
        plot_exec.audit_log(
            log_path=_code_plot_log_path(), plot_uuid=plot_uuid, script=source,
            success=False, ms=(_t.perf_counter() - t0) * 1000, error=e.message,
        )
        raise HTTPException(422, {"message":   e.message,
                                  "traceback": e.traceback,
                                  "line_no":   e.line_no,
                                  "stdout":    e.stdout})
    ms = (_t.perf_counter() - t0) * 1000
    plot_exec.audit_log(
        log_path=_code_plot_log_path(), plot_uuid=plot_uuid, script=source,
        success=True, ms=ms,
    )
    etag = f'W/"{key[:16]}"'
    plot_exec.cache_put(key, png, etag, stdout=stdout)
    return Response(
        png, media_type="image/png",
        headers={"ETag": etag,
                 "X-Code-Plot-Stdout": base64.b64encode(stdout.encode()).decode()},
    )


@router.get("/named-plots/{uuid}/schema")
def code_plot_schema(uuid: str):
    """Names visible to a code_plot's script — used by the editor's
    autocomplete. Returns: df column names (params + scalars + meta) AND
    array-observable names load_array() can be called with."""
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    config = json.loads(plot.config_json) if plot.config_json else {}
    sweep_uuids = config.get("sweep_uuids")
    payload = _code_plot_payload(sweep_uuids=sweep_uuids)

    # Meta columns the worker injects on every record — not real params.
    META_COLS = {
        "run_uuid", "status", "sweep_uuid", "sweep_name",
        "bookmarked", "is_stale", "started_at", "completed_at", "notes",
    }
    # Param keys per sweep — preferred source for "what to put in the
    # picker label". Falls back to a heuristic if a sweep row's lost.
    param_keys_by_sweep: dict[str, set[str]] = {}
    if _catalogue_id is not None:
        for sw in _store.list_sweeps(_catalogue_id):
            param_keys_by_sweep[sw.uuid] = set((sw.parameter_schema or {}).keys())

    df_cols: set[str] = set()
    runs: list[dict] = []
    for rec in payload["df_records"]:
        df_cols.update(rec.keys())
        ru = rec.get("run_uuid")
        if not ru:
            continue
        sweep_uuid = rec.get("sweep_uuid") or ""
        wanted_params = param_keys_by_sweep.get(sweep_uuid)
        if wanted_params is None:
            # No sweep-side schema → assume non-meta, non-dotted keys.
            wanted_params = {
                k for k in rec
                if k not in META_COLS and "." not in k
            }
        params = {
            k: rec[k] for k in wanted_params
            if k in rec and rec[k] is not None
        }
        runs.append({
            "uuid":       ru,
            "sweep_uuid": sweep_uuid,
            "params":     params,
        })

    # Empty curation → fall back to catalogue-wide column union so the
    # editor has SOMETHING to autocomplete against. Render path keeps
    # the strict `[]` = "no sweeps" semantics.
    if not df_cols and not sweep_uuids:
        fallback = _code_plot_payload(sweep_uuids=None)
        for rec in fallback["df_records"]:
            df_cols.update(rec.keys())
        # array obs from the fallback too, since `load_array` autocomplete
        # would otherwise also be empty.
        array_keys = fallback["array_keys_by_obs"]
    else:
        array_keys = payload["array_keys_by_obs"]
    return {
        "df_columns": sorted(df_cols),
        "array_observables": sorted(array_keys),
        "n_runs": len(payload["df_records"]),
        # Per-run picker + promote use the runs list; client formats labels.
        "runs": runs,
    }


class CodePlotCompleteRequest(BaseModel):
    source:   str
    line:     int          # 1-indexed (jedi convention)
    column:   int          # 0-indexed
    df_columns:        list[str] = []
    array_observables: list[str] = []


_JEDI_TYPE_MAP = {
    "module":    "namespace",
    "class":     "class",
    "instance":  "variable",
    "function":  "function",
    "param":     "variable",
    "path":      "text",
    "keyword":   "keyword",
    "property":  "property",
    "statement": "variable",
}


def _codeplot_prelude(
    df_columns: list[str], array_observables: list[str],
) -> str:
    """A stub jedi reads to know what `df`, `ax`, `load_array` etc. are.

    `df` is initialized as a literal DataFrame so jedi infers both the type
    AND the column set — so `df.<col>`, `df["…"]`, `df.groupby(...).agg(...)`
    chains all resolve. seaborn is best-effort: imported in a try/except so
    completion still works when seaborn is missing from the env."""
    cols = df_columns or ["run_uuid", "status", "sweep_uuid", "sweep_name"]
    # Quote-safe: column names can in principle contain dots/spaces; the
    # backtick repr is fine for jedi which only reads the string content.
    df_init = ", ".join(f'{json.dumps(c)}: [0.0]' for c in cols)
    return (
        "import pandas as pd\n"
        "import numpy as np\n"
        "import matplotlib.pyplot as plt\n"
        "from matplotlib.figure import Figure\n"
        "from matplotlib.axes import Axes\n"
        "try:\n"
        "    import seaborn as sns\n"
        "except ImportError:\n"
        "    sns = None  # type: ignore\n"
        f"df: pd.DataFrame = pd.DataFrame({{{df_init}}})\n"
        "row = df.iloc[0]\n"
        "fig: Figure = plt.figure()\n"
        "ax: Axes = fig.add_subplot()\n"
        "def load_array(name: str) -> np.ndarray: ...\n"
        f"# array obs: {', '.join(array_observables) or '(none)'}\n"
        "# --- user code below ---\n"
    )


@router.post("/codeplot/complete")
def codeplot_complete(req: CodePlotCompleteRequest):
    """jedi-backed Python completion for the code_plot editor.

    The client passes its current schema (df_columns + array_observables);
    we synthesize a prelude so jedi sees a typed `df`/`ax`/`fig`/... and
    returns completions for arbitrary chained expressions."""
    import jedi
    prelude = _codeplot_prelude(req.df_columns, req.array_observables)
    full_source = prelude + req.source
    line_offset = prelude.count("\n")
    try:
        script = jedi.Script(code=full_source)
        completions = script.complete(
            line=req.line + line_offset, column=req.column,
        )
    except Exception as e:
        # Jedi parser errors on half-typed source are routine — return empty
        # rather than 500ing so the editor stays responsive.
        return {"completions": [], "error": str(e)[:120]}
    out: list[dict] = []
    for c in completions[:80]:
        out.append({
            "label":  c.name,
            "type":   _JEDI_TYPE_MAP.get(c.type, "text"),
            "detail": ((c.description or "").splitlines() or [""])[0][:80] or None,
        })
    return {"completions": out}


@router.get("/named-plots/{uuid}/render")
def render_named_plot(uuid: str):
    """Render a code_plot to PNG, cached by (script × runs-in-scope)."""
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    config = json.loads(plot.config_json) if plot.config_json else {}
    if config.get("plot_type") != "code_plot":
        raise HTTPException(400, "Plot is not a code_plot")
    return _do_render(
        plot_uuid=uuid,
        source=config.get("source") or "",
        sweep_uuids=config.get("sweep_uuids"),
        figsize=tuple(config.get("figsize") or (6.0, 4.0)),
        dpi=int(config.get("dpi") or 140),
    )


@router.post("/named-plots/{uuid}/render-preview")
def render_named_plot_preview(uuid: str, req: RenderPreviewRequest):
    """Render an unsaved edit — same engine, same cache. Lets the editor
    show output before the user commits the new source. Per-run scope:
    set `run_uuid` to focus the payload on a single run."""
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    return _do_render(
        plot_uuid=uuid,
        source=req.source,
        sweep_uuids=req.sweep_uuids,
        figsize=tuple(req.figsize),
        dpi=req.dpi,
        run_uuid=req.run_uuid,
    )


@router.post("/named-plots/{uuid}/promote-to-observable")
def promote_code_plot_to_observable(uuid: str, req: PromoteToObservableRequest):
    """Turn a per-run code_plot into an image observable on a sweep.

    Iterates over every run in the sweep, renders the script for each one,
    and records the resulting PNG as an observable value. The image
    observable is declared sweep-local at version 1; future runs of this
    sweep can pick it up by re-promoting after they finish."""
    plot = _store.get_named_plot(uuid)
    if plot is None:
        raise HTTPException(404, "Named plot not found")
    config = json.loads(plot.config_json) if plot.config_json else {}
    if config.get("plot_type") != "code_plot":
        raise HTTPException(400, "Plot is not a code_plot")
    source = config.get("source") or ""
    if not source.strip():
        raise HTTPException(400, "code_plot source is empty")
    sweep = _resolve_sweep(req.sweep_uuid)

    # Declare the image observable (sweep-local). If it already exists at
    # the same name, the SDK no-ops; we just re-record values below.
    obs = _store.get_observable_by_name(sweep.id, req.observable_name)
    if obs is None:
        obs = _store.create_observable(
            catalogue_id=sweep.catalogue_id,
            sweep_id=sweep.id,
            name=req.observable_name,
            stage="result",
            dtype="image",
            unit=None,
            description=req.description,
        )

    figsize = tuple(config.get("figsize") or (6.0, 4.0))
    dpi     = int(config.get("dpi") or 140)

    rendered = 0
    failures: list[dict] = []
    for run in _store.list_runs(sweep.id):
        payload = _code_plot_payload(
            sweep_uuids=[sweep.uuid], run_uuid=run.uuid,
        )
        try:
            png, _stdout = plot_exec.render_code_plot(
                script=source,
                df_records=payload["df_records"],
                array_keys_by_obs=payload["array_keys_by_obs"],
                array_store_path=str(_array_store.h5_path) if _array_store else "",
                figsize=figsize, dpi=dpi,
            )
        except plot_exec.CodePlotError as e:
            failures.append({"run_uuid": run.uuid, "message": e.message})
            continue

        # Persist as a resource + record the observable value pointing at it.
        fhash, rel_path, file_size = _resource_store.store_bytes(png)
        res = _store.create_resource(
            run_id=run.id, name=f"{req.observable_name}.png",
            resource_type="_observable_image",
            file_hash=fhash, rel_path=rel_path, file_size=file_size,
            mime_type="image/png",
            metadata={"observable": req.observable_name,
                      "promoted_from": plot.uuid},
        )
        _store.record_value(run.id, obs.id, None, None, resource_id=res.id)
        rendered += 1

    return {
        "observable_uuid": obs.uuid,
        "observable_name": obs.name,
        "rendered":        rendered,
        "failed":          len(failures),
        "failures":        failures[:5],
    }


# ── Chat sessions ─────────────────────────────────────────────────────────

class ChatSessionCreate(BaseModel):
    name:     str
    messages: list[dict]               # arbitrary frontend shape; stored as JSON


class ChatSessionPatch(BaseModel):
    name:     str | None = None
    messages: list[dict] | None = None
    pinned:   bool | None = None


def _serialize_session(row) -> dict:
    return {
        "uuid":       row.uuid,
        "name":       row.name,
        "messages":   json.loads(row.messages_json) if row.messages_json else [],
        "pinned":     bool(row.pinned),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/chat-sessions")
def list_chat_sessions_route():
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    return [_serialize_session(s) for s in _store.list_chat_sessions(_catalogue_id)]


@router.post("/chat-sessions")
def create_chat_session_route(req: ChatSessionCreate):
    if _catalogue_id is None:
        raise HTTPException(404, "No catalogue bound")
    row = _store.create_chat_session(
        catalogue_id=_catalogue_id,
        name=req.name,
        messages_json=json.dumps(req.messages),
    )
    return _serialize_session(row)


@router.get("/chat-sessions/{uuid}")
def get_chat_session_route(uuid: str):
    row = _store.get_chat_session(uuid)
    if row is None:
        raise HTTPException(404, "Chat session not found")
    return _serialize_session(row)


@router.patch("/chat-sessions/{uuid}")
def update_chat_session_route(uuid: str, req: ChatSessionPatch):
    row = _store.update_chat_session(
        uuid,
        name=req.name,
        messages_json=json.dumps(req.messages) if req.messages is not None else None,
        pinned=req.pinned,
    )
    if row is None:
        raise HTTPException(404, "Chat session not found")
    return _serialize_session(row)


@router.delete("/chat-sessions/{uuid}")
def delete_chat_session_route(uuid: str):
    row = _store.get_chat_session(uuid)
    if row is None:
        raise HTTPException(404, "Chat session not found")
    _store.delete_chat_session(uuid)
    return {"ok": True}


# ── SSE event stream ──────────────────────────────────────────────────────

@router.get("/llm/config")
def get_llm_config():
    """Return current LLM configuration (model, base_url — no API key)."""
    from ..llm.config import LLMConfig
    cfg = LLMConfig.load(_root_path)
    return {"model": cfg.model, "base_url": cfg.base_url}


class ChatMessage(BaseModel):
    role: str   # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    messages:    list[ChatMessage]
    sweep_uuid:  str | None = None   # e.g. "sweep-abc123"
    run_uuid:    str | None = None   # e.g. "run-abc123"


class ToolCallRequest(BaseModel):
    name: str
    args: dict


@router.get("/mentions")
def mentions(
    q: str = "",
    kinds: str | None = None,
    limit: int = 30,
):
    """Typeahead source for the chat panel's '@' mention popup.

    Returns up to ``limit`` candidates across all artifact kinds. Each row
    carries enough display data for a tight one-line option:

        {kind, uuid, label, sublabel}

    Match is case-insensitive substring on the label (artifact name/uuid
    prefix). Ranks exact-prefix matches above mid-string matches above
    UUID-prefix matches.

    ``kinds`` is a comma-separated subset of {sweep, run, plot, resource,
    study, observable}. Defaults to all."""
    if _catalogue_id is None or _store is None:
        raise HTTPException(404, "No catalogue bound")
    requested = {k.strip() for k in kinds.split(",")} if kinds else None
    needle = q.strip().lower()

    out: list[dict] = []

    def take(kind: str) -> bool:
        return requested is None or kind in requested

    # Sweeps
    if take("sweep"):
        for sw in _store.list_sweeps(_catalogue_id):
            out.append({
                "kind": "sweep", "uuid": sw.uuid,
                "label": sw.name,
                "sublabel": sw.uuid,
            })

    # Studies
    if take("study"):
        for st in _store.list_studies(_catalogue_id):
            out.append({
                "kind": "study", "uuid": st.uuid,
                "label": st.name,
                "sublabel": st.uuid,
            })

    # Named plots
    if take("plot"):
        for p in _store.list_named_plots(_catalogue_id):
            out.append({
                "kind": "plot", "uuid": p.uuid,
                "label": p.name,
                "sublabel": p.uuid,
            })

    # Observables — catalogue-scoped names + their dtype
    if take("observable"):
        for o in _store.list_catalogue_observables(_catalogue_id):
            out.append({
                "kind": "observable", "uuid": o.uuid,
                "label": o.name,
                "sublabel": _dtype_str(o.dtype),
            })

    # Runs — bounded by `limit * 4` to keep memory in check on big
    # catalogues; the filter step below narrows it.
    if take("run"):
        n_seen = 0
        for sw in _store.list_sweeps(_catalogue_id):
            for run in _store.list_runs(sw.id):
                params = ", ".join(f"{k}={v}" for k, v in run.parameters.items())
                out.append({
                    "kind": "run", "uuid": run.uuid,
                    "label": f"{sw.name}: {params}" if params else run.uuid,
                    "sublabel": run.uuid,
                })
                n_seen += 1
                if n_seen >= limit * 4:
                    break
            if n_seen >= limit * 4:
                break

    # Resources — same bounding logic
    if take("resource"):
        from sqlmodel import select
        from ..core.models import Resource
        with _store.session() as s:
            rows = s.exec(select(Resource).limit(limit * 4)).all()
            for r in rows:
                out.append({
                    "kind": "resource", "uuid": r.uuid,
                    "label": r.name,
                    "sublabel": f"{r.resource_type} · {r.uuid[:16]}",
                })

    # Match + rank
    def score(row: dict) -> tuple[int, str]:
        label = row["label"].lower()
        if not needle:
            return (3, label)
        if label.startswith(needle):           return (0, label)
        if needle in label:                    return (1, label)
        if row["uuid"].lower().startswith(needle): return (2, label)
        return (9, label)                                       # excluded

    filtered = [r for r in out if score(r)[0] < 9] if needle else out
    filtered.sort(key=score)
    return filtered[:limit]


@router.post("/llm/tool")
def llm_tool_call(req: ToolCallRequest):
    """Invoke a single LLM tool directly — bypasses the chat loop.

    Used by the chat panel's tool-effect "undo" buttons and any UI surface
    that wants to fire a tool without going through the model. Returns
    ``{text, action}`` matching what ``ToolHandler.dispatch`` produces."""
    from ..llm.tools import ToolHandler
    if _catalogue_id is None or _store is None:
        raise HTTPException(404, "No catalogue bound")
    handler = ToolHandler(
        _store,
        (_root_path or Path(".")) / ".sutra" / "resources",
        _catalogue_id,
    )
    text, action = handler.dispatch(req.name, req.args)
    return {"text": text, "action": action}


@router.post("/chat")
def chat(req: ChatRequest):
    """Stream an LLM response as server-sent events."""
    from ..llm.config import LLMConfig
    from ..llm.agent import stream_chat

    config = LLMConfig.load(_root_path)
    resource_root = _root_path / ".sutra" / "resources"

    # Inject rich page context into last user message using UUIDs
    messages = [m.model_dump() for m in req.messages]
    ctx_parts = []
    if req.sweep_uuid and _store is not None:
        sw = _store.get_sweep_by_uuid(req.sweep_uuid)
        if sw:
            runs = _store.list_runs(sw.id)
            n_done = sum(1 for r in runs if r.status.value in ("completed", "harvested"))
            params = list(sw.parameter_schema.keys()) if sw.parameter_schema else []
            obs = [o.name for o in _store.list_observables(sw.id)]
            ctx_parts.append(
                f"Current page: sweep '{sw.name}' (sweep_uuid={sw.uuid}), "
                f"{n_done}/{len(runs)} completed runs, "
                f"params={params}, observables={obs}"
            )
        else:
            ctx_parts.append(f"Current sweep_uuid: {req.sweep_uuid}")
    if req.run_uuid and _store is not None:
        run = _store.get_run_by_uuid(req.run_uuid)
        if run:
            sw = _store.get_sweep(run.sweep_id)
            ctx_parts.append(
                f"Current page: run {run.uuid} (status={run.status.value}, "
                f"sweep='{sw.name if sw else run.sweep_id}', "
                f"params={run.parameters})"
            )
        else:
            ctx_parts.append(f"Current run_uuid: {req.run_uuid}")

    if ctx_parts and messages and messages[-1]["role"] == "user":
        ctx = "; ".join(ctx_parts)
        last = messages[-1]
        messages[-1] = {**last, "content": f"[Context: {ctx}]\n{last['content']}"}

    def generator():
        yield from stream_chat(messages, _store, resource_root, _catalogue_id, config)

    return StreamingResponse(generator(), media_type="text/event-stream")


@router.get("/events")
async def sse_events():
    """Server-sent events stream for real-time run updates."""

    async def generator():
        q = _event_bus.subscribe()
        try:
            while True:
                try:
                    event: RunEvent = await asyncio.wait_for(q.get(), timeout=30.0)
                    payload = json.dumps(
                        {
                            "type": event.event_type,
                            "sweep_id": event.sweep_id,
                            "run_id": event.run_id,
                            "data": event.data,
                        }
                    )
                    yield f"data: {payload}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            _event_bus.unsubscribe(q)

    return StreamingResponse(generator(), media_type="text/event-stream")
