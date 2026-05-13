from __future__ import annotations

import pytest

from sutra import Catalogue, Observable


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


# ── Study CRUD ────────────────────────────────────────────────────────────────

def test_create_study(cat):
    study = cat.create_study("Cd validation", description="Validate Cd across meshes")
    assert study.id is not None
    assert study.uuid.startswith("study-")
    assert study.name == "Cd validation"


def test_list_studies(cat):
    cat.create_study("a")
    cat.create_study("b")
    rows = cat.list_studies()
    assert {r.name for r in rows} == {"a", "b"}


def test_get_study_by_id_and_uuid(cat):
    study = cat.create_study("Re sweep")
    fetched_id = cat.get_study(study.id)
    fetched_uuid = cat.get_study(study.uuid)
    assert fetched_id is not None and fetched_id.id == study.id
    assert fetched_uuid is not None and fetched_uuid.id == study.id


def test_get_study_missing_returns_none(cat):
    assert cat.get_study("study-nonexistent") is None


def test_update_study(cat):
    study = cat.create_study("Cd validation")
    study.update(description="New description")
    row = cat._store.get_study(study.id)
    assert row.description == "New description"


def test_delete_study(cat):
    study = cat.create_study("temporary")
    sid = study.id
    study.delete()
    assert cat._store.get_study(sid) is None


# ── Membership ────────────────────────────────────────────────────────────────

def test_add_sweep_to_study(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    study = cat.create_study("Cd")
    s1 = cat.create_sweep("s1", {"x": [1]}, observables=["result.Cd"])
    s2 = cat.create_sweep("s2", {"y": [2]}, observables=["result.Cd"])

    study.add_sweep(s1)
    study.add_sweep(s2)
    members = study.list_sweeps()
    assert {sw.id for sw in members} == {s1.id, s2.id}


def test_add_sweep_idempotent(cat):
    study = cat.create_study("s")
    sweep = cat.create_sweep("a", {"x": [1]}, observables=[])
    study.add_sweep(sweep)
    study.add_sweep(sweep)
    assert len(study.list_sweeps()) == 1


def test_remove_sweep(cat):
    study = cat.create_study("s")
    sweep = cat.create_sweep("a", {"x": [1]}, observables=[])
    study.add_sweep(sweep)
    study.remove_sweep(sweep)
    assert study.list_sweeps() == []


def test_sweep_can_belong_to_multiple_studies(cat):
    sweep = cat.create_sweep("s", {"x": [1]}, observables=[])
    s1 = cat.create_study("first")
    s2 = cat.create_study("second")
    s1.add_sweep(sweep)
    s2.add_sweep(sweep)
    studies_for_sweep = cat._store.list_studies_for_sweep(sweep.id)
    assert {st.id for st in studies_for_sweep} == {s1.id, s2.id}


def test_delete_study_removes_memberships_only(cat):
    """Deleting a study removes its memberships, not its member sweeps."""
    sweep = cat.create_sweep("s", {"x": [1]}, observables=[])
    study = cat.create_study("temporary")
    study.add_sweep(sweep)
    study.delete()
    assert cat._store.get_sweep(sweep.id) is not None
    assert cat._store.list_studies_for_sweep(sweep.id) == []


# ── Aggregate stats ───────────────────────────────────────────────────────────

def test_aggregate_stats_across_sweeps(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    s1 = cat.create_sweep("s1", {"x": [1]}, observables=["result.Cd"])
    s2 = cat.create_sweep("s2", {"y": [1]}, observables=["result.Cd"])

    with s1.run(allow_dirty=True, x=1) as run:
        run.record("result.Cd", 0.020)
    with s2.run(allow_dirty=True, y=1) as run:
        run.record("result.Cd", 0.040)

    study = cat.create_study("Cd")
    study.add_sweep(s1)
    study.add_sweep(s2)

    stats = study.aggregate_stats()
    assert "result.Cd" in stats
    s = stats["result.Cd"]
    assert s["n"] == 2
    assert s["min"] == 0.020
    assert s["max"] == 0.040
    assert s["mean"] == pytest.approx(0.030)


def test_aggregate_stats_empty_when_no_runs(cat):
    sweep = cat.create_sweep("a", {"x": [1]}, observables=[])
    study = cat.create_study("empty")
    study.add_sweep(sweep)
    assert study.aggregate_stats() == {}
