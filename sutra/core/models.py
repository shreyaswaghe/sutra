from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from uuid import uuid4


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid(prefix: str) -> str:
    return f"{prefix}-{uuid4()}"


def _new_catalogue_uuid() -> str:
    return _new_uuid("cat")


def _new_sweep_uuid() -> str:
    return _new_uuid("sweep")


def _new_run_uuid() -> str:
    return _new_uuid("run")


def _new_resource_uuid() -> str:
    return _new_uuid("resource")


def _new_observable_uuid() -> str:
    return _new_uuid("obs")


def _new_obs_value_uuid() -> str:
    return _new_uuid("obsval")


def _new_named_plot_uuid() -> str:
    return _new_uuid("nplot")


def _new_image_set_member_uuid() -> str:
    return _new_uuid("ism")


def _new_artifact_edge_uuid() -> str:
    return _new_uuid("edge")


def _new_study_uuid() -> str:
    return _new_uuid("study")


def _new_chat_session_uuid() -> str:
    return _new_uuid("chat")


from sqlalchemy import JSON, Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel


class RunStatus(str, Enum):
    pending = "pending"      # planned, not yet submitted
    submitted = "submitted"  # dispatched to batch system, waiting to start
    running = "running"      # job is executing
    completed = "completed"  # execution done, output files attached
    harvested = "harvested"  # observables extracted from output files
    failed = "failed"


class ObservableDtype(str, Enum):
    scalar = "scalar"
    array_1d = "array_1d"
    array_2d = "array_2d"
    array_3d = "array_3d"
    image = "image"
    image_set = "image_set"
    video = "video"


class ArtifactKind(str, Enum):
    run = "run"
    resource = "resource"
    observable_value = "observable_value"
    named_plot = "named_plot"


# Edge relation labels. Free-form strings so future relations don't require a
# schema change, but the canonical set is enumerated here for reference.
EDGE_PRODUCED       = "produced"          # run → resource (run wrote this file)
EDGE_CONSUMED       = "consumed"          # resource → run (run read this file)
EDGE_DERIVED_FROM   = "derived_from"      # resource → resource (mesh from geometry, etc.)
EDGE_EXTRACTED_FROM = "extracted_from"    # resource → observable_value (harvested)
EDGE_CONTINUED_FROM = "continued_from"    # run → run (restart / continuation)
EDGE_PLOTTED_FROM   = "plotted_from"      # (run|observable_value) → named_plot


class Catalogue(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_catalogue_uuid, index=True)
    name: str = Field(index=True)
    description: str | None = None
    root_path: str = Field(unique=True)
    created_at: datetime = Field(default_factory=_utcnow)


class Sweep(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_sweep_uuid, index=True)
    catalogue_id: int = Field(foreign_key="catalogue.id", index=True)
    name: str = Field(index=True)
    description: str | None = None
    parameter_schema: dict = Field(default_factory=dict, sa_column=Column(JSON))
    # {name: str} — per-parameter free-text description. Surfaces as a hover
    # tooltip on the runs-table column header + flows into LLM search.
    parameter_descriptions: dict = Field(default_factory=dict, sa_column=Column(JSON))
    tags: dict = Field(default_factory=dict, sa_column=Column(JSON))
    # list of {"name": str, "expr": str} — user-defined derived variables
    user_vars: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class Observable(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_observable_uuid, index=True)
    catalogue_id: int = Field(foreign_key="catalogue.id", index=True)
    # NULL → catalogue-scoped (sweeps subscribe via SweepObservable).
    # Non-null → sweep-local (legacy and one-off observables).
    sweep_id: int | None = Field(default=None, foreign_key="sweep.id", index=True)
    name: str
    stage: str = "result"
    dtype: ObservableDtype = Field(default=ObservableDtype.scalar)
    unit: str | None = None
    description: str | None = None
    version: int = Field(default=1, index=True)

    __table_args__ = (
        UniqueConstraint(
            "catalogue_id", "sweep_id", "name", "version",
            name="uq_observable_identity",
        ),
    )


class SweepObservable(SQLModel, table=True):
    __tablename__ = "sweep_observable"
    sweep_id: int = Field(foreign_key="sweep.id", primary_key=True)
    observable_id: int = Field(foreign_key="observable.id", primary_key=True)
    required: bool = Field(default=False)


