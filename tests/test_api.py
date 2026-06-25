"""HTTP-surface tests for the current API.

Pre-pivot tests targeted endpoints that no longer exist (POST /api/sweeps,
POST /api/runs, /api/catalogues with numeric ids). Sutra now creates
sweeps/runs via the Python SDK and exposes them through UUID-only,
single-catalogue HTTP routes. These tests populate a catalogue with the
SDK in a fixture, then exercise the live HTTP surface.
"""
from __future__ import annotations

import io
import os

import pytest
from fastapi.testclient import TestClient

from sutra import Catalogue, Observable
from sutra.api.app import create_app


@pytest.fixture(autouse=True)
def _allow_dirty():
    """Tests can't commit to the user's repo before every run."""
    os.environ["SUTRA_ALLOW_DIRTY"] = "1"
    yield
    os.environ.pop("SUTRA_ALLOW_DIRTY", None)


@pytest.fixture
def populated_catalogue(tmp_path):
    """A catalogue with one sweep + 2 runs + 1 attached resource per run."""
    cat = Catalogue.open(tmp_path / "cat", name="api-test", reset=True)
    cat.declare_observables([
        Observable("result.Cd", dtype="scalar", unit="-"),
    ])
    sw = cat.create_sweep(
        name="aero",
        parameters={"Re": [1e4, 1e5]},
        observables=["result.Cd"],
    )
    mesh = tmp_path / "mesh.txt"
    mesh.write_text("# 1000 tets\n")
    for Re in [1e4, 1e5]:
        with sw.run(Re=Re) as run:
            run.attach_resource("mesh", mesh, resource_type="mesh")
            run.record("result.Cd", 0.5 + Re / 1e6)
    return cat


@pytest.fixture
def client(populated_catalogue):
    app = create_app(populated_catalogue.path)
    with TestClient(app) as c:
        yield c


# ── Catalogue + summary ──────────────────────────────────────────────────

def test_catalogue_singular(client, populated_catalogue):
    resp = client.get("/api/catalogue")
    assert resp.status_code == 200
    assert resp.json()["name"] == populated_catalogue._store.get_catalogue(
        populated_catalogue.id
    ).name


def test_catalogue_summary(client):
    resp = client.get("/api/catalogue/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "sweeps" in data and len(data["sweeps"]) == 1
    assert data["sweeps"][0]["name"] == "aero"


# ── Sweep + run ──────────────────────────────────────────────────────────

def test_sweep_detail(client, populated_catalogue):
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    resp = client.get(f"/api/sweeps/{sw.uuid}/detail")
    assert resp.status_code == 200
    data = resp.json()
    assert data["sweep"]["uuid"] == sw.uuid
    assert len(data["runs"]) == 2
    assert all(r["scalars"]["result.Cd"] is not None for r in data["runs"])


def test_sweep_not_found(client):
    resp = client.get("/api/sweeps/sweep-does-not-exist/detail")
    assert resp.status_code == 404


def test_run_detail(client, populated_catalogue):
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    run = populated_catalogue._store.list_runs(sw.id)[0]
    resp = client.get(f"/api/runs/{run.uuid}/detail")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run"]["uuid"] == run.uuid
    assert any(v["observable_name"] == "result.Cd" for v in data["values"])


# ── Resources ────────────────────────────────────────────────────────────

def test_run_resources_lists_attached(client, populated_catalogue):
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    run = populated_catalogue._store.list_runs(sw.id)[0]
    resp = client.get(f"/api/runs/{run.uuid}/resources")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) >= 1
    mesh_row = next(r for r in rows if r["resource_type"] == "mesh")
    # _with_path enrichment carries the absolute path.
    assert mesh_row["path"].endswith("/mesh") or mesh_row["path"].endswith("/" + mesh_row["file_hash"])


def test_resource_download_streams_bytes(client, populated_catalogue):
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    run = populated_catalogue._store.list_runs(sw.id)[0]
    resources = client.get(f"/api/runs/{run.uuid}/resources").json()
    mesh = next(r for r in resources if r["resource_type"] == "mesh")
    resp = client.get(f"/api/resources/{mesh['uuid']}/download")
    assert resp.status_code == 200
    assert b"1000 tets" in resp.content


