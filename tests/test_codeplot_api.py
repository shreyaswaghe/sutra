"""HTTP coverage for code_plot endpoints introduced post-pivot:

  * POST /api/codeplot/complete   — jedi-backed autocomplete
  * GET  /api/named-plots/{uuid}/schema   — incl. empty-scope fallback
  * GET  /api/sweeps/{uuid}/named-plots   — used by the sweep context menu
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from sutra import Catalogue, Observable
from sutra.api.app import create_app


@pytest.fixture
def cat(tmp_path):
    """One sweep, two runs, one scalar observable + one array_1d observable."""
    import numpy as np
    c = Catalogue.open(tmp_path / "cat", reset=True)
    c.declare_observables([
        Observable("result.energy", dtype="scalar"),
        Observable("result.trace",  dtype="array_1d"),
    ])
    sw = c.create_sweep(
        name="alpha_scan",
        parameters={"alpha": [0.1, 0.5], "seed": [1]},
        observables=["result.energy", "result.trace"],
    )
    for alpha in (0.1, 0.5):
        with sw.run(alpha=alpha, seed=1) as r:
            r.record("result.energy", float(alpha**2))
            r.record("result.trace",  np.arange(10, dtype=float))
    return c


@pytest.fixture
def client(cat):
    app = create_app(cat.path)
    with TestClient(app) as c:
        yield c


# ── /api/codeplot/complete (jedi) ──────────────────────────────────────


def test_complete_resolves_df_method(client):
    """`df.gr…` should suggest `groupby` — jedi sees the DataFrame because
    the prelude types `df = pd.DataFrame({col: [0.0], ...})`."""
    resp = client.post("/api/codeplot/complete", json={
        "source": "df.gr",
        "line":   1,
        "column": 5,
        "df_columns":        ["alpha", "seed", "result.energy"],
        "array_observables": [],
    })
    assert resp.status_code == 200
    names = [c["label"] for c in resp.json()["completions"]]
    assert "groupby" in names


def test_complete_resolves_axes_method(client):
    resp = client.post("/api/codeplot/complete", json={
        "source": "ax.set_x",
        "line":   1,
        "column": 8,
        "df_columns":        [],
        "array_observables": [],
    })
    names = [c["label"] for c in resp.json()["completions"]]
    # Several `set_x*` methods on matplotlib Axes — pick the most likely.
    assert any(n.startswith("set_x") for n in names)


def test_complete_empty_on_partial_syntax(client):
    """Half-typed source must not 500 — jedi may parse-error; we return
    an empty list (the editor stays responsive)."""
    resp = client.post("/api/codeplot/complete", json={
        "source": "if x:\n    df.",
        "line":   2,
        "column": 7,
        "df_columns":        ["a"],
        "array_observables": [],
    })
    assert resp.status_code == 200
    assert "completions" in resp.json()


# ── /api/named-plots/{uuid}/schema fallback ────────────────────────────


def test_schema_returns_columns_for_scoped_plot(client, cat):
    sw_row = cat._store.list_sweeps(cat._id)[0]
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="scoped",
        config={"plot_type": "code_plot", "source": "",
                "sweep_uuids": [sw_row.uuid], "scope": "sweep"},
    )
    schema = client.get(f"/api/named-plots/{plot.uuid}/schema").json()
    assert "alpha" in schema["df_columns"]
    assert schema["n_runs"] == 2


def test_schema_runs_carry_params_for_picker(client, cat):
    """Per-run picker dropdown needs param values per run, not just uuids."""
    sw_row = cat._store.list_sweeps(cat._id)[0]
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="picker",
        config={"plot_type": "code_plot", "source": "",
                "sweep_uuids": [sw_row.uuid], "scope": "per_run"},
    )
    schema = client.get(f"/api/named-plots/{plot.uuid}/schema").json()
    runs = schema["runs"]
    assert len(runs) == 2
    # Each row carries uuid + sweep_uuid + a params dict scoped to the
    # sweep's declared parameter keys (alpha + seed, not result.*).
    for r in runs:
        assert r["uuid"].startswith("run-")
        assert r["sweep_uuid"] == sw_row.uuid
        assert set(r["params"]) <= {"alpha", "seed"}
        assert "alpha" in r["params"]


def test_schema_fallback_when_scope_is_empty(client, cat):
    """A plot with sweep_uuids=[] (no curation) should fall back to the
    catalogue-wide column union so the editor has SOMETHING to complete
    against. n_runs stays 0 — render path semantics are unchanged."""
    plot = cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="empty_scope",
        config={"plot_type": "code_plot", "source": "",
                "sweep_uuids": [], "scope": "sweep"},
    )
    schema = client.get(f"/api/named-plots/{plot.uuid}/schema").json()
    assert "alpha" in schema["df_columns"]              # fallback fired
    assert "result.trace" in schema["array_observables"]
    assert schema["n_runs"] == 0                        # render scope intact


# ── /api/sweeps/{uuid}/named-plots — context menu ──────────────────────


def test_sweep_named_plots_returns_associated_plots(client, cat):
    sw_row = cat._store.list_sweeps(cat._id)[0]
    cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="A",
        config={"plot_type": "code_plot", "source": "",
                "sweep_uuids": [sw_row.uuid], "scope": "sweep"},
    )
    # An unrelated plot scoped elsewhere — must NOT appear.
    cat._store.upsert_named_plot(
        catalogue_id=cat._id, name="B",
        config={"plot_type": "code_plot", "source": "",
                "sweep_uuids": ["sweep-nonexistent"], "scope": "sweep"},
    )
    plots = client.get(f"/api/sweeps/{sw_row.uuid}/named-plots").json()
    names = {p["name"] for p in plots}
    assert "A" in names
    assert "B" not in names


def test_sweep_named_plots_unknown_sweep_404(client):
    resp = client.get("/api/sweeps/sweep-not-real/named-plots")
    assert resp.status_code == 404
