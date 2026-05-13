from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlmodel import Session, SQLModel, col, create_engine, select

import json as _json

from .models import _utcnow as _utcnow  # type: ignore[attr-defined]

from .models import (
    ArtifactEdge,
    ArtifactKind,
    Catalogue,
    EDGE_EXTRACTED_FROM,
    EDGE_PRODUCED,
    ImageSetMember,
    NamedPlot,
    Observable,
    ObservableDtype,
    ObservableValue,
    PlotCard,
    PlotRef,
    Resource,
    Run,
    RunStatus,
    Study,
    Sweep,
    SweepObservable,
    SweepStudy,
)


class Store:
    def __init__(self, db_path: Path) -> None:
        self.engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        # WAL mode allows concurrent readers + one writer — safe under parallel job execution
        with self.engine.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA synchronous=NORMAL"))
        SQLModel.metadata.create_all(self.engine)
        # Forward migrations: add columns that may be absent in older DBs
        with self.engine.begin() as conn:
            for ddl in [
                "ALTER TABLE resource ADD COLUMN stored BOOLEAN NOT NULL DEFAULT 1",
                "ALTER TABLE resource ADD COLUMN abs_path TEXT",
                "ALTER TABLE run ADD COLUMN notes TEXT",
                "ALTER TABLE run ADD COLUMN provenance JSON",
                "ALTER TABLE run ADD COLUMN uuid TEXT",
                "ALTER TABLE resource ADD COLUMN uuid TEXT",
                "ALTER TABLE sweep ADD COLUMN uuid TEXT",
                "ALTER TABLE run ADD COLUMN bookmarked BOOLEAN DEFAULT 0",
                "ALTER TABLE catalogue ADD COLUMN uuid TEXT",
                "ALTER TABLE observable ADD COLUMN uuid TEXT",
                "ALTER TABLE observablevalue ADD COLUMN uuid TEXT",
                "ALTER TABLE plot_card ADD COLUMN uuid TEXT",
                "ALTER TABLE observablevalue ADD COLUMN resource_id INTEGER REFERENCES resource(id)",
                "ALTER TABLE plot_card ADD COLUMN is_template BOOLEAN NOT NULL DEFAULT 0",
                "ALTER TABLE plot_card ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE sweep ADD COLUMN user_vars JSON NOT NULL DEFAULT '[]'",
                "ALTER TABLE run ADD COLUMN is_stale BOOLEAN NOT NULL DEFAULT 0",
                "ALTER TABLE observablevalue ADD COLUMN is_stale BOOLEAN NOT NULL DEFAULT 0",
                "ALTER TABLE named_plot ADD COLUMN is_stale BOOLEAN NOT NULL DEFAULT 0",
            ]:
                try:
                    conn.execute(text(ddl))
                except Exception:
                    pass
        # Backfill UUIDs for rows created before this migration
        with self.engine.begin() as conn:
            for table, prefix in (
                ("run", "run"), ("resource", "resource"), ("sweep", "sweep"),
                ("catalogue", "cat"), ("observable", "obs"),
                ("observablevalue", "obsval"), ("plot_card", "pc"),
            ):
                rows = conn.execute(
                    text(f"SELECT id FROM {table} WHERE uuid IS NULL")
                ).fetchall()
                for (row_id,) in rows:
                    conn.execute(
                        text(f"UPDATE {table} SET uuid = :uuid WHERE id = :id"),
                        {"uuid": f"{prefix}-{uuid4()}", "id": row_id},
                    )
        # Backfill artifact_edge rows from pre-lineage data. Idempotent via the
        # unique constraint on (parent_kind, parent_id, child_kind, child_id, relation).
        self._backfill_lineage_edges()
        # Phase 1: catalogue-scoped observables. Rebuild observable table to make
        # sweep_id nullable, add catalogue_id + version, and a uniqueness constraint.
        self._migrate_observable_table()

    def _migrate_observable_table(self) -> None:
        """Rebuild observable table for catalogue-scoped observables.

        Adds catalogue_id (NOT NULL), makes sweep_id nullable, adds version
        (default 1), adds UNIQUE(catalogue_id, sweep_id, name, version).
        No-op if the table is already at the new schema or has just been freshly
        created by SQLModel.metadata.create_all (in which case it already has
        catalogue_id and version).
        """
        with self.engine.begin() as conn:
            cols = {
                row[1] for row in conn.execute(text("PRAGMA table_info(observable)")).fetchall()
            }
            if not cols:
                return  # No observable table yet (shouldn't happen; create_all runs first)
            if "catalogue_id" in cols and "version" in cols:
                return  # Already on the new schema

            conn.execute(text("PRAGMA foreign_keys = OFF"))
            conn.execute(text("""
                CREATE TABLE observable_new (
                    id INTEGER PRIMARY KEY,
                    uuid TEXT,
                    catalogue_id INTEGER NOT NULL REFERENCES catalogue(id),
                    sweep_id INTEGER REFERENCES sweep(id),
                    name TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'result',
                    dtype TEXT NOT NULL,
                    unit TEXT,
                    description TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(catalogue_id, sweep_id, name, version)
                )
            """))
            conn.execute(text("""
                INSERT INTO observable_new (id, uuid, catalogue_id, sweep_id, name, stage, dtype, unit, description, version)
                SELECT o.id, o.uuid, s.catalogue_id, o.sweep_id, o.name, o.stage, o.dtype, o.unit, o.description, 1
                FROM observable o
                JOIN sweep s ON s.id = o.sweep_id
            """))
            conn.execute(text("DROP TABLE observable"))
            conn.execute(text("ALTER TABLE observable_new RENAME TO observable"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_observable_uuid ON observable(uuid)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_observable_catalogue_id ON observable(catalogue_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_observable_sweep_id ON observable(sweep_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_observable_version ON observable(version)"))
            conn.execute(text("PRAGMA foreign_keys = ON"))

    def _backfill_lineage_edges(self) -> None:
        with self.engine.begin() as conn:
            # produced: run → resource (every Resource with a producing run_id)
            conn.execute(text(
                """
                INSERT OR IGNORE INTO artifact_edge
                    (uuid, parent_kind, parent_id, child_kind, child_id, relation, name, role, created_at)
                SELECT
                    'edge-' || lower(hex(randomblob(16))),
                    'run', r.run_id, 'resource', r.id, :rel, r.name, NULL, CURRENT_TIMESTAMP
                FROM resource r
                WHERE r.run_id IS NOT NULL
                """
            ), {"rel": EDGE_PRODUCED})
            # extracted_from: resource → observable_value (every ObservableValue with a backing resource)
            conn.execute(text(
                """
                INSERT OR IGNORE INTO artifact_edge
                    (uuid, parent_kind, parent_id, child_kind, child_id, relation, name, role, created_at)
                SELECT
                    'edge-' || lower(hex(randomblob(16))),
                    'resource', ov.resource_id, 'observable_value', ov.id, :rel, NULL, NULL, CURRENT_TIMESTAMP
                FROM observablevalue ov
                WHERE ov.resource_id IS NOT NULL
                """
            ), {"rel": EDGE_EXTRACTED_FROM})

    def session(self) -> Session:
        return Session(self.engine)

    # ── Catalogue ──────────────────────────────────────────────────────────

    def create_catalogue(self, name: str, description: str | None, root_path: str) -> Catalogue:
        cat = Catalogue(name=name, description=description, root_path=root_path)
        with self.session() as s:
            s.add(cat)
            s.commit()
            s.refresh(cat)
            return _detach(cat)

    def get_catalogue(self, catalogue_id: int) -> Catalogue | None:
        with self.session() as s:
            row = s.get(Catalogue, catalogue_id)
            return _detach(row) if row else None

    def get_catalogue_by_path(self, root_path: str) -> Catalogue | None:
        with self.session() as s:
            row = s.exec(select(Catalogue).where(Catalogue.root_path == root_path)).first()
            return _detach(row) if row else None

    def list_catalogues(self) -> list[Catalogue]:
        with self.session() as s:
            return [_detach(r) for r in s.exec(select(Catalogue))]

    # ── Sweep ──────────────────────────────────────────────────────────────

    def create_sweep(
        self,
        catalogue_id: int,
        name: str,
        description: str | None,
        parameter_schema: dict,
        tags: dict,
    ) -> Sweep:
        sweep = Sweep(
            catalogue_id=catalogue_id,
            name=name,
            description=description,
            parameter_schema=parameter_schema,
            tags=tags,
        )
        with self.session() as s:
            s.add(sweep)
            s.commit()
            s.refresh(sweep)
            return _detach(sweep)

    def update_sweep_description(self, sweep_id: int, description: str) -> None:
        with self.session() as s:
            row = s.get(Sweep, sweep_id)
            if row:
                row.description = description
                s.add(row)
                s.commit()

    def get_sweep(self, sweep_id: int) -> Sweep | None:
        with self.session() as s:
            row = s.get(Sweep, sweep_id)
            return _detach(row) if row else None

    def get_sweep_by_uuid(self, sweep_uuid: str) -> Sweep | None:
        with self.session() as s:
            row = s.exec(select(Sweep).where(Sweep.uuid == sweep_uuid)).first()
            return _detach(row) if row else None

    def list_sweeps(self, catalogue_id: int) -> list[Sweep]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Sweep).where(Sweep.catalogue_id == catalogue_id).order_by(Sweep.id)
                )
            ]

    def get_user_vars(self, sweep_id: int) -> list[dict]:
        """Return [{name, expr}, ...] for this sweep's derived variables."""
        sweep = self.get_sweep(sweep_id)
        return list(sweep.user_vars or []) if sweep else []

    def set_user_vars(self, sweep_id: int, user_vars: list[dict]) -> None:
        """Persist [{name, expr}, ...] for this sweep."""
        with self.session() as s:
            sweep = s.exec(select(Sweep).where(Sweep.id == sweep_id)).first()
            if sweep:
                sweep.user_vars = user_vars
                s.add(sweep)
                s.commit()

    # ── Observable ────────────────────────────────────────────────────────

    def create_observable(
        self,
        catalogue_id: int,
        name: str,
        stage: str,
        dtype: str,
        unit: str | None,
        description: str | None,
        sweep_id: int | None = None,
        version: int = 1,
    ) -> Observable:
        """Create an observable. sweep_id=None → catalogue-scoped (shared across sweeps).
        sweep_id set → sweep-local (this sweep only)."""
        obs = Observable(
            catalogue_id=catalogue_id,
            sweep_id=sweep_id,
            name=name,
            stage=stage,
            dtype=ObservableDtype(dtype),
            unit=unit,
            description=description,
            version=version,
        )
        with self.session() as s:
            s.add(obs)
            s.commit()
            s.refresh(obs)
            return _detach(obs)

    def list_observables(self, sweep_id: int) -> list[Observable]:
        """Observables visible to a sweep: its own sweep-local plus any catalogue-scoped
        observables it has subscribed to via SweepObservable."""
        with self.session() as s:
            local = list(s.exec(
                select(Observable).where(Observable.sweep_id == sweep_id).order_by(Observable.id)
            ))
            subscribed = list(s.exec(
                select(Observable)
                .join(SweepObservable, SweepObservable.observable_id == Observable.id)
                .where(SweepObservable.sweep_id == sweep_id)
                .order_by(Observable.id)
            ))
            seen: set[int] = set()
            out: list[Observable] = []
            for row in local + subscribed:
                if row.id in seen:
                    continue
                seen.add(row.id)
                out.append(_detach(row))
            return out

    def list_catalogue_observables(self, catalogue_id: int) -> list[Observable]:
        """All catalogue-scoped observables (sweep_id IS NULL) in this catalogue."""
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Observable)
                    .where(
                        Observable.catalogue_id == catalogue_id,
                        col(Observable.sweep_id).is_(None),
                    )
                    .order_by(Observable.id)
                )
            ]

    def get_catalogue_observable(
        self, catalogue_id: int, name: str, version: int | None = None,
    ) -> Observable | None:
        """Catalogue-scoped lookup; latest version if not specified."""
        with self.session() as s:
            q = select(Observable).where(
                Observable.catalogue_id == catalogue_id,
                col(Observable.sweep_id).is_(None),
                Observable.name == name,
            )
            if version is None:
                q = q.order_by(col(Observable.version).desc())
            else:
                q = q.where(Observable.version == version)
            row = s.exec(q).first()
            return _detach(row) if row else None

    def get_observable_by_name(
        self, sweep_id: int, name: str, version: int | None = None,
    ) -> Observable | None:
        """Resolve an observable name visible to a sweep.

        Lookup order:
          1. Sweep-local row with this name (sweep_id matches).
          2. Catalogue-scoped row with this name in the same catalogue, when the
             sweep has subscribed to *any* version of this name. Subscription
             grants access to all versions of the name.

        version=None picks the latest; an integer picks that specific version.
        """
        with self.session() as s:
            sweep = s.get(Sweep, sweep_id)
            if sweep is None:
                return None

            local_q = select(Observable).where(
                Observable.sweep_id == sweep_id, Observable.name == name,
            )
            if version is None:
                local_q = local_q.order_by(col(Observable.version).desc())
            else:
                local_q = local_q.where(Observable.version == version)
            local = s.exec(local_q).first()
            if local is not None:
                return _detach(local)

            # Check if this sweep is subscribed to any version of this name.
            subscribed = s.exec(
                select(Observable.id)
                .join(SweepObservable, SweepObservable.observable_id == Observable.id)
                .where(
                    SweepObservable.sweep_id == sweep_id,
                    Observable.name == name,
                    Observable.catalogue_id == sweep.catalogue_id,
                )
                .limit(1)
            ).first()
            if subscribed is None:
                return None

            cat_q = select(Observable).where(
                Observable.catalogue_id == sweep.catalogue_id,
                col(Observable.sweep_id).is_(None),
                Observable.name == name,
            )
            if version is None:
                cat_q = cat_q.order_by(col(Observable.version).desc())
            else:
                cat_q = cat_q.where(Observable.version == version)
            row = s.exec(cat_q).first()
            return _detach(row) if row else None

    def subscribe_sweep_to_observable(
        self, sweep_id: int, observable_id: int, required: bool = False,
    ) -> None:
        """Idempotent. Subscribes a sweep to a catalogue-scoped observable."""
        with self.session() as s:
            existing = s.exec(
                select(SweepObservable).where(
                    SweepObservable.sweep_id == sweep_id,
                    SweepObservable.observable_id == observable_id,
                )
            ).first()
            if existing is not None:
                if existing.required != required and required:
                    existing.required = True
                    s.add(existing)
                    s.commit()
                return
            s.add(SweepObservable(
                sweep_id=sweep_id, observable_id=observable_id, required=required,
            ))
            s.commit()

    # ── Run ────────────────────────────────────────────────────────────────

    def create_run(self, sweep_id: int, parameters: dict, tags: dict) -> Run:
        run = Run(sweep_id=sweep_id, parameters=parameters, tags=tags)
        with self.session() as s:
            s.add(run)
            s.commit()
            s.refresh(run)
            return _detach(run)

    def get_run(self, run_id: int) -> Run | None:
        with self.session() as s:
            row = s.get(Run, run_id)
            return _detach(row) if row else None

    def get_run_by_uuid(self, run_uuid: str) -> Run | None:
        with self.session() as s:
            row = s.exec(select(Run).where(Run.uuid == run_uuid)).first()
            return _detach(row) if row else None

    def list_runs(self, sweep_id: int) -> list[Run]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Run).where(Run.sweep_id == sweep_id).order_by(Run.id)
                )
            ]

    def update_run_status(
        self,
        run_id: int,
        status: RunStatus,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        with self.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            run.status = status
            if started_at is not None:
                run.started_at = started_at
            if completed_at is not None:
                run.completed_at = completed_at
            s.add(run)
            s.commit()

    def update_run_notes(self, run_id: int, notes: str) -> None:
        with self.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            run.notes = notes or None
            s.add(run)
            s.commit()

    def update_run_provenance(self, run_id: int, provenance: dict) -> None:
        with self.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            run.provenance = provenance
            s.add(run)
            s.commit()

    def toggle_run_bookmark(self, run_id: int) -> bool:
        with self.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            run.bookmarked = not bool(run.bookmarked)
            new_val = run.bookmarked
            s.add(run)
            s.commit()
        return new_val

    def update_run_tags(self, run_id: int, tags: dict) -> None:
        with self.session() as s:
            run = s.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            run.tags = tags
            s.add(run)
            s.commit()

    def list_runs_by_status(self, sweep_id: int, *statuses: RunStatus) -> list[Run]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Run)
                    .where(Run.sweep_id == sweep_id, col(Run.status).in_(list(statuses)))
                    .order_by(Run.id)
                )
            ]

    # ── ObservableValue ───────────────────────────────────────────────────

    def record_value(
        self,
        run_id: int,
        observable_id: int,
        scalar_value: float | None,
        array_key: str | None,
        resource_id: int | None = None,
    ) -> ObservableValue:
        val = ObservableValue(
            run_id=run_id,
            observable_id=observable_id,
            scalar_value=scalar_value,
            array_key=array_key,
            resource_id=resource_id,
        )
        with self.session() as s:
            s.add(val)
            s.commit()
            s.refresh(val)
            val = _detach(val)
        if resource_id is not None:
            self.add_edge(
                ArtifactKind.resource, resource_id,
                ArtifactKind.observable_value, val.id,
                EDGE_EXTRACTED_FROM,
            )
        return val

    def list_values_for_run(self, run_id: int) -> list[ObservableValue]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(ObservableValue)
                    .where(ObservableValue.run_id == run_id)
                    .order_by(ObservableValue.id)
                )
            ]

    def create_image_set_members(
        self,
        obs_value_id: int,
        members: list[tuple[int, str | None]],
    ) -> None:
        """Store image set frame links. members is [(resource_id, label), ...]."""
        with self.session() as s:
            for i, (resource_id, label) in enumerate(members):
                s.add(ImageSetMember(
                    obs_value_id=obs_value_id, index=i,
                    resource_id=resource_id, label=label,
                ))
            s.commit()

    def list_image_set_members(self, obs_value_id: int) -> list[ImageSetMember]:
        with self.session() as s:
            return [
                _detach(r) for r in s.exec(
                    select(ImageSetMember)
                    .where(ImageSetMember.obs_value_id == obs_value_id)
                    .order_by(ImageSetMember.index)
                ).all()
            ]

    def list_visual_values_for_run(self, run_id: int) -> list[tuple[ObservableValue, Observable]]:
        """Return (ObservableValue, Observable) pairs for image/video dtypes."""
        visual_dtypes = (ObservableDtype.image, ObservableDtype.video)
        with self.session() as s:
            rows = s.exec(
                select(ObservableValue, Observable)
                .join(Observable, col(ObservableValue.observable_id) == col(Observable.id))
                .where(
                    ObservableValue.run_id == run_id,
                    col(Observable.dtype).in_(list(visual_dtypes)),
                )
                .order_by(ObservableValue.id)
            ).all()
            return [(_detach(v), _detach(o)) for v, o in rows]

    def list_visual_values_for_sweep(
        self, sweep_id: int, observable_name: str
    ) -> list[tuple[ObservableValue, Run]]:
        """Return (ObservableValue, Run) for every run in sweep that has this visual observable."""
        with self.session() as s:
            obs = s.exec(
                select(Observable).where(
                    Observable.sweep_id == sweep_id,
                    Observable.name == observable_name,
                )
            ).first()
            if obs is None:
                return []
            rows = s.exec(
                select(ObservableValue, Run)
                .join(Run, col(ObservableValue.run_id) == col(Run.id))
                .where(
                    ObservableValue.observable_id == obs.id,
                    col(ObservableValue.run_id).in_(
                        select(Run.id).where(Run.sweep_id == sweep_id)
                    ),
                )
                .order_by(Run.id)
            ).all()
            return [(_detach(v), _detach(r)) for v, r in rows]

    def list_scalar_values_for_sweep(self, sweep_id: int) -> list[dict[str, Any]]:
        """Returns one row per run with parameters + scalar observable values."""
        with self.session() as s:
            runs = list(
                s.exec(select(Run).where(Run.sweep_id == sweep_id).order_by(Run.id))
            )
            if not runs:
                return []

            run_ids = [r.id for r in runs]

            value_rows = list(
                s.exec(
                    select(ObservableValue, Observable)
                    .join(Observable, col(ObservableValue.observable_id) == col(Observable.id))
                    .where(
                        col(ObservableValue.run_id).in_(run_ids),
                        col(ObservableValue.scalar_value).isnot(None),
                    )
                )
            )

            by_run: dict[int, dict[str, float]] = {r.id: {} for r in runs}
            for val, obs in value_rows:
                by_run[val.run_id][obs.name] = val.scalar_value  # type: ignore[index]

            return [
                {
                    "run_uuid": run.uuid,
                    "_run_id":  run.id,   # internal — for HDF5 path lookup only, never shown in UI
                    "status":   run.status.value,
                    **run.parameters,
                    **by_run[run.id],
                }
                for run in runs
            ]

    # ── Resource ──────────────────────────────────────────────────────────

    def create_resource(
        self,
        run_id: int | None,
        name: str,
        resource_type: str,
        file_hash: str,
        rel_path: str,
        file_size: int,
        mime_type: str | None,
        metadata: dict,
        stored: bool = True,
        abs_path: str | None = None,
        derived_from: list[int] | None = None,
    ) -> Resource:
        res = Resource(
            run_id=run_id,
            name=name,
            resource_type=resource_type,
            file_hash=file_hash,
            rel_path=rel_path,
            file_size=file_size,
            mime_type=mime_type,
            metadata_=metadata,
            stored=stored,
            abs_path=abs_path,
        )
        with self.session() as s:
            s.add(res)
            s.commit()
            s.refresh(res)
            res = _detach(res)
        if run_id is not None:
            self.add_edge(
                ArtifactKind.run, run_id,
                ArtifactKind.resource, res.id,
                EDGE_PRODUCED, name=name,
            )
        for parent_resource_id in (derived_from or []):
            self.add_edge(
                ArtifactKind.resource, parent_resource_id,
                ArtifactKind.resource, res.id,
                "derived_from",
            )
        return res

    def get_resource_by_hash(self, file_hash: str) -> Resource | None:
        with self.session() as s:
            row = s.exec(select(Resource).where(Resource.file_hash == file_hash)).first()
            return _detach(row) if row else None

    def get_resource_by_uuid(self, resource_uuid: str) -> Resource | None:
        with self.session() as s:
            row = s.exec(select(Resource).where(Resource.uuid == resource_uuid)).first()
            return _detach(row) if row else None

    def get_by_uuid(self, uid: str) -> Run | Sweep | Resource | None:
        """Look up any object by its prefixed UUID (e.g. 'run-...', 'sweep-...', 'resource-...')."""
        if uid.startswith("run-"):
            return self.get_run_by_uuid(uid)
        if uid.startswith("sweep-"):
            return self.get_sweep_by_uuid(uid)
        if uid.startswith("resource-"):
            return self.get_resource_by_uuid(uid)
        raise ValueError(f"UUID '{uid}' has no recognized prefix (run-, sweep-, resource-)")

    def list_resources_for_run(self, run_id: int) -> list[Resource]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Resource).where(Resource.run_id == run_id).order_by(Resource.id)
                )
            ]

    def list_resources_for_sweep(self, sweep_id: int) -> dict[int, list[Resource]]:
        """Return {run_id: [resources]} for every run in a sweep — one query."""
        with self.session() as s:
            run_ids_sq = select(Run.id).where(Run.sweep_id == sweep_id)
            rows = list(
                s.exec(
                    select(Resource)
                    .where(col(Resource.run_id).in_(run_ids_sq))
                    .order_by(Resource.run_id, Resource.id)
                )
            )
            result: dict[int, list[Resource]] = {}
            for r in rows:
                result.setdefault(r.run_id, []).append(_detach(r))
            return result

    def get_resource(self, resource_id: int) -> Resource | None:
        with self.session() as s:
            row = s.get(Resource, resource_id)
            return _detach(row) if row else None

    def list_run_ids_for_hash(self, file_hash: str) -> list[int]:
        with self.session() as s:
            rows = s.exec(select(Resource).where(Resource.file_hash == file_hash)).all()
            return [r.run_id for r in rows if r.run_id is not None]

    def update_resource_file(
        self, resource_id: int, *,
        file_hash: str, rel_path: str, file_size: int,
        stored: bool = True, abs_path: str | None = None,
    ) -> Resource | None:
        """Replace the file backing a resource. Identity (id, name, type) is preserved."""
        with self.session() as s:
            row = s.get(Resource, resource_id)
            if row is None:
                return None
            row.file_hash = file_hash
            row.rel_path = rel_path
            row.file_size = file_size
            row.stored = stored
            row.abs_path = abs_path
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    # ── Lineage ───────────────────────────────────────────────────────────

    def add_edge(
        self,
        parent_kind: ArtifactKind,
        parent_id: int,
        child_kind: ArtifactKind,
        child_id: int,
        relation: str,
        name: str | None = None,
        role: str | None = None,
    ) -> ArtifactEdge:
        """Idempotent. Returns the existing or newly inserted edge."""
        with self.session() as s:
            existing = s.exec(
                select(ArtifactEdge).where(
                    ArtifactEdge.parent_kind == parent_kind,
                    ArtifactEdge.parent_id == parent_id,
                    ArtifactEdge.child_kind == child_kind,
                    ArtifactEdge.child_id == child_id,
                    ArtifactEdge.relation == relation,
                )
            ).first()
            if existing is not None:
                return _detach(existing)
            edge = ArtifactEdge(
                parent_kind=parent_kind, parent_id=parent_id,
                child_kind=child_kind, child_id=child_id,
                relation=relation, name=name, role=role,
            )
            s.add(edge)
            s.commit()
            s.refresh(edge)
            return _detach(edge)

    def list_outgoing_edges(
        self, kind: ArtifactKind, id: int, relations: list[str] | None = None,
    ) -> list[ArtifactEdge]:
        with self.session() as s:
            q = select(ArtifactEdge).where(
                ArtifactEdge.parent_kind == kind,
                ArtifactEdge.parent_id == id,
            )
            if relations:
                q = q.where(col(ArtifactEdge.relation).in_(relations))
            return [_detach(e) for e in s.exec(q)]

    def list_incoming_edges(
        self, kind: ArtifactKind, id: int, relations: list[str] | None = None,
    ) -> list[ArtifactEdge]:
        with self.session() as s:
            q = select(ArtifactEdge).where(
                ArtifactEdge.child_kind == kind,
                ArtifactEdge.child_id == id,
            )
            if relations:
                q = q.where(col(ArtifactEdge.relation).in_(relations))
            return [_detach(e) for e in s.exec(q)]

    def lineage(
        self,
        kind: ArtifactKind,
        id: int,
        direction: str = "down",
        max_depth: int = 50,
        relations: list[str] | None = None,
    ) -> list[dict]:
        """BFS traversal. direction='down' walks parent→child; 'up' walks child→parent.

        Returns a list of dicts: {kind, id, relation, depth, edge_id, name, role}.
        The starting node is not included; only reachable nodes via at least one edge.
        """
        if direction not in ("down", "up"):
            raise ValueError("direction must be 'down' or 'up'")
        visited: set[tuple[str, int]] = {(kind.value, id)}
        frontier: list[tuple[ArtifactKind, int]] = [(kind, id)]
        out: list[dict] = []
        for depth in range(1, max_depth + 1):
            next_frontier: list[tuple[ArtifactKind, int]] = []
            for (k, i) in frontier:
                edges = (
                    self.list_outgoing_edges(k, i, relations)
                    if direction == "down"
                    else self.list_incoming_edges(k, i, relations)
                )
                for e in edges:
                    next_k = e.child_kind if direction == "down" else e.parent_kind
                    next_i = e.child_id if direction == "down" else e.parent_id
                    key = (next_k.value, next_i)
                    if key in visited:
                        continue
                    visited.add(key)
                    out.append({
                        "kind": next_k.value,
                        "id": next_i,
                        "relation": e.relation,
                        "depth": depth,
                        "edge_id": e.id,
                        "name": e.name,
                        "role": e.role,
                    })
                    next_frontier.append((next_k, next_i))
            if not next_frontier:
                break
            frontier = next_frontier
        return out

    # Tables that have an is_stale column. Other kinds are walked during
    # propagation but not marked.
    _STALE_TABLES: dict[ArtifactKind, str] = {
        ArtifactKind.run: "run",
        ArtifactKind.observable_value: "observablevalue",
        ArtifactKind.named_plot: "named_plot",
    }

    def mark_stale(self, kind: ArtifactKind, id: int, value: bool = True) -> bool:
        """Set is_stale on a single artifact. Returns True if the row was updated."""
        table = self._STALE_TABLES.get(kind)
        if table is None:
            return False
        with self.engine.begin() as conn:
            result = conn.execute(
                text(f"UPDATE {table} SET is_stale = :v WHERE id = :id"),
                {"v": 1 if value else 0, "id": id},
            )
            return result.rowcount > 0

    def propagate_staleness(
        self, kind: ArtifactKind, id: int, max_depth: int = 50,
    ) -> int:
        """Walk descendants and mark every reachable artifact (in _STALE_TABLES) as stale.

        Returns the number of artifacts newly marked stale.
        """
        descendants = self.lineage(kind, id, direction="down", max_depth=max_depth)
        marked = 0
        for d in descendants:
            d_kind = ArtifactKind(d["kind"])
            if d_kind in self._STALE_TABLES and self.mark_stale(d_kind, d["id"], True):
                marked += 1
        return marked

    def clear_staleness(self, kind: ArtifactKind, id: int) -> bool:
        return self.mark_stale(kind, id, value=False)

    def list_stale(
        self, catalogue_id: int, kinds: list[ArtifactKind] | None = None,
    ) -> list[dict]:
        """Return all stale artifacts in the catalogue, scoped per kind."""
        kinds = kinds or list(self._STALE_TABLES.keys())
        out: list[dict] = []
        with self.engine.begin() as conn:
            for k in kinds:
                if k == ArtifactKind.run:
                    sql = """
                        SELECT r.id, r.uuid FROM run r
                        JOIN sweep s ON s.id = r.sweep_id
                        WHERE s.catalogue_id = :cid AND r.is_stale = 1
                    """
                elif k == ArtifactKind.observable_value:
                    sql = """
                        SELECT ov.id, ov.uuid FROM observablevalue ov
                        JOIN run r ON r.id = ov.run_id
                        JOIN sweep s ON s.id = r.sweep_id
                        WHERE s.catalogue_id = :cid AND ov.is_stale = 1
                    """
                elif k == ArtifactKind.named_plot:
                    sql = """
                        SELECT np.id, np.uuid FROM named_plot np
                        WHERE np.catalogue_id = :cid AND np.is_stale = 1
                    """
                else:
                    continue
                for row in conn.execute(text(sql), {"cid": catalogue_id}).fetchall():
                    out.append({"kind": k.value, "id": row[0], "uuid": row[1]})
        return out

    # ── Studies ───────────────────────────────────────────────────────────

    def create_study(
        self, catalogue_id: int, name: str,
        description: str | None = None, tags: dict | None = None,
    ) -> Study:
        study = Study(
            catalogue_id=catalogue_id, name=name,
            description=description, tags=tags or {},
        )
        with self.session() as s:
            s.add(study)
            s.commit()
            s.refresh(study)
            return _detach(study)

    def get_study(self, study_id: int) -> Study | None:
        with self.session() as s:
            return _detach(s.get(Study, study_id))

    def get_study_by_uuid(self, study_uuid: str) -> Study | None:
        with self.session() as s:
            row = s.exec(select(Study).where(Study.uuid == study_uuid)).first()
            return _detach(row) if row else None

    def list_studies(self, catalogue_id: int) -> list[Study]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Study).where(Study.catalogue_id == catalogue_id).order_by(Study.id)
                )
            ]

    def update_study(
        self, study_id: int, *,
        name: str | None = None,
        description: str | None = None,
        tags: dict | None = None,
    ) -> Study | None:
        with self.session() as s:
            row = s.get(Study, study_id)
            if row is None:
                return None
            if name is not None:
                row.name = name
            if description is not None:
                row.description = description
            if tags is not None:
                row.tags = tags
            row.updated_at = _utcnow()
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def delete_study(self, study_id: int) -> None:
        with self.session() as s:
            for member in s.exec(
                select(SweepStudy).where(SweepStudy.study_id == study_id)
            ).all():
                s.delete(member)
            row = s.get(Study, study_id)
            if row is not None:
                s.delete(row)
            s.commit()

    def add_sweep_to_study(
        self, study_id: int, sweep_id: int, sort_order: int = 0,
    ) -> None:
        """Idempotent. Subscribes a sweep to a study."""
        with self.session() as s:
            existing = s.exec(
                select(SweepStudy).where(
                    SweepStudy.study_id == study_id,
                    SweepStudy.sweep_id == sweep_id,
                )
            ).first()
            if existing is not None:
                return
            s.add(SweepStudy(
                study_id=study_id, sweep_id=sweep_id, sort_order=sort_order,
            ))
            s.commit()

    def remove_sweep_from_study(self, study_id: int, sweep_id: int) -> None:
        with self.session() as s:
            existing = s.exec(
                select(SweepStudy).where(
                    SweepStudy.study_id == study_id,
                    SweepStudy.sweep_id == sweep_id,
                )
            ).first()
            if existing is not None:
                s.delete(existing)
                s.commit()

    def list_sweeps_in_study(self, study_id: int) -> list[Sweep]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Sweep)
                    .join(SweepStudy, SweepStudy.sweep_id == Sweep.id)
                    .where(SweepStudy.study_id == study_id)
                    .order_by(SweepStudy.sort_order, Sweep.id)
                )
            ]

    def list_studies_for_sweep(self, sweep_id: int) -> list[Study]:
        with self.session() as s:
            return [
                _detach(r)
                for r in s.exec(
                    select(Study)
                    .join(SweepStudy, SweepStudy.study_id == Study.id)
                    .where(SweepStudy.sweep_id == sweep_id)
                    .order_by(Study.id)
                )
            ]

    # ── PlotCard ──────────────────────────────────────────────────────────

    def upsert_plot_card(
        self,
        *,
        sweep_id: int | None = None,
        run_id: int | None = None,
        name: str,
        config: dict,
        bookmarked: bool = False,
        is_template: bool = False,
        sort_order: int = 0,
        db_id: str | None = None,
    ) -> PlotCard:
        now = datetime.now(timezone.utc)
        config_json = _json.dumps(config)
        with self.session() as s:
            row: PlotCard | None = None
            if db_id is not None:
                row = s.exec(select(PlotCard).where(PlotCard.uuid == db_id)).first()
            if row is None:
                stmt = select(PlotCard).where(PlotCard.name == name)
                if sweep_id is not None:
                    stmt = stmt.where(PlotCard.sweep_id == sweep_id)
                if run_id is not None:
                    stmt = stmt.where(PlotCard.run_id == run_id)
                row = s.exec(stmt).first()
            if row:
                row.config_json = config_json
                row.bookmarked = bookmarked
                row.is_template = is_template
                row.sort_order = sort_order
                row.updated_at = now
                s.add(row)
                s.commit()
                s.refresh(row)
                return _detach(row)
            row = PlotCard(
                sweep_id=sweep_id, run_id=run_id, name=name,
                config_json=config_json, bookmarked=bookmarked,
                is_template=is_template, sort_order=sort_order,
                created_at=now, updated_at=now,
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def get_plot_cards(
        self,
        *,
        sweep_id: int | None = None,
        run_id: int | None = None,
    ) -> list[PlotCard]:
        with self.session() as s:
            stmt = select(PlotCard)
            if sweep_id is not None:
                stmt = stmt.where(PlotCard.sweep_id == sweep_id)
            if run_id is not None:
                stmt = stmt.where(PlotCard.run_id == run_id)
            stmt = stmt.order_by(PlotCard.bookmarked.desc(), PlotCard.updated_at.desc())
            return [_detach(r) for r in s.exec(stmt).all()]

    def list_templates_for_sweep(self, sweep_id: int) -> list[PlotCard]:
        """Return sweep-level template cards ordered by sort_order."""
        with self.session() as s:
            stmt = (
                select(PlotCard)
                .where(PlotCard.sweep_id == sweep_id, PlotCard.is_template == True)  # noqa: E712
                .order_by(PlotCard.sort_order, PlotCard.created_at)
            )
            return [_detach(r) for r in s.exec(stmt).all()]

    def set_plot_card_template(self, card_uuid: str, is_template: bool) -> PlotCard:
        """Promote a sweep-level card to a template (or demote it)."""
        with self.session() as s:
            row = s.exec(select(PlotCard).where(PlotCard.uuid == card_uuid)).first()
            if row is None:
                raise ValueError(f"PlotCard {card_uuid!r} not found")
            row.is_template = is_template
            row.updated_at = datetime.now(timezone.utc)
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def update_plot_card_sort_order(self, card_uuid: str, sort_order: int) -> None:
        with self.session() as s:
            row = s.exec(select(PlotCard).where(PlotCard.uuid == card_uuid)).first()
            if row:
                row.sort_order = sort_order
                row.updated_at = datetime.now(timezone.utc)
                s.add(row)
                s.commit()

    def list_bookmarked_plot_cards(self) -> list[PlotCard]:
        with self.session() as s:
            stmt = (
                select(PlotCard)
                .where(PlotCard.bookmarked == True)  # noqa: E712
                .order_by(PlotCard.updated_at.desc())
            )
            return [_detach(r) for r in s.exec(stmt).all()]

    def toggle_plot_card_bookmark(self, card_uuid: str) -> PlotCard:
        with self.session() as s:
            row = s.exec(select(PlotCard).where(PlotCard.uuid == card_uuid)).first()
            if row is None:
                raise ValueError(f"PlotCard {card_uuid!r} not found")
            row.bookmarked = not row.bookmarked
            row.updated_at = datetime.now(timezone.utc)
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def delete_plot_card(self, card_uuid: str) -> None:
        with self.session() as s:
            row = s.exec(select(PlotCard).where(PlotCard.uuid == card_uuid)).first()
            if row:
                s.delete(row)
                s.commit()

    def list_scalar_values_for_runs(self, run_ids: list[int]) -> list[dict[str, Any]]:
        """Like list_scalar_values_for_sweep but for an explicit list of run IDs."""
        if not run_ids:
            return []
        with self.session() as s:
            runs = list(s.exec(select(Run).where(col(Run.id).in_(run_ids)).order_by(Run.id)))
            if not runs:
                return []
            value_rows = list(
                s.exec(
                    select(ObservableValue, Observable)
                    .join(Observable, col(ObservableValue.observable_id) == col(Observable.id))
                    .where(
                        col(ObservableValue.run_id).in_(run_ids),
                        col(ObservableValue.scalar_value).isnot(None),
                    )
                )
            )
            by_run: dict[int, dict[str, float]] = {r.id: {} for r in runs}
            for val, obs in value_rows:
                by_run[val.run_id][obs.name] = val.scalar_value  # type: ignore[index]
            return [
                {
                    "run_uuid": run.uuid,
                    "_run_id":  run.id,   # internal — for HDF5 path lookup only, never shown in UI
                    "status":   run.status.value,
                    **run.parameters,
                    **by_run[run.id],
                }
                for run in runs
            ]

    # ── NamedPlot ─────────────────────────────────────────────────────────

    def upsert_named_plot(
        self,
        *,
        catalogue_id: int,
        name: str,
        config: dict,
        bookmarked: bool = False,
        uuid: str | None = None,
    ) -> NamedPlot:
        now = datetime.now(timezone.utc)
        config_json = _json.dumps(config)
        with self.session() as s:
            row: NamedPlot | None = None
            if uuid is not None:
                row = s.exec(select(NamedPlot).where(NamedPlot.uuid == uuid)).first()
            if row is None:
                row = s.exec(
                    select(NamedPlot)
                    .where(NamedPlot.catalogue_id == catalogue_id, NamedPlot.name == name)
                ).first()
            if row:
                row.config_json = config_json
                row.bookmarked = bookmarked
                row.updated_at = now
                s.add(row)
                s.commit()
                s.refresh(row)
                return _detach(row)
            row = NamedPlot(
                catalogue_id=catalogue_id, name=name,
                config_json=config_json, bookmarked=bookmarked,
                created_at=now, updated_at=now,
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def get_named_plot(self, uuid: str) -> NamedPlot | None:
        with self.session() as s:
            row = s.exec(select(NamedPlot).where(NamedPlot.uuid == uuid)).first()
            return _detach(row) if row else None

    def list_named_plots(self, catalogue_id: int) -> list[NamedPlot]:
        with self.session() as s:
            stmt = (
                select(NamedPlot)
                .where(NamedPlot.catalogue_id == catalogue_id)
                .order_by(NamedPlot.bookmarked.desc(), NamedPlot.updated_at.desc())
            )
            return [_detach(r) for r in s.exec(stmt).all()]

    def list_bookmarked_named_plots(self) -> list[NamedPlot]:
        with self.session() as s:
            stmt = (
                select(NamedPlot)
                .where(NamedPlot.bookmarked == True)  # noqa: E712
                .order_by(NamedPlot.updated_at.desc())
            )
            return [_detach(r) for r in s.exec(stmt).all()]

    def list_named_plots_for_sweep(self, sweep_id: int) -> list[NamedPlot]:
        with self.session() as s:
            plot_ids = [
                r.plot_id for r in s.exec(
                    select(PlotRef).where(PlotRef.sweep_id == sweep_id)
                ).all()
            ]
            if not plot_ids:
                return []
            return [
                _detach(r) for r in s.exec(
                    select(NamedPlot)
                    .where(NamedPlot.id.in_(plot_ids))
                    .order_by(NamedPlot.updated_at.desc())
                ).all()
            ]

    def list_named_plots_for_run(self, run_id: int) -> list[NamedPlot]:
        """Find named plots that have a fixed-run PlotRef containing this run_id."""
        with self.session() as s:
            run_refs = s.exec(
                select(PlotRef).where(PlotRef.run_ids_json.isnot(None))
            ).all()
            plot_ids = {
                ref.plot_id for ref in run_refs
                if run_id in (_json.loads(ref.run_ids_json) or [])
            }
            if not plot_ids:
                return []
            return [
                _detach(r) for r in s.exec(
                    select(NamedPlot)
                    .where(NamedPlot.id.in_(plot_ids))
                    .order_by(NamedPlot.updated_at.desc())
                ).all()
            ]

    def toggle_named_plot_bookmark(self, uuid: str) -> NamedPlot:
        with self.session() as s:
            row = s.exec(select(NamedPlot).where(NamedPlot.uuid == uuid)).first()
            if row is None:
                raise ValueError(f"NamedPlot {uuid!r} not found")
            row.bookmarked = not row.bookmarked
            row.updated_at = datetime.now(timezone.utc)
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def delete_named_plot(self, uuid: str) -> None:
        with self.session() as s:
            row = s.exec(select(NamedPlot).where(NamedPlot.uuid == uuid)).first()
            if row:
                for ref in s.exec(select(PlotRef).where(PlotRef.plot_id == row.id)).all():
                    s.delete(ref)
                s.delete(row)
                s.commit()

    # ── PlotRef ───────────────────────────────────────────────────────────

    def set_plot_refs(self, plot_id: int, refs: list[dict]) -> list[PlotRef]:
        """Replace all refs for a plot.  Each ref dict has keys:
        sweep_id (int) OR run_ids (list[int]), plus optional label and aliases (dict)."""
        with self.session() as s:
            for old in s.exec(select(PlotRef).where(PlotRef.plot_id == plot_id)).all():
                s.delete(old)
            new_refs = []
            for r in refs:
                ref = PlotRef(
                    plot_id=plot_id,
                    sweep_id=r.get("sweep_id"),
                    run_ids_json=_json.dumps(r["run_ids"]) if r.get("run_ids") else None,
                    label=r.get("label"),
                    aliases_json=_json.dumps(r["aliases"]) if r.get("aliases") else None,
                )
                s.add(ref)
                new_refs.append(ref)
            s.commit()
            for ref in new_refs:
                s.refresh(ref)
            return [_detach(r) for r in new_refs]

    def list_plot_refs(self, plot_id: int) -> list[PlotRef]:
        with self.session() as s:
            return [
                _detach(r) for r in s.exec(
                    select(PlotRef).where(PlotRef.plot_id == plot_id)
                ).all()
            ]

    def create_named_plot(self, catalogue_id: int, name: str, config: dict) -> NamedPlot:
        with self.session() as s:
            row = NamedPlot(
                catalogue_id=catalogue_id,
                name=name,
                config_json=_json.dumps(config),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return _detach(row)

    def update_named_plot_config_by_id(self, plot_id: int, config: dict) -> None:
        with self.session() as s:
            p = s.exec(select(NamedPlot).where(NamedPlot.id == plot_id)).first()
            if p:
                p.config_json = _json.dumps(config)
                p.updated_at = datetime.now(timezone.utc)
                s.add(p)
                s.commit()

    def delete_named_plot_by_id(self, plot_id: int) -> None:
        with self.session() as s:
            for ref in s.exec(select(PlotRef).where(PlotRef.plot_id == plot_id)).all():
                s.delete(ref)
            p = s.exec(select(NamedPlot).where(NamedPlot.id == plot_id)).first()
            if p:
                s.delete(p)
            s.commit()

    def add_plot_ref(
        self,
        plot_id: int,
        sweep_id: int | None = None,
        run_ids: list[int] | None = None,
        label: str | None = None,
    ) -> PlotRef:
        with self.session() as s:
            ref = PlotRef(
                plot_id=plot_id,
                sweep_id=sweep_id,
                run_ids_json=_json.dumps(run_ids) if run_ids else None,
                label=label,
            )
            s.add(ref)
            s.commit()
            s.refresh(ref)
            return _detach(ref)

    def remove_plot_ref(self, ref_id: int) -> None:
        with self.session() as s:
            ref = s.exec(select(PlotRef).where(PlotRef.id == ref_id)).first()
            if ref:
                s.delete(ref)
                s.commit()

    def delete_resource(self, resource_id: int) -> tuple[str | None, bool]:
        """Delete a resource record.
        Returns (file_hash, should_delete_file). should_delete_file is True only
        when the resource was stored (not referenced) and no other records share its hash."""
        with self.session() as s:
            res = s.get(Resource, resource_id)
            if res is None:
                return None, False
            fhash, stored = res.file_hash, res.stored
            s.delete(res)
            s.commit()
        if not stored:
            return None, False
        return fhash, len(self.list_run_ids_for_hash(fhash)) == 0

    def delete_run(self, run_id: int) -> list[str]:
        """Delete a run and all its ObservableValues and Resources from the DB.
        Returns stored file hashes that are safe to delete (no remaining references)."""
        return self.bulk_delete_runs([run_id])

    def bulk_delete_runs(self, run_ids: list[int]) -> list[str]:
        """Delete runs and all their ObservableValues and Resources from the DB.
        Returns stored file hashes that are safe to delete (no remaining references)."""
        if not run_ids:
            return []
        with self.session() as s:
            res_rows = list(s.exec(
                select(Resource).where(col(Resource.run_id).in_(run_ids))
            ))
            stored_hashes = [(r.file_hash, r.stored) for r in res_rows]
            ov_rows = list(s.exec(
                select(ObservableValue).where(col(ObservableValue.run_id).in_(run_ids))
            ))
            ov_ids = [v.id for v in ov_rows]
            if ov_ids:
                for member in s.exec(
                    select(ImageSetMember).where(col(ImageSetMember.obs_value_id).in_(ov_ids))
                ).all():
                    s.delete(member)
            for v in ov_rows:
                s.delete(v)
            for r in res_rows:
                s.delete(r)
            for run_id in run_ids:
                db_run = s.get(Run, run_id)
                if db_run:
                    s.delete(db_run)
            s.commit()
        return [h for h, stored in stored_hashes
                if stored and not self.list_run_ids_for_hash(h)]

    # ── UUID-accepting wrappers for run mutations ─────────────────────────

    def update_run_tags_by_uuid(self, run_uuid: str, tags: dict) -> None:
        run = self.get_run_by_uuid(run_uuid)
        if run:
            self.update_run_tags(run.id, tags)

    def update_run_notes_by_uuid(self, run_uuid: str, notes: str) -> None:
        run = self.get_run_by_uuid(run_uuid)
        if run:
            self.update_run_notes(run.id, notes)

    def update_run_status_by_uuid(self, run_uuid: str, status, started_at=None, completed_at=None) -> None:
        run = self.get_run_by_uuid(run_uuid)
        if run:
            self.update_run_status(run.id, status, started_at, completed_at)

    def toggle_run_bookmark_by_uuid(self, run_uuid: str):
        run = self.get_run_by_uuid(run_uuid)
        if run:
            return self.toggle_run_bookmark(run.id)

    def delete_run_by_uuid(self, run_uuid: str):
        run = self.get_run_by_uuid(run_uuid)
        if run:
            return self.delete_run(run.id)

    def delete_sweep(self, sweep_id: int) -> tuple[list[int], list[str]]:
        """Delete a sweep, all its runs, observables, and resources from the DB.
        Returns (deleted_run_ids, stored_file_hashes_safe_to_delete)."""
        runs = self.list_runs(sweep_id)
        run_ids = [r.id for r in runs]
        safe_hashes = self.bulk_delete_runs(run_ids) if run_ids else []
        with self.session() as s:
            for o in s.exec(select(Observable).where(Observable.sweep_id == sweep_id)).all():
                s.delete(o)
            sweep = s.get(Sweep, sweep_id)
            if sweep:
                s.delete(sweep)
            s.commit()
        return run_ids, safe_hashes


def _detach(obj: Any) -> Any:
    """Expunge an ORM object from its session so it can be used freely."""
    if obj is None:
        return None
    from sqlalchemy.orm import make_transient
    make_transient(obj)
    return obj
