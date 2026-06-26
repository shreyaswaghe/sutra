from __future__ import annotations

import importlib.metadata
import os
import platform
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Generator

import numpy as np

from .core.array_store import ArrayStore
from .core.git_utils import check_clean
from .core.models import (
    ArtifactKind,
    EDGE_CONSUMED,
    EDGE_CONTINUED_FROM,
    ObservableDtype,
    RunStatus,
)
from .core.resource_store import ResourceStore
from .core.store import Store

_SUTRA_DIR = ".sutra"

# An image_set frame: (image, label). The image is anything _encode_image
# accepts (PIL.Image, ndarray, Path, bytes); the label may be None. Bare
# images (no label) are also accepted in record(image_set, [...]).
Frame = tuple[Any, str | None]


class _TeeWriter:
    """A write-through proxy that mirrors output to both the original stream
    and a BytesIO buffer. Used to replace sys.stdout / sys.stderr temporarily
    so output is captured while still appearing on the terminal."""

    def __init__(self, original, buffer: "io.BytesIO") -> None:
        self._original = original
        self._buffer = buffer

    def write(self, data) -> int:
        encoded = (data.encode(self.encoding or "utf-8", errors="replace")
                   if isinstance(data, str) else data)
        self._buffer.write(encoded)
        return self._original.write(data)

    def flush(self) -> None:
        self._original.flush()

    def fileno(self):
        # Make `<stream>.fileno()` callers (logging handlers, subprocess) fail
        # cleanly rather than blow up later on a missing attribute.
        raise OSError("TeeWriter has no fileno")

    @property
    def encoding(self):
        return getattr(self._original, "encoding", "utf-8")


