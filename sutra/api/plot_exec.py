"""Execution engine for code_plot named plots — matplotlib/seaborn scripts
that render to a PNG.

The script body is plain Python. It runs inside a ProcessPoolExecutor worker
(forced ``matplotlib.use("Agg")``) with these locals pre-populated:

  df            pandas.DataFrame  — one row per run in scope, columns:
                run_uuid, status, sweep_uuid, sweep_name, bookmarked,
                is_stale, created_at, completed_at, notes, plus all
                params + scalar observables flattened. Cross-sweep scope
                takes the union of columns (NaN where absent).
  load_array    Callable[[str], ndarray|list[ndarray]] — fetch an array
                observable across all runs in scope. Rows align with df.
                Returns (n, T) when shapes match, list[ndarray] otherwise.
  fig, ax       Pre-created via plt.subplots(figsize, dpi). User may
                replace fig.
  plt, sns, np, pd  — convenience imports.

A PEP 578 audit hook is active during the `exec` of the user script and
raises ``PermissionError`` on a small deny-list of dangerous events
(subprocess, sockets, os.exec*, urllib.Request, ctypes.dlopen, …). It is a
backstop, not a sandbox — the script still runs in-process as the server
user. Treat it as the line of defence between "user fumble" and "data
exfil"; not between "user" and "kernel".

Errors surface as ``CodePlotError`` carrying message + traceback so the UI
can show the failure inline.
"""
from __future__ import annotations

import hashlib
import json
import sys as _sys
import traceback as _tb
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor, TimeoutError as _Timeout
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# ── PEP 578 audit hook ────────────────────────────────────────────────────────
#
# The hook is process-global and installed at module import. It only enforces
# while `_GUARD_ACTIVE` is True — flipped on right before exec()-ing the user
# script, off in finally. So:
#   - main server process: hook is installed but never enforces (guard stays
#     False), cost is one Python function call per audit event in CPython.
#   - worker process: hook enforces only during the user-script window;
#     matplotlib/numpy/pandas imports that happen earlier in _worker_render
#     run with the guard off and are not affected.
#
# Audit hooks cannot be removed once added (PEP 578). We accept that.

_GUARD_ACTIVE = False

# Names of events to deny. CPython emits one event per family — e.g. all
# os.exec* variants emit "os.exec"; subprocess.run/check_output both go via
# subprocess.Popen. Keeping the set short and conservative; a real sandbox
# would also block file writes outside an allowlist, but matplotlib's font
# cache + savefig-to-buffer makes that messy. Filesystem reads/writes still
# show up in the audit log via `audit_log()` after the fact.
_DENIED_EVENTS = frozenset({
    "subprocess.Popen",
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawnv",
    "socket.connect",
    "socket.bind",
    "urllib.Request",
    "ctypes.dlopen",
    "ctypes.LoadLibrary",
    "winreg.OpenKey",
})


def _audit_hook(event: str, args: tuple) -> None:
    # Fast path: no-op when not actively executing a user script.
    if not _GUARD_ACTIVE:
        return
    if event in _DENIED_EVENTS:
        raise PermissionError(
            f"code_plot policy: event {event!r} is blocked"
        )


_sys.addaudithook(_audit_hook)

# Module-level pool — created lazily on first render so a server that never
# loads a code_plot doesn't pay matplotlib's import cost.
_POOL: ProcessPoolExecutor | None = None
_MAX_WORKERS = 2
_MAX_TASKS_PER_CHILD = 20
_RENDER_TIMEOUT_S = 30.0


# ── Errors ────────────────────────────────────────────────────────────────────

@dataclass
class CodePlotError(Exception):
    """A code_plot script failed at compile or runtime.

    The traceback is captured as a string so it round-trips through the
    process boundary and the HTTP layer cleanly. `stdout` carries any
    `print()` output produced *before* the exception fired — useful for
    debugging."""
    message: str
    traceback: str
    line_no: int | None = None
    stdout: str = ""

    def __str__(self) -> str:
        return self.message


# ── Public surface ────────────────────────────────────────────────────────────