def test_resource_upload_via_uuid(client, populated_catalogue):
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    run = populated_catalogue._store.list_runs(sw.id)[0]
    payload = b"hello,world\n1,2\n"
    resp = client.post(
        f"/api/runs/{run.uuid}/resources?name=raw.csv&resource_type=output",
        files={"file": ("raw.csv", io.BytesIO(payload), "text/csv")},
    )
    assert resp.status_code == 200
    assert resp.json()["resource_type"] == "output"


def test_resource_dedup_same_bytes(client, populated_catalogue):
    # The CAS guarantees the same hash for identical bytes across runs.
    sw = populated_catalogue._store.list_sweeps(populated_catalogue.id)[0]
    runs = populated_catalogue._store.list_runs(sw.id)
    payload = b"identical-bytes"
    r1 = client.post(
        f"/api/runs/{runs[0].uuid}/resources?name=x&resource_type=blob",
        files={"file": ("x", io.BytesIO(payload), "application/octet-stream")},
    ).json()
    r2 = client.post(
        f"/api/runs/{runs[1].uuid}/resources?name=x&resource_type=blob",
        files={"file": ("x", io.BytesIO(payload), "application/octet-stream")},
    ).json()
    assert r1["file_hash"] == r2["file_hash"]


# ── Named plots ──────────────────────────────────────────────────────────

def test_named_plot_crud(client, populated_catalogue):
    create = client.post(
        "/api/named-plots",
        json={"name": "Cd vs Re", "config": {"x": "p:Re", "y": "o:result.Cd"}},
    )
    assert create.status_code == 200
    uuid = create.json()["uuid"]

    got = client.get(f"/api/named-plots/{uuid}")
    assert got.status_code == 200
    assert got.json()["name"] == "Cd vs Re"

    patched = client.patch(
        f"/api/named-plots/{uuid}",
        json={"name": "renamed"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "renamed"

    deleted = client.delete(f"/api/named-plots/{uuid}")
    assert deleted.status_code == 200


# ── Chat sessions ────────────────────────────────────────────────────────

def test_chat_sessions_crud(client):
    create = client.post(
        "/api/chat-sessions",
        json={
            "name": "exploring Cd",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert create.status_code == 200
    uuid = create.json()["uuid"]
    assert uuid.startswith("chat-")

    listed = client.get("/api/chat-sessions").json()
    assert any(s["uuid"] == uuid for s in listed)

    patched = client.patch(
        f"/api/chat-sessions/{uuid}", json={"pinned": True},
    )
    assert patched.status_code == 200
    assert patched.json()["pinned"] is True

    deleted = client.delete(f"/api/chat-sessions/{uuid}")
    assert deleted.status_code == 200


# ── Mentions typeahead ───────────────────────────────────────────────────

def test_mentions_search(client):
    resp = client.get("/api/mentions?q=aero&limit=5")
    assert resp.status_code == 200
    rows = resp.json()
    assert any(r["kind"] == "sweep" and "aero" in r["label"] for r in rows)


def test_mentions_kinds_filter(client):
    rows = client.get("/api/mentions?kinds=sweep&limit=10").json()
    assert rows and all(r["kind"] == "sweep" for r in rows)


# ── LLM tool one-shot endpoint ───────────────────────────────────────────

def test_llm_tool_set_filter_returns_ui_action(client):
    resp = client.post(
        "/api/llm/tool",
        json={"name": "set_filter", "args": {"filter": "completed"}},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["action"]["kind"] == "set_filter"
    assert data["action"]["filter"] == "completed"


def test_llm_tool_get_observable_by_name(client):
    resp = client.post(
        "/api/llm/tool",
        json={"name": "get_observable", "args": {"ident": "result.Cd"}},
    )
    assert resp.status_code == 200
    assert "result.Cd" in resp.json()["text"]
