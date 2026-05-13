from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sutra.api.app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


def test_list_catalogues(client):
    resp = client.get("/api/catalogues")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) == 1


def test_create_and_list_sweep(client):
    cats = client.get("/api/catalogues").json()
    cat_id = cats[0]["id"]

    resp = client.post(
        "/api/sweeps",
        json={
            "catalogue_id": cat_id,
            "name": "api_sweep",
            "parameter_schema": {"Re": [1e4, 1e5]},
            "observables": [{"name": "result.Cd", "dtype": "scalar"}],
        },
    )
    assert resp.status_code == 200
    sweep_id = resp.json()["id"]

    resp2 = client.get(f"/api/catalogues/{cat_id}/sweeps")
    assert resp2.status_code == 200
    names = [s["name"] for s in resp2.json()]
    assert "api_sweep" in names

    obs_resp = client.get(f"/api/sweeps/{sweep_id}/observables")
    assert obs_resp.status_code == 200
    assert obs_resp.json()[0]["name"] == "result.Cd"


def test_create_run_and_record_value(client):
    cats = client.get("/api/catalogues").json()
    cat_id = cats[0]["id"]

    sweep_id = client.post(
        "/api/sweeps",
        json={
            "catalogue_id": cat_id,
            "name": "run_test",
            "parameter_schema": {"x": [1, 2]},
            "observables": [{"name": "result.y", "dtype": "scalar"}],
        },
    ).json()["id"]

    run_id = client.post(
        "/api/runs",
        json={"sweep_id": sweep_id, "parameters": {"x": 1}},
    ).json()["id"]

    # record a value
    resp = client.post(
        f"/api/runs/{run_id}/values",
        json={"observable_name": "result.y", "value": 3.14},
    )
    assert resp.status_code == 200
    assert resp.json()["scalar_value"] == pytest.approx(3.14)

    # summary
    summary = client.get(f"/api/sweeps/{sweep_id}/summary").json()
    assert len(summary) == 1
    assert summary[0]["result.y"] == pytest.approx(3.14)


def test_record_unknown_observable_returns_404(client):
    cats = client.get("/api/catalogues").json()
    cat_id = cats[0]["id"]

    sweep_id = client.post(
        "/api/sweeps",
        json={
            "catalogue_id": cat_id,
            "name": "404_test",
            "parameter_schema": {},
            "observables": [],
        },
    ).json()["id"]

    run_id = client.post(
        "/api/runs", json={"sweep_id": sweep_id, "parameters": {}}
    ).json()["id"]

    resp = client.post(
        f"/api/runs/{run_id}/values",
        json={"observable_name": "does.not.exist", "value": 1.0},
    )
    assert resp.status_code == 404


def test_resource_upload_and_download(client, tmp_path):
    cats = client.get("/api/catalogues").json()
    cat_id = cats[0]["id"]

    sweep_id = client.post(
        "/api/sweeps",
        json={"catalogue_id": cat_id, "name": "res_test", "parameter_schema": {}, "observables": []},
    ).json()["id"]

    run_id = client.post(
        "/api/runs", json={"sweep_id": sweep_id, "parameters": {}}
    ).json()["id"]

    mesh_data = b"solid test\nendsolid test\n"
    resp = client.post(
        f"/api/runs/{run_id}/resources?name=mesh&resource_type=surface_mesh",
        files={"file": ("mesh.stl", mesh_data, "application/octet-stream")},
    )
    assert resp.status_code == 200
    resource_id = resp.json()["id"]

    dl = client.get(f"/api/resources/{resource_id}/download")
    assert dl.status_code == 200
    assert dl.content == mesh_data


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_sweep(client, cat_id, name="s", observables=None):
    return client.post("/api/sweeps", json={
        "catalogue_id": cat_id,
        "name": name,
        "parameter_schema": {"x": [1]},
        "observables": observables or [{"name": "result.y", "dtype": "scalar"}],
    }).json()["id"]


def _make_run(client, sweep_id, params=None):
    return client.post("/api/runs", json={
        "sweep_id": sweep_id,
        "parameters": params or {"x": 1},
    }).json()["id"]


def _cat_id(client):
    return client.get("/api/catalogues").json()[0]["id"]


# ── GET /sweeps/{id} ──────────────────────────────────────────────────────────

def test_get_sweep_found(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid, "findme")
    resp = client.get(f"/api/sweeps/{sid}")
    assert resp.status_code == 200
    assert resp.json()["name"] == "findme"


def test_get_sweep_not_found(client):
    resp = client.get("/api/sweeps/99999")
    assert resp.status_code == 404