@dataclass
class PlotScope:
    """What runs a code_plot sees. None sweep_uuids = every sweep in the
    catalogue."""
    sweep_uuids: list[str] | None
    figsize:     tuple[float, float] = (6.0, 4.0)
    dpi:         int = 140


def render_code_plot(
    *,
    script: str,
    df_records: list[dict],
    array_keys_by_obs: dict[str, list[str | None]],
    array_store_path: str,
    figsize: tuple[float, float],
    dpi: int,
) -> tuple[bytes, str]:
    """Render in a worker process. Returns (PNG bytes, captured stdout).

    Raises CodePlotError on script failure; raises TimeoutError if the
    worker exceeds _RENDER_TIMEOUT_S."""
    pool = _get_pool()
    fut = pool.submit(
        _worker_render,
        script, df_records, array_keys_by_obs, array_store_path, figsize, dpi,
    )
    try:
        result = fut.result(timeout=_RENDER_TIMEOUT_S)
    except _Timeout:
        # Kill the worker so it can't keep eating CPU. Pool replaces it.
        _shutdown_pool()
        raise CodePlotError(
            message=f"render timed out after {_RENDER_TIMEOUT_S:.0f}s",
            traceback="",
            line_no=None,
        )
    if isinstance(result, _WorkerError):
        # Worker captured stdout even before the exception — useful for
        # debugging.
        raise CodePlotError(
            message=result.message,
            traceback=result.traceback,
            line_no=result.line_no,
            stdout=result.stdout,
        )
    return result


def shutdown() -> None:
    """Tear the pool down — call on server shutdown."""
    _shutdown_pool()


# ── Audit log ────────────────────────────────────────────────────────────────

def audit_log(
    *,
    log_path: Path,
    plot_uuid: str,
    script: str,
    success: bool,
    ms: float,
    error: str | None = None,
) -> None:
    """Append a JSON line to the catalogue's code_plots.log.

    By design, code_plot scripts run as the server's user — they can read
    any file you can read. Subprocesses, sockets, ctypes.dlopen, urllib
    requests, os.system/exec* are blocked by the audit hook in this module;
    everything else falls to this log for post-hoc review."""
    import datetime
    line = json.dumps({
        "ts":         datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "plot_uuid":  plot_uuid,
        "script_sha": hashlib.sha256(script.encode()).hexdigest()[:16],
        "script_len": len(script),
        "render_ms":  round(ms, 1),
        "success":    success,
        "error":      error,
    }) + "\n"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # POSIX guarantees atomic appends for writes < PIPE_BUF (~4 KB). A
        # single JSON line stays well under that, so concurrent renders
        # don't need an explicit lock.
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        # Audit log is best-effort. A failed log line must not break the
        # render.
        pass


# ── Cache ─────────────────────────────────────────────────────────────────────

_CACHE: "OrderedDict[str, tuple[bytes, str, str]]" = OrderedDict()
_CACHE_MAX = 100


def cache_get(key: str) -> tuple[bytes, str, str] | None:
    """Returns (png, etag, stdout) on hit."""
    if key in _CACHE:
        # LRU bump
        _CACHE.move_to_end(key)
        return _CACHE[key]
    return None


def cache_put(key: str, png: bytes, etag: str, *, stdout: str = "") -> None:
    _CACHE[key] = (png, etag, stdout)
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)


