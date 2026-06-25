"""End-to-end render + promote-to-observable for code_plots.

Spawns the worker pool (matplotlib) on first render, so the first test
is slow; subsequent ones reuse the same pool and run in <100ms each.
"""
from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from sutra import Catalogue, Observable
from sutra.api.app import create_app


@pytest.fixture
def cat(tmp_path):
    """Catalogue with two runs + one scalar + one 1-D array observable."""
    import numpy as np
    c = Catalogue.open(tmp_path / "cat", reset=True)
    c.declare_observables([
        Observable("result.x",     dtype="scalar"),
        Observable("result.trace", dtype="array_1d"),
    ])
    sw = c.create_sweep(
        name="scan",
        parameters={"a": [0.1, 0.5]},
        observables=["result.x", "result.trace"],
    )
    for a in (0.1, 0.5):
        with sw.run(a=a) as r:
            r.record("result.x",     float(a * 2))
            r.record("result.trace", np.arange(8, dtype=float))
    return c


@pytest.fixture
def client(cat):
    app = create_app(cat.path)
    with TestClient(app) as c:
        yield c


def _make_code_plot(cat, *, name: str, source: str, scope: str = "sweep") -> str:
    sw = cat._store.list_sweeps(cat._id)[0]
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name=name,
        config={"plot_type": "code_plot", "source": source,
                "sweep_uuids": [sw.uuid], "scope": scope},
    )
    return plot.uuid


# ── /render — happy path + caching ─────────────────────────────────────


def test_render_returns_png_with_etag_and_stdout(client, cat):
    plot_uuid = _make_code_plot(cat, name="ok", source=(
        'print("rendering")\n'
        'ax.scatter(df["a"], df["result.x"])\n'
    ))
    resp = client.get(f"/api/named-plots/{plot_uuid}/render")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert resp.headers.get("ETag", "").startswith('W/"')
    # X-Code-Plot-Stdout is base64 of captured stdout — must decode + match.
    encoded = resp.headers["X-Code-Plot-Stdout"]
    decoded = base64.b64decode(encoded).decode()
    assert "rendering" in decoded


def test_render_is_cached_by_etag(client, cat):
    plot_uuid = _make_code_plot(cat, name="cached",
                                source='ax.scatter([0,1],[0,1])\n')
    a = client.get(f"/api/named-plots/{plot_uuid}/render")
    b = client.get(f"/api/named-plots/{plot_uuid}/render")
    assert a.headers["ETag"] == b.headers["ETag"]
    assert a.content == b.content


def test_render_rejects_non_code_plot(client, cat):
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="legacy",
        config={"plot_type": "scatter", "x": "p:a", "y": "o:result.x"},
    )
    resp = client.get(f"/api/named-plots/{plot.uuid}/render")
    assert resp.status_code == 400


def test_render_404_for_unknown_uuid(client):
    resp = client.get("/api/named-plots/nplot-does-not-exist/render")
    assert resp.status_code == 404


# ── /render-preview — unsaved edits + per-run scope ────────────────────


def test_preview_runs_arbitrary_source_without_saving(client, cat):
    plot_uuid = _make_code_plot(cat, name="preview", source="pass\n")
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/render-preview",
        json={
            "source": 'ax.bar([0,1,2], [1,2,3])\n',
            "sweep_uuids": None,
            "figsize": [4.0, 3.0],
            "dpi": 100,
        },
    )
    assert resp.status_code == 200
    assert resp.content.startswith(b"\x89PNG")


def test_preview_surfaces_compile_error_as_422(client, cat):
    plot_uuid = _make_code_plot(cat, name="syntax", source="pass\n")
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/render-preview",
        json={
            "source": "ax.scatter(",          # truncated → SyntaxError
            "sweep_uuids": None,
            "figsize": [3.0, 2.0], "dpi": 80,
        },
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert "Syntax" in detail["message"] or "syntax" in detail["message"].lower()


def test_preview_surfaces_runtime_error_as_422_with_line_no(client, cat):
    plot_uuid = _make_code_plot(cat, name="runtime", source="pass\n")
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/render-preview",
        json={
            "source": "print('hi')\nax.scatter(does_not_exist, [0])\n",
            "sweep_uuids": None,
            "figsize": [3.0, 2.0], "dpi": 80,
        },
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert "NameError" in detail["message"]
    assert detail["line_no"] == 2                  # the bad line
    assert "hi" in detail["stdout"]                 # print fired before NameError


def test_preview_per_run_scope_narrows_to_one_row(client, cat):
    sw = cat._store.list_sweeps(cat._id)[0]
    runs = cat._store.list_runs(sw.id)
    focal = runs[0]
    plot_uuid = _make_code_plot(cat, name="per-run", source="pass\n",
                                scope="per_run")
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/render-preview",
        json={
            "source": 'print(f"rows={len(df)}")\nax.plot([0,1],[0,1])\n',
            "sweep_uuids": [sw.uuid],
            "figsize": [3.0, 2.0], "dpi": 80,
            "run_uuid": focal.uuid,
        },
    )
    assert resp.status_code == 200
    stdout = base64.b64decode(resp.headers["X-Code-Plot-Stdout"]).decode()
    assert "rows=1" in stdout                       # per-run narrowed correctly


# ── /promote-to-observable ─────────────────────────────────────────────


def test_promote_attaches_image_observable_to_each_run(client, cat):
    sw = cat._store.list_sweeps(cat._id)[0]
    plot_uuid = _make_code_plot(
        cat, name="promote", scope="per_run",
        source=(
            'row = df.iloc[0]\n'
            'ax.plot([0, 1], [0, row.a])\n'
            'ax.set_title(f"a={row.a}")\n'
        ),
    )
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/promote-to-observable",
        json={"sweep_uuid": sw.uuid, "observable_name": "result.thumb"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["rendered"] == 2
    assert data["failed"] == 0
    # The new image observable now appears on the sweep.
    obs_names = {o.name for o in cat._store.list_observables(sw.id)}
    assert "result.thumb" in obs_names


def test_promote_rejects_empty_source(client, cat):
    plot_uuid = _make_code_plot(cat, name="empty", source="")
    sw = cat._store.list_sweeps(cat._id)[0]
    resp = client.post(
        f"/api/named-plots/{plot_uuid}/promote-to-observable",
        json={"sweep_uuid": sw.uuid, "observable_name": "result.x"},
    )
    assert resp.status_code == 400


def test_promote_rejects_non_code_plot(client, cat):
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="legacy",
        config={"plot_type": "scatter"},
    )
    sw = cat._store.list_sweeps(cat._id)[0]
    resp = client.post(
        f"/api/named-plots/{plot.uuid}/promote-to-observable",
        json={"sweep_uuid": sw.uuid, "observable_name": "result.x"},
    )
    assert resp.status_code == 400