# ── GET /sweeps/{id}/runs ─────────────────────────────────────────────────────

def test_list_runs_empty(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    resp = client.get(f"/api/sweeps/{sid}/runs")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_runs_returns_all(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    _make_run(client, sid, {"x": 1})
    _make_run(client, sid, {"x": 2})

    resp = client.get(f"/api/sweeps/{sid}/runs")
    assert resp.status_code == 200
    runs = resp.json()
    assert len(runs) == 2
    xs = {r["parameters"]["x"] for r in runs}
    assert xs == {1, 2}


# ── GET /runs/{id} ────────────────────────────────────────────────────────────

def test_get_run_found(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid, {"x": 42})

    resp = client.get(f"/api/runs/{rid}")
    assert resp.status_code == 200
    assert resp.json()["parameters"]["x"] == 42


def test_get_run_not_found(client):
    resp = client.get("/api/runs/99999")
    assert resp.status_code == 404


def test_get_run_status_is_pending_on_create(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)
    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "pending"


# ── PATCH /runs/{id}/status ───────────────────────────────────────────────────

def test_patch_status_to_running(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    resp = client.patch(f"/api/runs/{rid}/status", json={"status": "running"})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "running"
    assert run["started_at"] is not None


def test_patch_status_to_completed(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    client.patch(f"/api/runs/{rid}/status", json={"status": "running"})
    client.patch(f"/api/runs/{rid}/status", json={"status": "completed"})

    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "completed"
    assert run["completed_at"] is not None


def test_patch_status_to_failed(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    client.patch(f"/api/runs/{rid}/status", json={"status": "failed"})
    run = client.get(f"/api/runs/{rid}").json()
    assert run["status"] == "failed"


def test_patch_status_not_found(client):
    resp = client.patch("/api/runs/99999/status", json={"status": "running"})
    assert resp.status_code == 404


def test_patch_status_invalid_value(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)
    resp = client.patch(f"/api/runs/{rid}/status", json={"status": "not_a_status"})
    assert resp.status_code == 422


# ── GET /runs/{id}/values ─────────────────────────────────────────────────────

def test_list_run_values_empty(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    resp = client.get(f"/api/runs/{rid}/values")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_run_values_after_recording(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    client.post(f"/api/runs/{rid}/values", json={"observable_name": "result.y", "value": 2.71})

    resp = client.get(f"/api/runs/{rid}/values")
    assert resp.status_code == 200
    values = resp.json()
    assert len(values) == 1
    assert values[0]["scalar_value"] == pytest.approx(2.71)


def test_list_run_values_multiple(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid, observables=[
        {"name": "result.a", "dtype": "scalar"},
        {"name": "result.b", "dtype": "scalar"},
    ])
    rid = _make_run(client, sid)

    client.post(f"/api/runs/{rid}/values", json={"observable_name": "result.a", "value": 1.0})
    client.post(f"/api/runs/{rid}/values", json={"observable_name": "result.b", "value": 2.0})

    values = client.get(f"/api/runs/{rid}/values").json()
    assert len(values) == 2


# ── GET /runs/{id}/resources ──────────────────────────────────────────────────

def test_list_run_resources_empty(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    resp = client.get(f"/api/runs/{rid}/resources")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_run_resources_after_upload(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid = _make_run(client, sid)

    client.post(
        f"/api/runs/{rid}/resources?name=log&resource_type=stdout",
        files={"file": ("output.log", b"run output here", "text/plain")},
    )

    resp = client.get(f"/api/runs/{rid}/resources")
    assert resp.status_code == 200
    resources = resp.json()
    assert len(resources) == 1
    assert resources[0]["name"] == "log"
    assert resources[0]["resource_type"] == "stdout"


# ── resource upload deduplication ────────────────────────────────────────────

def test_resource_upload_dedup_same_bytes(client):
    cid = _cat_id(client)
    sid = _make_sweep(client, cid)
    rid1 = _make_run(client, sid, {"x": 1})
    rid2 = _make_run(client, sid, {"x": 2})

    data = b"shared mesh content"
    r1 = client.post(
        f"/api/runs/{rid1}/resources?name=mesh&resource_type=stl",
        files={"file": ("m.stl", data, "application/octet-stream")},
    ).json()
    r2 = client.post(
        f"/api/runs/{rid2}/resources?name=mesh&resource_type=stl",
        files={"file": ("m.stl", data, "application/octet-stream")},
    ).json()

    assert r1["file_hash"] == r2["file_hash"]


# ── download 404 ──────────────────────────────────────────────────────────────

def test_download_missing_resource_404(client):
    resp = client.get("/api/resources/99999/download")
    assert resp.status_code == 404