def cache_key(*, script: str, sweep_uuids: list[str] | None,
              status_signature: str) -> str:
    """Deterministic key. status_signature is a hash of (run_id, status)
    pairs in scope so toggling a run from running→completed busts the cache
    without needing timestamps."""
    blob = json.dumps({
        "script":           script,
        "sweep_uuids":      sweep_uuids,
        "status_signature": status_signature,
    }, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()


def status_signature(rows: list[tuple[int, str]]) -> str:
    """rows = list of (run_id, status). Order-independent — sorted before hashing."""
    s = ",".join(f"{rid}:{st}" for rid, st in sorted(rows))
    return hashlib.sha256(s.encode()).hexdigest()


# ── Worker internals ──────────────────────────────────────────────────────────

@dataclass
class _WorkerError:
    """Carrier for an exception across the process boundary."""
    message: str
    traceback: str
    line_no: int | None
    stdout: str = ""


def _worker_render(
    script: str,
    df_records: list[dict],
    array_keys_by_obs: dict[str, list[str | None]],
    array_store_path: str,
    figsize: tuple[float, float],
    dpi: int,
) -> tuple[bytes, str] | _WorkerError:
    """The actual matplotlib-bearing function — only runs in the worker.

    Imports live here so the parent process never pays matplotlib cost.
    stdout from `print()` inside the script is captured via contextlib's
    redirect_stdout so the editor can show it next to the rendered image."""
    import contextlib
    import io as _io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    # seaborn import is optional — let the user import it if installed but
    # don't hard-fail at module load.
    try:
        import seaborn as sns
    except ImportError:
        sns = None

    import h5py

    df = pd.DataFrame(df_records)
    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
    stdout_buf = _io.StringIO()

    # Load arrays lazily inside the worker so we don't pickle them across
    # the process boundary.
    array_cache: dict[str, Any] = {}

    def load_array(obs_name: str):
        if obs_name in array_cache:
            return array_cache[obs_name]
        keys = array_keys_by_obs.get(obs_name)
        if keys is None:
            raise KeyError(
                f"Observable {obs_name!r} not loadable as array. "
                f"Known array observables in scope: {sorted(array_keys_by_obs)}"
            )
        arrays: list[np.ndarray | None] = []
        with h5py.File(array_store_path, "r") as f:
            for k in keys:
                if k is None or k not in f:
                    arrays.append(None)
                else:
                    arrays.append(f[k][()])
        # Stack only if all present + same shape — otherwise leave as list.
        present = [a for a in arrays if a is not None]
        if (
            present
            and len(present) == len(arrays)
            and all(a.shape == present[0].shape for a in present)
        ):
            stacked = np.stack(present)
            array_cache[obs_name] = stacked
            return stacked
        array_cache[obs_name] = arrays
        return arrays

    ns: dict[str, Any] = {
        "df":         df,
        "fig":        fig,
        "ax":         ax,
        "plt":        plt,
        "np":         np,
        "pd":         pd,
        "sns":        sns,
        "load_array": load_array,
        "__name__":   "__code_plot__",
        "__builtins__": __builtins__,
    }

    try:
        # Compile OUTSIDE the audit-hook guard so we don't trigger the
        # `compile` event for our own work. The guard is flipped just
        # before exec()ing the user code and back off in `finally`.
        code = compile(script, "<code_plot>", "exec")
        global _GUARD_ACTIVE
        _GUARD_ACTIVE = True
        try:
            with contextlib.redirect_stdout(stdout_buf):
                exec(code, ns)
        finally:
            _GUARD_ACTIVE = False
    except SyntaxError as e:
        plt.close(fig)
        return _WorkerError(
            message=f"SyntaxError: {e.msg}",
            traceback=_tb.format_exc(),
            line_no=e.lineno,
            stdout=stdout_buf.getvalue(),
        )
    except Exception as e:
        plt.close(fig)
        line_no = None
        tb_lines = _tb.format_exc()
        # Pull the topmost user-script line number out of the traceback.
        for frame in _tb.extract_tb(e.__traceback__):
            if frame.filename == "<code_plot>":
                line_no = frame.lineno
        return _WorkerError(
            message=f"{type(e).__name__}: {e}",
            traceback=tb_lines,
            line_no=line_no,
            stdout=stdout_buf.getvalue(),
        )

    out_fig = ns.get("fig", fig)
    buf = _io.BytesIO()
    out_fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(out_fig)
    return buf.getvalue(), stdout_buf.getvalue()


# ── Pool lifecycle ────────────────────────────────────────────────────────────

def _get_pool() -> ProcessPoolExecutor:
    global _POOL
    if _POOL is None:
        # max_tasks_per_child recycles workers periodically to bleed off
        # matplotlib global state (rcParams drift, leaked figure refs).
        # Available since Python 3.11.
        _POOL = ProcessPoolExecutor(
            max_workers=_MAX_WORKERS,
            max_tasks_per_child=_MAX_TASKS_PER_CHILD,
        )
    return _POOL


def _shutdown_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.shutdown(wait=False, cancel_futures=True)
        _POOL = None