def _capture_env() -> dict:
    """Capture host platform and installed package versions."""
    env: dict = {
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
    }
    try:
        import psutil
        env["ram_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except ImportError:
        pass
    try:
        env["packages"] = {
            dist.metadata["Name"]: dist.metadata["Version"]
            for dist in importlib.metadata.distributions()
            if dist.metadata.get("Name")
        }
    except Exception:
        pass
    return env


@dataclass
class Observable:
    """Declaration of a named, typed quantity to be tracked across runs."""

    name: str
    dtype: str = "scalar"
    unit: str | None = None
    description: str | None = None
    stage: str = "result"
    version: int = 1


@dataclass
class ExtractorDef:
    """Binding between a resource name/type and an observable extraction function."""

    observable: str
    resource_name: str          # matched against Resource.name (then Resource.resource_type)
    fn: Callable[[Path], Any]   # receives absolute path to the file, returns scalar or array


def _encode_image(value: Any) -> bytes:
    """Convert a value to PNG bytes.

    Accepts: PIL.Image, np.ndarray (2D grey or 3D RGB/RGBA), Path, or bytes.
    For float arrays the values are normalised to [0, 255] before encoding.
    """
    import io
    if isinstance(value, bytes):
        return value
    if isinstance(value, Path):
        return value.read_bytes()
    try:
        from PIL import Image as _PILImage
    except ImportError:
        raise ImportError("Pillow is required for image observables: pip install Pillow")
    if isinstance(value, _PILImage.Image):
        buf = io.BytesIO()
        value.save(buf, format="PNG")
        return buf.getvalue()
    if isinstance(value, np.ndarray):
        arr = value
        if arr.ndim == 2:
            if arr.dtype != np.uint8:
                lo, hi = arr.min(), arr.max()
                arr = ((arr - lo) / (hi - lo + 1e-12) * 255).astype(np.uint8)
            img = _PILImage.fromarray(arr, mode="L")
        elif arr.ndim == 3:
            if arr.dtype != np.uint8:
                if arr.max() <= 1.0:
                    arr = (arr * 255).clip(0, 255).astype(np.uint8)
                else:
                    arr = arr.clip(0, 255).astype(np.uint8)
            mode = "RGBA" if arr.shape[2] == 4 else "RGB"
            img = _PILImage.fromarray(arr, mode=mode)
        else:
            raise ValueError(
                f"Cannot encode array with shape {arr.shape} as image; "
                "expected 2D (grayscale) or 3D (RGB/RGBA)"
            )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    raise TypeError(
        f"Cannot encode {type(value).__name__} as image; "
        "expected PIL.Image, np.ndarray, Path, or bytes"
    )



class Run:
    """Context object representing one active or resumed experiment run."""

    def __init__(
        self,
        run_id: int,
        sweep_id: int,
        store: Store,
        array_store: ArrayStore,
        resource_store: ResourceStore,
        extractors: list[ExtractorDef],
    ) -> None:
        self._id = run_id
        self._sweep_id = sweep_id
        self._store = store
        self._array_store = array_store
        self._resource_store = resource_store
        self._extractors = extractors

    @property
    def id(self) -> int:
        return self._id

    @property
    def uuid(self) -> str:
        run = self._store.get_run(self._id)
        return run.uuid if run else ""

    @property
    def parameters(self) -> dict[str, Any]:
        run = self._store.get_run(self._id)
        return run.parameters if run else {}

    def record(self, observable_name: str, value: Any, version: int | None = None) -> None:
        """Record a value for a declared observable.

        version=None (default) picks the latest declared version of the name.
        Pass an explicit integer to record against a specific older version.
        """
        obs = self._store.get_observable_by_name(
            self._sweep_id, observable_name, version=version,
        )
        if obs is None:
            v_hint = f" (version={version})" if version is not None else ""
            raise ValueError(
                f"Observable '{observable_name}'{v_hint} not declared for sweep "
                f"{self._sweep_id}. Declare it via cat.declare_observables() or "
                "as part of create_sweep() before recording."
            )
        if obs.dtype == ObservableDtype.scalar:
            self._store.record_value(self._id, obs.id, float(value), None)

        elif obs.dtype in (ObservableDtype.array_1d, ObservableDtype.array_2d, ObservableDtype.array_3d):
            arr = np.asarray(value)
            expected_ndim = {ObservableDtype.array_1d: 1,
                             ObservableDtype.array_2d: 2,
                             ObservableDtype.array_3d: 3}[obs.dtype]
            if arr.ndim != expected_ndim:
                raise ValueError(
                    f"Observable {observable_name!r} declared {obs.dtype.value} "
                    f"(ndim={expected_ndim}) but got ndim={arr.ndim} value of "
                    f"shape {arr.shape}."
                )
            key = self._array_store.write(self._id, observable_name, arr)
            self._store.record_value(self._id, obs.id, None, key)

        elif obs.dtype == ObservableDtype.image:
            png = _encode_image(value)
            fhash, rel, size = self._resource_store.store_bytes(png)
            res = self._store.create_resource(
                run_id=self._id,
                name=f"{observable_name}.png",
                resource_type="_observable_image",
                file_hash=fhash, rel_path=rel, file_size=size,
                mime_type="image/png",
                metadata={"observable": observable_name},
            )
            self._store.record_value(self._id, obs.id, None, None, resource_id=res.id)

        elif obs.dtype == ObservableDtype.image_set:
            if not isinstance(value, (list, tuple)):
                raise TypeError(
                    f"image_set observable expects a list, got {type(value).__name__}"
                )
            # Create the value row first so we can attach frames to it.
            obs_value = self._store.record_value(
                self._id, obs.id, None, None, resource_id=None,
            )
            members: list[tuple[int, str | None]] = []
            for i, frame in enumerate(value):
                if isinstance(frame, tuple) and len(frame) == 2:
                    img, label = frame
                else:
                    img, label = frame, None
                png = _encode_image(img)
                fhash, rel, size = self._resource_store.store_bytes(png)
                res = self._store.create_resource(
                    run_id=self._id,
                    name=f"{observable_name}.{i:04d}.png",
                    resource_type="_observable_image_set",
                    file_hash=fhash, rel_path=rel, file_size=size,
                    mime_type="image/png",
                    metadata={"observable": observable_name, "index": i, "label": label},
                )
                members.append((res.id, label))
            self._store.create_image_set_members(
                obs_value_id=obs_value.id, members=members,
            )

        elif obs.dtype == ObservableDtype.video:
            if isinstance(value, Path):
                fhash, rel, size = self._resource_store.store(value)
                suffix = value.suffix.lower()
                mime = "video/webm" if suffix == ".webm" else "video/mp4"
                fname = f"{observable_name}{suffix}"
            elif isinstance(value, bytes):
                fhash, rel, size = self._resource_store.store_bytes(value)
                mime = "video/mp4"
                fname = f"{observable_name}.mp4"
            else:
                raise TypeError(
                    f"video observable expects Path or bytes, got {type(value).__name__}"
                )
            res = self._store.create_resource(
                run_id=self._id,
                name=fname,
                resource_type="_observable_video",
                file_hash=fhash, rel_path=rel, file_size=size,
                mime_type=mime,
                metadata={"observable": observable_name},
            )
            self._store.record_value(self._id, obs.id, None, None, resource_id=res.id)

    def attach_resource(
        self,
        name: str,
        source_path: str | Path,
        resource_type: str = "custom",
        mime_type: str | None = None,
        metadata: dict | None = None,
        copy: bool = True,
    ):
        """Attach a file artifact to this run.

        copy=True  (default): file is copied into the content-addressed store.
                              Duplicates are free — same hash means no second copy.
        copy=False:           only the hash + absolute path are recorded; the
                              original file is not touched and must remain accessible.

        Returns the Resource row so the caller can pass it to a downstream
        run's use_resource() without a separate lookup.
        """
        src = Path(source_path)
        if copy:
            file_hash, rel_path, file_size = self._resource_store.store(src)
            return self._store.create_resource(
                run_id=self._id, name=name, resource_type=resource_type,
                file_hash=file_hash, rel_path=rel_path, file_size=file_size,
                mime_type=mime_type, metadata=metadata or {},
                stored=True, abs_path=None,
            )
        file_hash, abs_str, file_size = self._resource_store.register(src)
        return self._store.create_resource(
            run_id=self._id, name=name, resource_type=resource_type,
            file_hash=file_hash, rel_path="", file_size=file_size,
            mime_type=mime_type, metadata=metadata or {},
            stored=False, abs_path=abs_str,
        )

    def use_resource(
        self,
        resource,
        *,
        name: str | None = None,
        role: str = "input",
    ) -> None:
        """Declare that this run consumed an existing resource as input.

        Accepts either a Resource row (returned by attach_resource) or its
        integer id. Records a `consumed` lineage edge from the resource to
        this run.
        """
        resource_id = resource.id if hasattr(resource, "id") else int(resource)
        self._store.add_edge(
            ArtifactKind.resource, resource_id,
            ArtifactKind.run, self._id,
            EDGE_CONSUMED, name=name, role=role,
        )

    def resources(self) -> list:
        """All Resource rows attached to this run."""
        return self._store.list_resources_for_run(self._id)

    def continue_from(self, prior_run_id: int) -> None:
        """Declare that this run continues (restarts from) a prior run.

        Records a `continued_from` lineage edge prior_run → this run.
        """
        self._store.add_edge(
            ArtifactKind.run, prior_run_id,
            ArtifactKind.run, self._id,
            EDGE_CONTINUED_FROM,
        )

    def extract_observables(self, force: bool = False) -> None:
        """Run all registered extractors against this run's attached resources.

        By default, skip per-extractor when the target observable already has
        a value on this run — makes harvest idempotent over repeated calls.
        Pass ``force=True`` to re-run every extractor (may produce duplicate
        observable values; usually only useful after fixing an extractor).
        """
        resources = self._store.list_resources_for_run(self._id)
        by_name = {r.name: r for r in resources}
        by_type: dict[str, list] = {}
        for r in resources:
            by_type.setdefault(r.resource_type, []).append(r)

        existing_obs_ids: set[int] = (
            set() if force else
            {v.observable_id for v in self._store.list_values_for_run(self._id)}
        )

        for ext in self._extractors:
            # Match resource by name first, then by resource_type
            res = by_name.get(ext.resource_name) or (
                by_type.get(ext.resource_name, [None])[0]
            )
            if res is None:
                continue
            if not force:
                obs = self._store.get_observable_by_name(self._sweep_id, ext.observable)
                if obs is not None and obs.id in existing_obs_ids:
                    continue
            file_path = self._resource_store.get_path(res.file_hash)
            if not file_path.exists():
                continue
            value = ext.fn(file_path)
            self.record(ext.observable, value)

    @classmethod
    @contextmanager
    def resume(
        cls, catalogue_path: str | Path, run_id: int
    ) -> Generator["Run", None, None]:
        """Resume an existing pending/submitted run from a compute node or wrapper script.

        Sets status to running on entry; completed on clean exit, failed on exception.
        Reads SUTRA_CATALOGUE_PATH / SUTRA_RUN_ID from env if not passed explicitly.
        """
        root = Path(catalogue_path).resolve()
        sutra_dir = root / _SUTRA_DIR

        store = Store(sutra_dir / "catalogue.db")
        array_store = ArrayStore(sutra_dir / "arrays.h5")
        resource_store = ResourceStore(sutra_dir / "resources")

        db_run = store.get_run(run_id)
        if db_run is None:
            raise ValueError(f"Run {run_id} not found in {catalogue_path}")

        store.update_run_status(
            run_id, RunStatus.running, started_at=datetime.now(timezone.utc)
        )
        run_obj = cls(run_id, db_run.sweep_id, store, array_store, resource_store, [])
        try:
            yield run_obj
            store.update_run_status(
                run_id, RunStatus.completed, completed_at=datetime.now(timezone.utc)
            )
        except Exception:
            store.update_run_status(
                run_id, RunStatus.failed, completed_at=datetime.now(timezone.utc)
            )
            raise

    @classmethod
    @contextmanager
    def resume_by_uuid(
        cls, catalogue_path: str | Path, run_uuid: str
    ) -> Generator["Run", None, None]:
        """Like resume() but accepts a UUID string instead of an integer ID.

        Preferred entry point for the slurm-pipeline integration adapter,
        where the compute node knows the UUID from the run-map file but not
        the internal integer primary key.
        """
        root = Path(catalogue_path).resolve()
        sutra_dir = root / _SUTRA_DIR

        store = Store(sutra_dir / "catalogue.db")
        array_store = ArrayStore(sutra_dir / "arrays.h5")
        resource_store = ResourceStore(sutra_dir / "resources")

        db_run = store.get_run_by_uuid(run_uuid)
        if db_run is None:
            raise ValueError(f"Run '{run_uuid}' not found in {catalogue_path}")

        run_id = db_run.id
        store.update_run_status(
            run_id, RunStatus.running, started_at=datetime.now(timezone.utc)
        )
        run_obj = cls(run_id, db_run.sweep_id, store, array_store, resource_store, [])
        try:
            yield run_obj
            store.update_run_status(
                run_id, RunStatus.completed, completed_at=datetime.now(timezone.utc)
            )
        except Exception:
            store.update_run_status(
                run_id, RunStatus.failed, completed_at=datetime.now(timezone.utc)
            )
            raise

    @classmethod
    def resume_from_env(cls) -> "Run":
        """Convenience: open a resume context using SUTRA_* environment variables.

        Returns a plain Run (not a context manager). Caller is responsible for
        calling run.mark_completed() / run.mark_failed() explicitly.
        """
        import os

        cat_path = os.environ.get("SUTRA_CATALOGUE_PATH")
        run_id = os.environ.get("SUTRA_RUN_ID")
        if not cat_path or not run_id:
            raise RuntimeError(
                "SUTRA_CATALOGUE_PATH and SUTRA_RUN_ID must be set in the environment. "
                "These are exported automatically by the Slurm array script."
            )
        root = Path(cat_path).resolve()
        sutra_dir = root / _SUTRA_DIR
        store = Store(sutra_dir / "catalogue.db")
        array_store = ArrayStore(sutra_dir / "arrays.h5")
        resource_store = ResourceStore(sutra_dir / "resources")

        db_run = store.get_run(int(run_id))
        if db_run is None:
            raise ValueError(f"Run {run_id} not found in {cat_path}")

        store.update_run_status(
            int(run_id), RunStatus.running, started_at=datetime.now(timezone.utc)
        )
        return cls(int(run_id), db_run.sweep_id, store, array_store, resource_store, [])

    def mark_completed(self) -> None:
        self._store.update_run_status(
            self._id, RunStatus.completed, completed_at=datetime.now(timezone.utc)
        )

    def mark_failed(self) -> None:
        self._store.update_run_status(
            self._id, RunStatus.failed, completed_at=datetime.now(timezone.utc)
        )

    def record_command(self, cmd: str) -> None:
        """Append an exact command string to this run's provenance record."""
        run = self._store.get_run(self._id)
        prov = dict(run.provenance or {})
        prov.setdefault("commands", []).append(cmd)
        self._store.update_run_provenance(self._id, prov)


class Study:
    """A coordinated grouping of sweeps inside a catalogue.

    A study is a lightweight label: it has a name, description, and tags. A sweep
    can belong to zero or more studies. Studies are independent of the sweep's
    observable schema — they exist purely for organizational rollup.
    """

    def __init__(self, study_id: int, store: Store) -> None:
        self._id = study_id
        self._store = store

    @property
    def id(self) -> int:
        return self._id

    @property
    def uuid(self) -> str:
        row = self._store.get_study(self._id)
        return row.uuid if row else ""

    @property
    def name(self) -> str:
        row = self._store.get_study(self._id)
        return row.name if row else ""

    def add_sweep(self, sweep: "Sweep", sort_order: int = 0) -> None:
        self._store.add_sweep_to_study(self._id, sweep.id, sort_order)

    def remove_sweep(self, sweep: "Sweep") -> None:
        self._store.remove_sweep_from_study(self._id, sweep.id)

    def list_sweeps(self) -> list:
        return self._store.list_sweeps_in_study(self._id)

    def update(
        self, *,
        name: str | None = None,
        description: str | None = None,
        tags: dict | None = None,
    ) -> None:
        self._store.update_study(self._id, name=name, description=description, tags=tags)

    def delete(self) -> None:
        self._store.delete_study(self._id)

    def add_plot(
        self, name: str, *,
        source: str,
        scope: str = "sweep",
        figsize: tuple[float, float] | None = None,
        dpi:     int | None = None,
    ):
        """Register a code_plot scoped to every sweep currently in this study.

        Snapshot semantics: the sweep_uuids are captured at registration
        time. Adding a sweep to the study later doesn't update existing
        plots — re-run the launch script to refresh.
        """
        study_row = self._store.get_study(self._id)
        if study_row is None:
            raise RuntimeError(f"Study {self._id} not found")
        sweep_uuids = [sw.uuid for sw in self._store.list_sweeps_in_study(self._id)]
        if not sweep_uuids:
            raise ValueError(
                f"Study {study_row.name!r} has no sweeps — add at least one "
                f"with study.add_sweep(sweep) before registering plots."
            )
        config = _build_plot_config(
            source=source, sweep_uuids=sweep_uuids,
            scope=scope, figsize=figsize, dpi=dpi,
        )
        return self._store.upsert_named_plot(
            catalogue_id=study_row.catalogue_id,
            name=name, config=config,
        )

    @property
    def plot(self):
        """Decorator: function body becomes the study-scoped plot source.

        Equivalent forms::

            @study.plot
            def chi_vs_T(df, ax):
                ...

            @study.plot(name="χ(T)", figsize=(7, 4))
            def _(df, ax):
                ...
        """
        return _plot_decorator(self.add_plot)

    def aggregate_stats(self) -> dict:
        """Per-scalar-observable summary across all member sweeps' runs.

        Returns {obs_name: {"n": int, "min": float, "max": float, "mean": float}}.
        Skips observables with no recorded values.
        """
        import statistics

        sweeps = self.list_sweeps()
        values_by_name: dict[str, list[float]] = {}
        for sw in sweeps:
            obs_by_id = {o.id: o for o in self._store.list_observables(sw.id)}
            for run in self._store.list_runs(sw.id):
                for v in self._store.list_values_for_run(run.id):
                    if v.scalar_value is None:
                        continue
                    obs = obs_by_id.get(v.observable_id)
                    if obs is None:
                        continue
                    values_by_name.setdefault(obs.name, []).append(v.scalar_value)
        out: dict[str, dict] = {}
        for name, vals in values_by_name.items():
            if not vals:
                continue
            out[name] = {
                "n": len(vals),
                "min": min(vals),
                "max": max(vals),
                "mean": statistics.fmean(vals),
            }
        return out


# ── Plot SDK helpers ──────────────────────────────────────────────────────
#
# Shared by Sweep.add_plot / Study.add_plot / Catalogue.add_plot. A "code_plot"
# is a Python script the server runs in a sandboxed worker, with ambient
# names (df, ax, fig, plt, np, pd, sns, load_array, row) pre-populated.
# We don't execute anything in the SDK — we only stash the source.

_PLOT_AMBIENT = frozenset({
    "df", "ax", "fig", "plt", "np", "pd", "sns", "load_array", "row",
})


def _extract_plot_body(fn: Callable) -> str:
    """Extract the body of a decorated function as a dedented string.

    Validates that every declared parameter name is one of the ambient
    names the worker injects — catches `def f(axe)` typos at decoration
    time instead of at first render."""
    import ast as _ast
    import inspect as _inspect
    import textwrap as _textwrap

    sig = _inspect.signature(fn)
    unknown = [p for p in sig.parameters if p not in _PLOT_AMBIENT]
    if unknown:
        raise ValueError(
            f"@plot decorator: parameter(s) {unknown!r} are not available "
            f"in the plot namespace. Known: {sorted(_PLOT_AMBIENT)}."
        )

    raw = _inspect.getsource(fn)
    dedented = _textwrap.dedent(raw)
    tree = _ast.parse(dedented)
    fdef = next(
        (n for n in tree.body
         if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))),
        None,
    )
    if fdef is None or not fdef.body:
        raise ValueError("@plot: could not locate function body in source")
    # AST lineno is 1-indexed; the first body statement's line is where we
    # slice the original (dedented) source. Slice-then-dedent preserves the
    # user's formatting + comments (ast.unparse would strip them).
    lines = dedented.splitlines()
    body = "\n".join(lines[fdef.body[0].lineno - 1:])
    return _textwrap.dedent(body).rstrip() + "\n"


