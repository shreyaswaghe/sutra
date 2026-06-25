"""PEP 578 audit-hook enforcement for code_plot. Runs the worker pool — slow
on first call (matplotlib import) but only needs a couple of cases."""
from __future__ import annotations

import pytest

from sutra.api import plot_exec


def _render(script: str):
    return plot_exec.render_code_plot(
        script=script,
        df_records=[{"run_uuid": "run-x", "status": "completed"}],
        array_keys_by_obs={},
        array_store_path="",
        figsize=(3.0, 2.0),
        dpi=80,
    )


def test_subprocess_blocked():
    with pytest.raises(plot_exec.CodePlotError) as exc:
        _render("import subprocess; subprocess.run(['echo', 'hi'])")
    assert "subprocess.Popen" in str(exc.value)


def test_socket_blocked():
    with pytest.raises(plot_exec.CodePlotError) as exc:
        _render(
            "import socket\n"
            "s = socket.socket()\n"
            "s.connect(('127.0.0.1', 1))\n"
        )
    assert "socket.connect" in str(exc.value)


def test_ctypes_dlopen_blocked():
    with pytest.raises(plot_exec.CodePlotError) as exc:
        _render("import ctypes; ctypes.CDLL('libc.so.6')")
    # Either ctypes.dlopen (linux) or LoadLibrary (windows) — both blocked.
    msg = str(exc.value)
    assert "ctypes" in msg


def test_benign_script_renders():
    # No banned events. Should produce a PNG.
    png, _stdout = _render(
        "ax.plot([0, 1, 2], [0, 1, 4])\n"
        "ax.set_title('ok')\n"
    )
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
