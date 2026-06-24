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
            if (obs.dtype.value if hasattr(obs.dtype, "value") else obs.dtype) != "scalar":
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


@router.get("/runs/{run_uuid}/detail")
def run_detail(run_uuid: str):
    """One-shot payload for the Run Detail page."""
    from ..core.models import ArtifactKind

    run = _resolve_run(run_uuid)
    sweep = _store.get_sweep(run.sweep_id)
    observables = _store.list_observables(run.sweep_id)
    obs_by_id = {o.id: o for o in observables}
    studies = _store.list_studies_for_sweep(run.sweep_id) if sweep else []

    # Prev/next within the sweep — ordered by id (creation order). Provides
    # the data needed for "step through runs" navigation in the breadcrumb.
    sweep_runs = _store.list_runs(run.sweep_id)
    sorted_runs = sorted(sweep_runs, key=lambda r: r.id)
    run_index = next((i for i, r in enumerate(sorted_runs) if r.id == run.id), -1)
    prev_run = sorted_runs[run_index - 1] if run_index > 0 else None
    next_run = sorted_runs[run_index + 1] if 0 <= run_index < len(sorted_runs) - 1 else None
    nav = {
        "prev_id":   prev_run.id if prev_run else None,
        "prev_uuid": prev_run.uuid if prev_run else None,
        "next_id":   next_run.id if next_run else None,
        "next_uuid": next_run.uuid if next_run else None,
        "index":     run_index,
        "total":     len(sorted_runs),
    }

    values = _store.list_values_for_run(run.id)
    value_payload = []
    for v in values:
        obs = obs_by_id.get(v.observable_id)
        if obs is None:
            continue
        # For image_set values, include the linked frame resources
        members = None
        if obs.dtype.value == "image_set":
            ms = _store.list_image_set_members(v.id)
            members = [
                {"index": m.index, "resource_id": m.resource_id, "label": m.label}
                for m in ms
            ]
        value_payload.append({
            "observable_name": obs.name,
            "observable_uuid": obs.uuid,
            "dtype": obs.dtype.value,
            "unit": obs.unit,
            "stage": obs.stage,
            "scalar_value": v.scalar_value,
            "array_key": v.array_key,
            "resource_id": v.resource_id,
            "image_set_members": members,
            "is_stale": v.is_stale,
            "recorded_at": v.recorded_at,
            "value_uuid": v.uuid,
        })

    resources = _store.list_resources_for_run(run.id)
    lineage_up = _store.list_incoming_edges(ArtifactKind.run, run.id)
    lineage_down = _store.list_outgoing_edges(ArtifactKind.run, run.id)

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


@router.get("/runs/{run_id}/values")
def list_run_values(run_id: int):
    return _store.list_values_for_run(run_id)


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
        "dtype": obs.dtype.value if hasattr(obs.dtype, "value") else obs.dtype,
        "shape": list(arr.shape),
        "unit": obs.unit,
        "data": arr.tolist(),
    }


@router.get("/runs/{run_uuid}/resources")
def list_run_resources(run_uuid: str):
    return _store.list_resources_for_run(_resolve_run(run_uuid).id)


@router.get("/runs/{run_uuid}/visuals")
def list_run_visuals(run_uuid: str):
    """Return structured data for all image/video observables on this run."""
    pairs = _store.list_visual_values_for_run(_resolve_run(run_uuid).id)
    result = []
    for val, obs in pairs:
        res = _store.get_resource(val.resource_id) if val.resource_id else None
        result.append({
            "observable": obs.name,
            "dtype": obs.dtype.value if hasattr(obs.dtype, "value") else obs.dtype,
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
            "dtype": obs.dtype.value if hasattr(obs.dtype, "value") else obs.dtype,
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
    dtype = obs_row.dtype.value if obs_row and hasattr(obs_row.dtype, "value") else "image"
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
                {"index": m.index, "resource_id": m.resource_id, "label": m.label}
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


@router.get("/resources/{resource_id}/download")
def download_resource(resource_id: int, inline: bool = False):
    """Serve a resource file.

    inline=true tells the browser to render the file in place (used for
    opening logs in a new tab); default is attachment which forces download.
    """
    res = _store.get_resource(resource_id)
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
    return FileResponse(
        str(file_path),
        filename=res.name,
        media_type=media_type,
        content_disposition_type="inline" if inline else "attachment",
    )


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

    return {
        "kind": kind,
        "id": artifact_id,
        "uuid": uuid,
        "direction": direction,
        "edges": _store.lineage(
            ArtifactKind(kind), artifact_id,
            direction=direction, max_depth=max_depth,
        ),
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
            _catalogue_id, req.name,
            json.loads(plot.config_json) if plot.config_json else {},
            bookmarked=plot.bookmarked,
            db_id=plot.uuid,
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