def _build_plot_config(
    *,
    source: str,
    sweep_uuids: list[str] | None,
    scope: str,
    figsize: tuple[float, float] | None,
    dpi: int | None,
) -> dict:
    """Compile-validate the source and return a config dict matching the
    code_plot schema the UI editor produces."""
    import textwrap as _textwrap
    if scope not in ("sweep", "per_run"):
        raise ValueError(f"scope must be 'sweep' or 'per_run', got {scope!r}")
    body = _textwrap.dedent(source).strip("\n") + "\n"
    try:
        compile(body, "<sdk_plot>", "exec")
    except SyntaxError as e:
        raise SyntaxError(
            f"plot source failed to compile: {e.msg} (line {e.lineno})"
        ) from e
    cfg: dict = {
        "plot_type":   "code_plot",
        "source":      body,
        "sweep_uuids": sweep_uuids,
        "scope":       scope,
    }
    if figsize is not None: cfg["figsize"] = [float(figsize[0]), float(figsize[1])]
    if dpi is not None:     cfg["dpi"] = int(dpi)
    return cfg


def _plot_decorator(add_plot_fn: Callable, default_kwargs: dict | None = None):
    """Build a @plot decorator that calls the bound add_plot_fn with the
    extracted body. Supports both `@x.plot` (bare) and `@x.plot(name=...)`
    (factory)."""
    def factory(name=None, **kwargs):
        # @x.plot used bare on a function: `name` is the function itself.
        if callable(name) and not isinstance(name, str):
            fn = name
            body = _extract_plot_body(fn)
            add_plot_fn(fn.__name__, source=body, **(default_kwargs or {}))
            return fn
        # @x.plot(name="…", scope="…", …)
        def deco(fn: Callable) -> Callable:
            body = _extract_plot_body(fn)
            add_plot_fn(name or fn.__name__, source=body,
                        **{**(default_kwargs or {}), **kwargs})
            return fn
        return deco
    return factory