class Run(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_run_uuid, index=True)
    sweep_id: int = Field(foreign_key="sweep.id", index=True)
    parameters: dict = Field(default_factory=dict, sa_column=Column(JSON))
    status: RunStatus = Field(default=RunStatus.pending)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    tags: dict = Field(default_factory=dict, sa_column=Column(JSON))
    notes: str | None = None
    bookmarked: bool = Field(default=False)
    provenance: dict | None = Field(default=None, sa_column=Column(JSON))
    is_stale: bool = Field(default=False)


class ObservableValue(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_obs_value_uuid, index=True)
    run_id: int = Field(foreign_key="run.id", index=True)
    observable_id: int = Field(foreign_key="observable.id", index=True)
    scalar_value: float | None = None
    array_key: str | None = None
    resource_id: int | None = Field(default=None, foreign_key="resource.id")
    recorded_at: datetime = Field(default_factory=_utcnow)
    is_stale: bool = Field(default=False)


class NamedPlot(SQLModel, table=True):
    __tablename__ = "named_plot"
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_named_plot_uuid, index=True)
    catalogue_id: int = Field(foreign_key="catalogue.id", index=True)
    name: str
    config_json: str  # axes, plot type, filters — no data source here
    bookmarked: bool = Field(default=False)
    is_stale: bool = Field(default=False)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ImageSetMember(SQLModel, table=True):
    __tablename__ = "image_set_member"
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_image_set_member_uuid, index=True)
    obs_value_id: int = Field(foreign_key="observablevalue.id", index=True)
    index: int
    resource_id: int = Field(foreign_key="resource.id")
    label: str | None = None


class Resource(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_resource_uuid, index=True)
    run_id: int | None = Field(default=None, foreign_key="run.id", index=True)
    name: str
    resource_type: str
    file_hash: str = Field(index=True)
    rel_path: str
    file_size: int
    mime_type: str | None = None
    metadata_: dict = Field(default_factory=dict, sa_column=Column(JSON, name="metadata"))
    created_at: datetime = Field(default_factory=_utcnow)
    # stored=True  → file lives in the content-addressed resource store (copied in)
    # stored=False → file is a reference to an external path (abs_path holds the location)
    stored: bool = Field(default=True)
    abs_path: str | None = None


class ArtifactEdge(SQLModel, table=True):
    __tablename__ = "artifact_edge"
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_artifact_edge_uuid, index=True)
    parent_kind: ArtifactKind
    parent_id: int
    child_kind: ArtifactKind
    child_id: int
    relation: str
    role: str | None = None
    name: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)

    __table_args__ = (
        Index("ix_artifact_edge_parent", "parent_kind", "parent_id"),
        Index("ix_artifact_edge_child", "child_kind", "child_id"),
        UniqueConstraint(
            "parent_kind", "parent_id", "child_kind", "child_id", "relation",
            name="uq_artifact_edge",
        ),
    )


class Study(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_study_uuid, index=True)
    catalogue_id: int = Field(foreign_key="catalogue.id", index=True)
    name: str = Field(index=True)
    description: str | None = None
    tags: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class SweepStudy(SQLModel, table=True):
    __tablename__ = "sweep_study"
    study_id: int = Field(foreign_key="study.id", primary_key=True)
    sweep_id: int = Field(foreign_key="sweep.id", primary_key=True)
    sort_order: int = Field(default=0)
    added_at: datetime = Field(default_factory=_utcnow)


class ChatSession(SQLModel, table=True):
    """A saved LLM-chat session. The 'scratch' live conversation lives in
    localStorage in the browser; users explicitly save sessions here to
    bookmark them. messages_json stores the full transcript shape the
    frontend uses, including ToolEffect cards."""
    __tablename__ = "chat_session"
    id: int | None = Field(default=None, primary_key=True)
    uuid: str = Field(default_factory=_new_chat_session_uuid, index=True)
    catalogue_id: int = Field(foreign_key="catalogue.id", index=True)
    name: str
    messages_json: str
    pinned: bool = Field(default=False)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