class Sweep:
    """A named collection of runs over a parameter space."""

    def __init__(
        self,
        sweep_id: int,
        store: Store,
        array_store: ArrayStore,
        resource_store: ResourceStore,
        catalogue_path: Path | None = None,
    ) -> None:
        self._id = sweep_id
        self._store = store
        self._array_store = array_store
        self._resource_store = resource_store
        self._catalogue_path = catalogue_path
        self._extractors: list[ExtractorDef] = []

    @property
    def id(self) -> int:
        return self._id

    # ── Extractor registration ────────────────────────────────────────────

    def add_extractor(
        self,
        observable: str,
        resource: str,
        fn: Callable[[Path], Any],
    ) -> None:
        """Register a function that extracts an observable from an attached resource.

        Args:
            observable: name of a declared observable (must exist in this sweep).
            resource:   resource name (or resource_type) to match against.
            fn:         callable that receives an absolute Path and returns a scalar
                        or numpy array compatible with the observable's dtype.
        """
        self._extractors.append(ExtractorDef(observable=observable, resource_name=resource, fn=fn))

    def add_visualizer(
        self,
        observable: str,
        resource: str,
        fn: Callable[[Path], Any],
    ) -> None:
        """Register a function that generates a visual observable from an attached resource.

        Works identically to add_extractor — the observable's dtype (image, video)
        determines how the return value is stored.

        Args:
            observable: name of a declared image/video observable.
            resource:   resource name (or resource_type) to read.
            fn:         callable that receives an absolute Path and returns a
                        PIL.Image, np.ndarray, Path, bytes, or list thereof.
        """
        self._extractors.append(ExtractorDef(observable=observable, resource_name=resource, fn=fn))

    def extractor(self, *, observable: str, resource: str) -> Callable:
        """Decorator equivalent of :meth:`add_extractor`. Sugar — same shape, real
        function names + docstrings instead of inline lambdas::

            @sweep.extractor(observable="result.energy", resource="trajectory.h5")
            def final_energy(path):
                import h5py
                with h5py.File(path) as f:
                    return float(f["E"][-1])
        """
        def deco(fn: Callable[[Path], Any]) -> Callable:
            self.add_extractor(observable, resource, fn)
            return fn
        return deco

    def visualizer(self, *, observable: str, resource: str) -> Callable:
        """Decorator equivalent of :meth:`add_visualizer`. The decorated function
        returns image data (PIL.Image, ndarray, Path, bytes, or a list thereof)::

            @sweep.visualizer(observable="result.attractor", resource="trajectory.h5")
            def attractor_png(path):
                import h5py, matplotlib.pyplot as plt
                ...
                return fig_to_bytes(fig)
        """
        def deco(fn: Callable[[Path], Any]) -> Callable:
            self.add_visualizer(observable, resource, fn)
            return fn
        return deco

    def runs(self) -> list:
        """All Run rows in this sweep."""
        return self._store.list_runs(self._id)

    # ── Descriptions ──────────────────────────────────────────────────────

    def describe_parameter(self, name: str, text: str) -> None:
        """Set the free-text description for one parameter on this sweep.
        Appears as a hover tooltip on the runs-table column header and
        feeds the LLM's text search."""
        row = self._store.get_sweep(self._id)
        if row is None:
            raise RuntimeError(f"Sweep {self._id} not found")
        descs = {**(row.parameter_descriptions or {}), name: text}
        self._store.update_sweep_parameter_descriptions(self._id, descs)

    def describe_parameters(self, descriptions: dict[str, str]) -> None:
        """Bulk set per-parameter descriptions. Merges with any existing
        entries; pass {} to clear via :meth:`clear_parameter_descriptions`."""
        row = self._store.get_sweep(self._id)
        if row is None:
            raise RuntimeError(f"Sweep {self._id} not found")
        merged = {**(row.parameter_descriptions or {}), **descriptions}
        self._store.update_sweep_parameter_descriptions(self._id, merged)

    def clear_parameter_descriptions(self) -> None:
        self._store.update_sweep_parameter_descriptions(self._id, {})

    def describe_observable(self, name: str, text: str) -> None:
        """Set the description of an observable visible to this sweep —
        sweep-local first, then catalogue-scoped subscription. Tooltip on
        the runs-table column header."""
        obs = self._store.get_observable_by_name(self._id, name)
        if obs is None:
            raise ValueError(
                f"Observable {name!r} not visible to sweep {self._id}. "
                "Declare it first.",
            )
        self._store.update_observable_description(obs.id, text)

    def dataframe(self) -> "pd.DataFrame":
        """Scalar table for this sweep — one row per run.

        Columns: ``run_uuid``, ``status``, every parameter, and every scalar
        observable flattened by its declared name (e.g. ``result.Cd``).
        Empty observables become NaN. Use this for production analysis
        instead of the UI plot exports::

            df = sweep.dataframe()
            df.to_csv("results.csv", index=False)
            df.to_parquet("results.parquet")
        """
        import pandas as pd
        rows = self._store.list_scalar_values_for_sweep(self._id)
        return pd.DataFrame(rows) if rows else pd.DataFrame()

    # ── Plots ─────────────────────────────────────────────────────────────

    def add_plot(
        self, name: str, *,
        source: str,
        scope: str = "sweep",
        figsize: tuple[float, float] | None = None,
        dpi:     int | None = None,
    ):
        """Register a code_plot scoped to this sweep.

        The source string runs in the server's worker pool with ambient
        names ``df``, ``ax``, ``fig``, ``plt``, ``np``, ``pd``, ``sns``,
        ``load_array`` (and ``row`` in per_run scope). Idempotent: re-runs
        upsert by ``(catalogue, name)`` so launch-script edits propagate.

        Pair with :meth:`plot` for a decorator that extracts the body of
        a real function.
        """
        sweep_row = self._store.get_sweep(self._id)
        if sweep_row is None:
            raise RuntimeError(f"Sweep {self._id} not found")
        config = _build_plot_config(
            source=source, sweep_uuids=[sweep_row.uuid],
            scope=scope, figsize=figsize, dpi=dpi,
        )
        return self._store.upsert_named_plot(
            catalogue_id=sweep_row.catalogue_id,
            name=name, config=config,
        )

    @property
    def plot(self):
        """Decorator form: function body becomes the plot source.

        Two equivalent usages::

            @sweep.plot
            def chi_vs_T(df, ax):
                ax.scatter(df["T"], df["result.chi"])

            @sweep.plot(name="χ(T)", scope="sweep", figsize=(7, 4))
            def _(df, ax, load_array):
                ...
        """
        return _plot_decorator(self.add_plot)

    # ── Run execution ─────────────────────────────────────────────────────

    @contextmanager
    def run(self, allow_dirty: bool = False, capture_output: bool = False, **parameters: Any) -> Generator[Run, None, None]:
        """Context manager for a single synchronous experiment run.

        Status goes pending → running on entry; completed on clean exit, failed on exception.
        Raises DirtyRepositoryError if the git working tree has uncommitted changes
        (pass allow_dirty=True to override).

        When capture_output=True, sys.stdout and sys.stderr are intercepted via
        _TeeWriter so that all printed output is both displayed on the terminal AND
        attached to the run record as "stdout"/"stderr" resources after the block exits.
        """
        import io as _io

        # Check the catalogue's repo (i.e. the user's research project),
        # not whatever the shell's CWD happens to be. This stops Sutra
        # from accidentally watching its OWN repo when a user runs the
        # tutorials/examples from inside the sutra checkout.
        git_info = check_clean(cwd=self._catalogue_path, allow_dirty=allow_dirty)
        provenance: dict = {
            "argv": sys.argv[:],
            "commands": [],
            "env": _capture_env(),
            **({
                "git_commit": git_info["commit"],
                "git_branch": git_info["branch"],
                "git_dirty":  git_info["dirty"],
                "git_remote": git_info.get("remote"),
            } if git_info else {}),
        }
        db_run = self._store.create_run(self._id, parameters, {})
        self._store.update_run_provenance(db_run.id, provenance)
        self._store.update_run_status(
            db_run.id, RunStatus.running, started_at=datetime.now(timezone.utc)
        )
        run_obj = Run(
            db_run.id, self._id, self._store, self._array_store,
            self._resource_store, self._extractors,
        )

        # Set up output capture if requested
        if capture_output:
            stdout_buf = _io.BytesIO()
            stderr_buf = _io.BytesIO()
            orig_stdout = sys.stdout
            orig_stderr = sys.stderr
            sys.stdout = _TeeWriter(orig_stdout, stdout_buf)
            sys.stderr = _TeeWriter(orig_stderr, stderr_buf)
        else:
            stdout_buf = stderr_buf = None
            orig_stdout = orig_stderr = None

        def _attach_output_buffers(run_id: int) -> None:
            """Store captured stdout/stderr as resources on the run."""
            if stdout_buf is None:
                return
            for buf, name, rtype in (
                (stdout_buf, "stdout", "stdout"),
                (stderr_buf, "stderr", "stderr"),
            ):
                data = buf.getvalue()
                file_hash, rel_path, file_size = self._resource_store.store_bytes(data)
                self._store.create_resource(
                    run_id=run_id,
                    name=name,
                    resource_type=rtype,
                    file_hash=file_hash,
                    rel_path=rel_path,
                    file_size=file_size,
                    mime_type="text/plain",
                    metadata={},
                )

        try:
            yield run_obj
            if capture_output:
                sys.stdout = orig_stdout
                sys.stderr = orig_stderr
            _attach_output_buffers(db_run.id)
            self._store.update_run_status(
                db_run.id, RunStatus.completed, completed_at=datetime.now(timezone.utc)
            )
        except Exception:
            if capture_output:
                sys.stdout = orig_stdout
                sys.stderr = orig_stderr
            _attach_output_buffers(db_run.id)
            self._store.update_run_status(
                db_run.id, RunStatus.failed, completed_at=datetime.now(timezone.utc)
            )
            raise

    # ── Batch execution ───────────────────────────────────────────────────

    def plan(self, configs: list[dict[str, Any]], allow_dirty: bool = False) -> list[Run]:
        """Pre-create pending Run records for all configs without executing anything.

        Raises DirtyRepositoryError if the working tree has uncommitted changes.
        Returns a list of Run objects.
        """
        git_info = check_clean(cwd=self._catalogue_path, allow_dirty=allow_dirty)
        provenance: dict = {
            "argv": sys.argv[:],
            "commands": [],
            "env": _capture_env(),
            **({
                "git_commit": git_info["commit"],
                "git_branch": git_info["branch"],
                "git_dirty":  git_info["dirty"],
                "git_remote": git_info.get("remote"),
            } if git_info else {}),
        }
        runs = []
        for params in configs:
            db_run = self._store.create_run(self._id, params, {})
            self._store.update_run_provenance(db_run.id, provenance)
            runs.append(
                Run(db_run.id, self._id, self._store, self._array_store,
                    self._resource_store, self._extractors)
            )
        return runs

    def write_run_map(self, path: str | Path, runs: list[Run]) -> Path:
        """Write a JSON run-map file so the slurm-pipeline adapter can match
        compute-node parameter combinations back to Sutra run UUIDs.

        Each entry is ``{"run_uuid": "run-...", "params": {...}}``.  The adapter
        does parameter-value matching rather than relying on array-task ordering,
        so the file order does not need to align with slurm-pipeline's
        ``itertools.product`` ordering.

        Args:
            path: destination path on NFS (parent dirs created automatically).
            runs: the list returned by ``sweep.plan()``.

        Returns:
            The resolved path that was written.
        """
        import json as _json_mod

        entries = [{"run_uuid": run.uuid, "params": run.parameters} for run in runs]
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_json_mod.dumps(entries, indent=2))
        return p

    def submit_slurm(
        self,
        user_script: str | Path,
        run_ids: list[int] | None = None,
        dry_run: bool = False,
        config: object | None = None,
    ) -> str:
        """Submit pending runs as a Slurm job array.

        Generates a wrapper script that exports SUTRA_RUN_ID / SUTRA_CATALOGUE_PATH
        for each array task, then execs the user's worker script.

        Args:
            user_script: path to a bash worker script.
            run_ids:     explicit list of run IDs; defaults to all pending runs.
            dry_run:     if True, return the generated script text instead of
                         submitting.
            config:      optional slurm-pipeline-shaped SlurmConfig. Duck-typed
                         for ``modules``, ``conda_env``, ``setup_commands``,
                         ``job_name``, and ``to_sbatch_args()``. Lets a
                         slurm-pipeline user reuse their existing config
                         instead of re-specifying the environment in the
                         worker script.

        Returns:
            Slurm job ID string, or the script text when dry_run=True.
        """
        from .slurm import generate_array_script, submit as _submit

        if run_ids is None:
            pending = self._store.list_runs_by_status(self._id, RunStatus.pending)
            run_ids = [r.id for r in pending]

        if not run_ids:
            raise ValueError("No pending runs to submit — call sweep.plan() first.")

        cat_path = self._catalogue_path or Path(".")
        script = generate_array_script(run_ids, cat_path, user_script, config=config)

        if dry_run:
            return script

        slurm_dir = cat_path / _SUTRA_DIR / "slurm"
        slurm_dir.mkdir(parents=True, exist_ok=True)
        sweep_db = self._store.get_sweep(self._id)
        sweep_uuid = sweep_db.uuid if sweep_db else f"sweep-{self._id}"
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        tmp_script = slurm_dir / f"pending_{ts}_{sweep_uuid}.sh"
        tmp_script.write_text(script)

        job_id = _submit(tmp_script)

        final_script = slurm_dir / f"{job_id}_{sweep_uuid}.sh"
        tmp_script.rename(final_script)

        for task_index, rid in enumerate(run_ids):
            db_run = self._store.get_run(rid)
            if db_run is not None:
                # Both tags matter: slurm_job_id groups the array, and
                # slurm_array_task_id is the index that lets SutraMonitorBridge
                # map a (job_id, task_index) state event back to this run.
                self._store.update_run_tags(rid, {
                    **db_run.tags,
                    "slurm_job_id":        job_id,
                    "slurm_array_task_id": str(task_index),
                })
                self._store.update_run_status(rid, RunStatus.submitted)
                prov = dict(db_run.provenance or {})
                prov["slurm_job_id"] = job_id
                prov["slurm_script"] = str(final_script)
                self._store.update_run_provenance(rid, prov)

        return job_id

    def wait_for_completion(
        self,
        poll_interval: float = 30.0,
        timeout: float | None = None,
    ) -> dict[str, int]:
        """Block until all runs in this sweep reach a terminal state.

        Polls the catalogue database every *poll_interval* seconds and returns
        once no run remains in ``pending``, ``submitted``, or ``running`` state.

        Useful on the login node after ``slurm.submit_parameter_scan()``::

            runs = sweep.plan(configs)
            sweep.write_run_map(run_map_path, runs)
            slurm.submit_parameter_scan(scan, ...)
            sweep.wait_for_completion(poll_interval=60)
            sweep.harvest()

        Args:
            poll_interval: seconds between database polls (default 30).
            timeout:       raise ``TimeoutError`` after this many seconds if
                           runs are still active.  ``None`` (default) waits
                           forever.

        Returns:
            Dict with counts: ``{"completed": N, "failed": N, "harvested": N}``.
        """
        import time

        active = (RunStatus.pending, RunStatus.submitted, RunStatus.running)
        terminal = (RunStatus.completed, RunStatus.failed, RunStatus.harvested)
        elapsed = 0.0

        while True:
            still_active = self._store.list_runs_by_status(self._id, *active)
            if not still_active:
                break
            if timeout is not None and elapsed >= timeout:
                raise TimeoutError(
                    f"sweep.wait_for_completion: {len(still_active)} run(s) still active "
                    f"after {timeout:.0f}s."
                )
            time.sleep(poll_interval)
            elapsed += poll_interval

        counts: dict[str, int] = {}
        for status in terminal:
            n = len(self._store.list_runs_by_status(self._id, status))
            if n:
                counts[status.value] = n
        return counts

    # ── Post-execution extraction ─────────────────────────────────────────

    def _collect_observable_values(
        self, run_id: int, force: bool = False,
    ) -> list[tuple[str, Any]]:
        """Read resources and call extractor functions for one run.

        Pure compute — no writes to SQLite or HDF5. Safe to call from a
        thread pool alongside other runs. By default, skip extractors
        whose observable already has a value on this run (same idempotent
        semantics as Run.extract_observables).
        """
        resources = self._store.list_resources_for_run(run_id)
        by_name = {r.name: r for r in resources}
        by_type: dict[str, list] = {}
        for r in resources:
            by_type.setdefault(r.resource_type, []).append(r)

        existing_obs_ids: set[int] = (
            set() if force else
            {v.observable_id for v in self._store.list_values_for_run(run_id)}
        )

        results: list[tuple[str, Any]] = []
        for ext in self._extractors:
            if not force:
                obs = self._store.get_observable_by_name(self._id, ext.observable)
                if obs is not None and obs.id in existing_obs_ids:
                    continue
            res = by_name.get(ext.resource_name) or (
                by_type.get(ext.resource_name, [None])[0]
            )
            if res is None:
                continue
            file_path = self._resource_store.get_path(res.file_hash)
            if not file_path.exists():
                continue
            results.append((ext.observable, ext.fn(file_path)))
        return results

    def harvest(self, force: bool = False, workers: int = 1) -> int:
        """Run registered extractors on all completed/submitted runs.

        Skips runs that already have observable values unless force=True.
        Returns the number of runs processed.

        workers controls how many extractor functions run concurrently.
        The default (workers=1) is sequential and safe on machines running
        active simulations.  Increase only when the machine has spare CPU/IO
        capacity — extractor functions on other runs will compete for the
        same cores and disk bandwidth.

        HDF5 and SQLite writes always happen on the calling thread regardless
        of workers, so there is no data-corruption risk from parallelism.
        """
        statuses = (RunStatus.completed, RunStatus.submitted, RunStatus.harvested) if force \
            else (RunStatus.completed, RunStatus.submitted)
        runs = self._store.list_runs_by_status(self._id, *statuses)

        # Map every registered extractor's observable name → observable_id so
        # we can check per-observable population (vs the older per-run "has
        # ANY value" check, which skipped runs that already had arrays/images
        # recorded inline, leaving stdout-derived scalars permanently empty).
        needed_obs_ids: set[int] = set()
        for ext in self._extractors:
            obs = self._store.get_observable_by_name(self._id, ext.observable)
            if obs is not None:
                needed_obs_ids.add(obs.id)

        eligible = []
        for db_run in runs:
            if not self._store.list_resources_for_run(db_run.id):
                continue
            if not force and needed_obs_ids:
                existing = {
                    v.observable_id
                    for v in self._store.list_values_for_run(db_run.id)
                }
                if needed_obs_ids <= existing:
                    continue   # every extractor's target already populated
            eligible.append(db_run)

        if not eligible:
            return 0

        if workers == 1 or len(eligible) == 1:
            for db_run in eligible:
                run_obj = Run(
                    db_run.id, self._id, self._store, self._array_store,
                    self._resource_store, self._extractors,
                )
                run_obj.extract_observables(force=force)
                self._store.update_run_status(db_run.id, RunStatus.harvested)
            return len(eligible)

        # Parallel phase: run extractor functions across runs concurrently.
        # Writes (SQLite + HDF5) are serialised below on the calling thread.
        future_to_run = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for db_run in eligible:
                f = pool.submit(self._collect_observable_values, db_run.id, force)
                future_to_run[f] = db_run

        processed = 0
        for future, db_run in future_to_run.items():
            try:
                results = future.result()
            except Exception as exc:
                print(
                    f"Warning: extractor error for run {db_run.id}: {exc}",
                    file=sys.stderr,
                )
                continue
            run_obj = Run(
                db_run.id, self._id, self._store, self._array_store,
                self._resource_store, self._extractors,
            )
            for obs_name, value in results:
                run_obj.record(obs_name, value)
            self._store.update_run_status(db_run.id, RunStatus.harvested)
            processed += 1
        return processed


class Catalogue:
    """Entry point for a Sutra research catalogue rooted at a directory."""

    def __init__(
        self,
        root_path: Path,
        store: Store,
        array_store: ArrayStore,
        resource_store: ResourceStore,
        catalogue_id: int,
    ) -> None:
        self.root_path = root_path
        self._store = store
        self._array_store = array_store
        self._resource_store = resource_store
        self._id = catalogue_id

    @property
    def id(self) -> int:
        return self._id

    @property
    def path(self) -> Path:
        """Filesystem root of this catalogue."""
        return self.root_path

    @classmethod
    def open(cls, path: str | Path, name: str | None = None,
             reset: bool = False) -> "Catalogue":
        """Open (or create) a catalogue at the given directory.

        reset=True deletes any existing catalogue at `path` before opening —
        convenient for tutorials and tests.
        """
        root = Path(path).resolve()
        if reset and root.exists():
            import shutil as _shutil
            _shutil.rmtree(root)
        sutra_dir = root / _SUTRA_DIR
        sutra_dir.mkdir(parents=True, exist_ok=True)

        store = Store(sutra_dir / "catalogue.db")
        array_store = ArrayStore(sutra_dir / "arrays.h5")
        resource_store = ResourceStore(sutra_dir / "resources")

        cat = store.get_catalogue_by_path(str(root))
        if cat is None:
            cat = store.create_catalogue(
                name=name or root.name, description=None, root_path=str(root)
            )
        return cls(root, store, array_store, resource_store, cat.id)

    @contextmanager
    def resume_run(self, run_id: int) -> Generator["Run", None, None]:
        """Resume an existing pending/submitted run. Sugar over Run.resume() —
        no need to thread the catalogue path through your code."""
        with Run.resume(self.root_path, run_id) as run:
            yield run

    def runs(self, sweep_id: int | None = None) -> list:
        """All Run rows in this catalogue (optionally filtered to one sweep)."""
        if sweep_id is not None:
            return self._store.list_runs(sweep_id)
        out: list = []
        for sw in self._store.list_sweeps(self._id):
            out.extend(self._store.list_runs(sw.id))
        return out

    def dataframe(self, sweep: "str | int | Sweep | None" = None) -> "pd.DataFrame":
        """Scalar table across the catalogue, optionally scoped to one sweep.

        Pass a sweep UUID, integer id, or Sweep object to narrow; omit for
        the catalogue-wide union (NaN where a column is absent from a
        sweep's schema).

            df = cat.dataframe()
            df = cat.dataframe(sweep_uuid)
            df = cat.dataframe(sweep_id)
            df.to_csv("results.csv", index=False)
        """
        import pandas as pd
        if sweep is None:
            frames = [
                pd.DataFrame(self._store.list_scalar_values_for_sweep(sw.id) or [])
                for sw in self._store.list_sweeps(self._id)
            ]
            frames = [f for f in frames if not f.empty]
            return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        if isinstance(sweep, Sweep):
            sweep_id = sweep.id
        elif isinstance(sweep, str):
            row = self._store.get_sweep_by_uuid(sweep)
            if row is None:
                raise ValueError(f"Sweep {sweep!r} not found")
            sweep_id = row.id
        else:
            sweep_id = int(sweep)
        rows = self._store.list_scalar_values_for_sweep(sweep_id)
        return pd.DataFrame(rows) if rows else pd.DataFrame()

    def add_plot(
        self, name: str, *,
        source: str,
        scope: str = "sweep",
        figsize: tuple[float, float] | None = None,
        dpi:     int | None = None,
    ):
        """Register a catalogue-wide code_plot (auto-includes every sweep).

        Use this for cross-sweep dashboards. ``sweep_uuids = None`` lets
        the server pull the full sweep pool at render time, so adding
        sweeps later just works.
        """
        config = _build_plot_config(
            source=source, sweep_uuids=None,
            scope=scope, figsize=figsize, dpi=dpi,
        )
        return self._store.upsert_named_plot(
            catalogue_id=self._id, name=name, config=config,
        )

    @property
    def plot(self):
        """Decorator: function body becomes the catalogue-wide plot source."""
        return _plot_decorator(self.add_plot)

    def describe_observable(self, name: str, text: str, *, version: int = 1) -> None:
        """Set the description of a catalogue-scoped observable.
        Use Sweep.describe_observable for sweep-local ones."""
        obs = self._store.get_catalogue_observable(self._id, name, version=version)
        if obs is None:
            raise ValueError(f"Catalogue observable {name!r} v{version} not found")
        self._store.update_observable_description(obs.id, text)

    # ── Staleness ────────────────────────────────────────────────────────

    def mark_stale(self, uuid: str, *, propagate: bool = True) -> int:
        """Mark any artifact stale by UUID — routes by prefix
        (``run-`` / ``resource-`` / ``obsval-`` / ``nplot-``).

        With ``propagate=True`` (default), downstream artifacts in the
        lineage graph are also flagged. Returns the number of newly-stale
        artifacts including the target.
        """
        from .core.models import ArtifactKind
        target_kind, target_id = self._resolve_artifact(uuid)
        if not self._store.mark_stale(target_kind, target_id, True):
            return 0
        if not propagate:
            return 1
        return 1 + self._store.propagate_staleness(target_kind, target_id)

    def clear_stale(self, uuid: str) -> bool:
        """Un-flag a single artifact. Does NOT walk downstream — clear
        descendants individually if you need a full cascade."""
        kind, target_id = self._resolve_artifact(uuid)
        return self._store.clear_staleness(kind, target_id)

    def list_stale(self) -> list[dict]:
        """All currently-stale artifacts in this catalogue."""
        return self._store.list_stale(self._id)

    def _resolve_artifact(self, uuid: str):
        """UUID prefix → (ArtifactKind, id). Used by mark_stale/clear_stale."""
        from .core.models import ArtifactKind
        prefix_map = {
            "run-":      (ArtifactKind.run,      self._store.get_run_by_uuid),
            "resource-": (ArtifactKind.resource, self._store.get_resource_by_uuid),
            "nplot-":    (ArtifactKind.named_plot, self._store.get_named_plot),
        }
        for prefix, (kind, lookup) in prefix_map.items():
            if uuid.startswith(prefix):
                row = lookup(uuid)
                if row is None:
                    raise ValueError(f"{kind.value} {uuid!r} not found")
                return kind, row.id
        if uuid.startswith("obsval-"):
            from sqlmodel import select
            from .core.models import ObservableValue
            with self._store.session() as s:
                row = s.exec(select(ObservableValue).where(ObservableValue.uuid == uuid)).first()
                if row is None:
                    raise ValueError(f"observable_value {uuid!r} not found")
                return ArtifactKind.observable_value, row.id
        raise ValueError(
            f"unsupported UUID prefix for staleness: {uuid!r}. "
            "Use run-, resource-, obsval-, or nplot-.",
        )

    def declare_observables(self, observables: list[Observable]) -> None:
        """Declare observables at catalogue scope.

        Versioning:
          - Default version=1. If a same-named observable already exists at the
            requested version with the same dtype, it's a no-op (idempotent).
          - dtype mismatch at the same version raises — bump the version to redefine.
          - unit may change across versions (warned about in the UI later).
          - A higher version creates a new row; older versions stay queryable.
        """
        for obs in observables:
            existing = self._store.get_catalogue_observable(
                self._id, obs.name, version=obs.version,
            )
            if existing is not None:
                if existing.dtype.value != obs.dtype:
                    raise ValueError(
                        f"Observable '{obs.name}' v{obs.version} already declared "
                        f"with dtype {existing.dtype.value!r}; cannot redeclare as "
                        f"{obs.dtype!r}. Bump the version to redefine."
                    )
                if existing.unit != obs.unit:
                    raise ValueError(
                        f"Observable '{obs.name}' v{obs.version} already declared "
                        f"with unit {existing.unit!r}; cannot redeclare as "
                        f"{obs.unit!r}. Bump the version to change units."
                    )
                continue
            # New version (or first-ever declaration) for this name.
            self._store.create_observable(
                catalogue_id=self._id,
                sweep_id=None,
                name=obs.name,
                stage=obs.stage,
                dtype=obs.dtype,
                unit=obs.unit,
                description=obs.description,
                version=obs.version,
            )

    def list_observables(self) -> list:
        """All catalogue-scoped observables in this catalogue."""
        return self._store.list_catalogue_observables(self._id)

    # ── Studies ───────────────────────────────────────────────────────────

    def create_study(
        self, name: str, description: str | None = None,
        tags: dict | None = None,
        sweeps: list["Sweep"] | None = None,
    ) -> "Study":
        """Create a study — a coordinated grouping of sweeps.

        Pass `sweeps=[a, b]` to populate it in one call instead of looping
        add_sweep().
        """
        row = self._store.create_study(self._id, name, description, tags)
        study = Study(row.id, self._store)
        for sw in (sweeps or []):
            study.add_sweep(sw)
        return study

    def get_study(self, study_id: int | str) -> "Study | None":
        if isinstance(study_id, str):
            row = self._store.get_study_by_uuid(study_id)
        else:
            row = self._store.get_study(study_id)
        return Study(row.id, self._store) if row is not None else None

    def list_studies(self) -> list:
        return self._store.list_studies(self._id)

    def create_sweep(
        self,
        name: str,
        parameters: dict[str, list],
        observables: list[Observable | str],
        description: str | None = None,
        tags: dict | None = None,
        extractors: dict[str, tuple[str, Callable[[Path], Any]]] | None = None,
        parameter_descriptions: dict[str, str] | None = None,
    ) -> Sweep:
        """Declare a new parameter sweep with its observable quantities.

        Each entry in `observables` is either:
          - a string: references a catalogue-scoped observable by name. Auto-promoted
            if not yet declared at catalogue scope (a soft warning when introspected).
          - an Observable() instance: created as sweep-local (this sweep only).

        `parameter_descriptions` is an optional ``{name: free-text}`` mapping.
        Entries surface as hover tooltips on the runs-table column headers
        and feed the LLM's text search.
        """
        sweep_db = self._store.create_sweep(
            catalogue_id=self._id,
            name=name,
            description=description,
            parameter_schema={k: list(v) for k, v in parameters.items()},
            tags=tags or {},
            parameter_descriptions=parameter_descriptions or {},
        )
        for entry in observables:
            if isinstance(entry, str):
                # Catalogue-scoped reference: subscribe; auto-promote if unknown.
                existing = self._store.get_catalogue_observable(self._id, entry)
                if existing is None:
                    existing = self._store.create_observable(
                        catalogue_id=self._id, sweep_id=None,
                        name=entry, stage="result", dtype="scalar",
                        unit=None, description=None,
                    )
                self._store.subscribe_sweep_to_observable(sweep_db.id, existing.id)
            else:
                # Sweep-local Observable instance.
                self._store.create_observable(
                    catalogue_id=self._id,
                    sweep_id=sweep_db.id,
                    name=entry.name,
                    stage=entry.stage,
                    dtype=entry.dtype,
                    unit=entry.unit,
                    description=entry.description,
                )
        sweep = Sweep(
            sweep_db.id, self._store, self._array_store,
            self._resource_store, catalogue_path=self.root_path,
        )
        for obs_name, (res_name, fn) in (extractors or {}).items():
            sweep.add_extractor(obs_name, res_name, fn)
        return sweep

    def get_sweep(self, sweep_id: int) -> Sweep:
        return Sweep(
            sweep_id, self._store, self._array_store,
            self._resource_store, catalogue_path=self.root_path,
        )

    def list_sweeps(self):
        return self._store.list_sweeps(self._id)

    # ── Lineage ───────────────────────────────────────────────────────────

    def add_resource(
        self,
        name: str,
        source_path: str | Path,
        resource_type: str = "library",
        mime_type: str | None = None,
        metadata: dict | None = None,
        copy: bool = True,
        derived_from: list[int] | None = None,
    ):
        """Add a library resource — a file artifact not tied to any producing run.

        Library resources are inputs that runs *consume* (call run.use_resource on the
        returned resource.id). Pass derived_from to record this resource as derived
        from existing parent resources (e.g., a mesh derived from a geometry).
        """
        src = Path(source_path)
        if copy:
            file_hash, rel_path, file_size = self._resource_store.store(src)
            return self._store.create_resource(
                run_id=None, name=name, resource_type=resource_type,
                file_hash=file_hash, rel_path=rel_path, file_size=file_size,
                mime_type=mime_type, metadata=metadata or {},
                stored=True, abs_path=None,
                derived_from=derived_from,
            )
        else:
            file_hash, abs_str, file_size = self._resource_store.register(src)
            return self._store.create_resource(
                run_id=None, name=name, resource_type=resource_type,
                file_hash=file_hash, rel_path="", file_size=file_size,
                mime_type=mime_type, metadata=metadata or {},
                stored=False, abs_path=abs_str,
                derived_from=derived_from,
            )

    def lineage(
        self,
        kind: str | ArtifactKind,
        id: int,
        direction: str = "down",
        max_depth: int = 50,
        relations: list[str] | None = None,
    ) -> list[dict]:
        """Walk the lineage graph from an artifact.

        kind is one of 'run', 'resource', 'observable_value', 'named_plot'.
        direction='down' walks parent→child; 'up' walks child→parent.
        Returns a flat list of dicts ordered by BFS depth.
        """
        k = ArtifactKind(kind) if isinstance(kind, str) else kind
        return self._store.lineage(k, id, direction=direction,
                                   max_depth=max_depth, relations=relations)

    def list_stale(self, kinds: list[str] | None = None) -> list[dict]:
        """List all stale artifacts in this catalogue."""
        kind_enums = [ArtifactKind(k) for k in kinds] if kinds else None
        return self._store.list_stale(self._id, kinds=kind_enums)

    def mark_resource_stale(self, resource_id: int) -> int:
        """Mark all artifacts downstream of a resource as stale.

        Use when a library resource has been replaced or its meaning changed.
        Returns the number of artifacts newly marked stale.
        """
        return self._store.propagate_staleness(ArtifactKind.resource, resource_id)

    def replace_resource(
        self, resource_id: int, new_path: str | Path,
        *, copy: bool = True,
    ) -> dict:
        """Replace the file backing a resource. Returns the count of newly stale
        downstream artifacts.

        The resource's identity (id, name, type, edges) is preserved. Only
        file_hash / rel_path / file_size are updated. All downstream artifacts
        (anything reachable via the lineage graph) are flagged as stale.

        The old file is removed from disk if no other resource references it.
        """
        existing = self._store.get_resource(resource_id)
        if existing is None:
            raise ValueError(f"Resource {resource_id} not found")
        old_hash = existing.file_hash

        src = Path(new_path)
        if copy:
            new_hash, new_rel, new_size = self._resource_store.store(src)
            updated = self._store.update_resource_file(
                resource_id, file_hash=new_hash, rel_path=new_rel,
                file_size=new_size, stored=True, abs_path=None,
            )
        else:
            new_hash, abs_str, new_size = self._resource_store.register(src)
            updated = self._store.update_resource_file(
                resource_id, file_hash=new_hash, rel_path="",
                file_size=new_size, stored=False, abs_path=abs_str,
            )

        n_stale = self._store.propagate_staleness(ArtifactKind.resource, resource_id)

        # Clean up the old file if no other resource references it.
        if old_hash != new_hash and existing.stored:
            other = self._store.get_resource_by_hash(old_hash)
            if other is None:
                self._resource_store.delete_file(old_hash)

        return {
            "resource_id": resource_id,
            "old_hash": old_hash,
            "new_hash": new_hash,
            "stale_artifacts": n_stale,
            "updated": updated,
        }

    # ── Deletion ──────────────────────────────────────────────────────────

    def delete_resource(self, resource_id: int) -> None:
        """Delete a resource record. Deletes the stored file if no other runs reference it."""
        fhash, should_delete = self._store.delete_resource(resource_id)
        if should_delete and fhash:
            self._resource_store.delete_file(fhash)

    def delete_run(self, run_id: int) -> None:
        """Delete a run and all its observable values and resources.

        Stored resource files are deleted only when no other run references them.
        Array observable data in the HDF5 store is also removed.
        """
        safe_hashes = self._store.delete_run(run_id)
        self._array_store.delete_run(run_id)
        for fhash in safe_hashes:
            self._resource_store.delete_file(fhash)

    def delete_sweep(self, sweep_id: int) -> None:
        """Delete a sweep and all its runs, observables, values, and resources."""
        run_ids, safe_hashes = self._store.delete_sweep(sweep_id)
        for rid in run_ids:
            self._array_store.delete_run(rid)
        for fhash in safe_hashes:
            self._resource_store.delete_file(fhash)
