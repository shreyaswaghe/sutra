from __future__ import annotations

import pytest

from sutra import Catalogue, Observable


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


# ── Catalogue-scope declaration ───────────────────────────────────────────────

def test_declare_observables_creates_catalogue_scoped(cat):
    cat.declare_observables([
        Observable("result.Cd", dtype="scalar", unit="-"),
        Observable("result.Cl", dtype="scalar"),
    ])
    obs = cat.list_observables()
    assert len(obs) == 2
    for o in obs:
        assert o.sweep_id is None  # catalogue-scoped
        assert o.catalogue_id == cat.id
        assert o.version == 1


def test_declare_idempotent(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    assert len(cat.list_observables()) == 1


def test_declare_dtype_conflict_raises(cat):
    cat.declare_observables([Observable("result.x", dtype="scalar")])
    with pytest.raises(ValueError, match="dtype"):
        cat.declare_observables([Observable("result.x", dtype="array_1d")])


def test_declare_unit_conflict_raises(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    with pytest.raises(ValueError, match="unit"):
        cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="N/m^2")])


# ── Sweep references ──────────────────────────────────────────────────────────

def test_sweep_subscribes_by_name(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    sweep = cat.create_sweep(
        "Re_sweep", parameters={"Re": [1e4, 1e5]},
        observables=["result.Cd"],
    )
    visible = cat._store.list_observables(sweep.id)
    assert len(visible) == 1
    assert visible[0].name == "result.Cd"
    assert visible[0].sweep_id is None  # the catalogue-scoped row


def test_sweep_auto_promotes_unknown_name(cat):
    # Pass a name that wasn't declared — auto-create at catalogue scope.
    sweep = cat.create_sweep(
        "s", parameters={"x": [1, 2]},
        observables=["result.new_one"],
    )
    catalogue_obs = cat.list_observables()
    assert [o.name for o in catalogue_obs] == ["result.new_one"]
    assert catalogue_obs[0].dtype.value == "scalar"  # default dtype on auto-promote
    assert cat._store.list_observables(sweep.id)[0].id == catalogue_obs[0].id


def test_sweep_local_observable(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    sweep = cat.create_sweep(
        "s", parameters={"x": [1, 2]},
        observables=["result.Cd", Observable("debug.iter", dtype="scalar")],
    )
    visible = cat._store.list_observables(sweep.id)
    by_name = {o.name: o for o in visible}
    assert by_name["result.Cd"].sweep_id is None
    assert by_name["debug.iter"].sweep_id == sweep.id  # sweep-local


def test_sweeps_share_catalogue_observable(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    s1 = cat.create_sweep("a", {"x": [1]}, observables=["result.Cd"])
    s2 = cat.create_sweep("b", {"y": [2]}, observables=["result.Cd"])
    o1 = cat._store.get_observable_by_name(s1.id, "result.Cd")
    o2 = cat._store.get_observable_by_name(s2.id, "result.Cd")
    assert o1.id == o2.id  # same row, just shared


def test_sweep_local_not_visible_to_other_sweep(cat):
    s1 = cat.create_sweep(
        "a", {"x": [1]},
        observables=[Observable("local_only", dtype="scalar")],
    )
    s2 = cat.create_sweep("b", {"y": [2]}, observables=[])
    assert cat._store.get_observable_by_name(s1.id, "local_only") is not None
    assert cat._store.get_observable_by_name(s2.id, "local_only") is None


# ── Recording resolves through both scopes ────────────────────────────────────

def test_record_into_catalogue_observable(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    sweep = cat.create_sweep("s", {"x": [1]}, observables=["result.Cd"])
    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.Cd", 0.023)
        rid = run.id
    values = cat._store.list_values_for_run(rid)
    assert len(values) == 1
    obs = cat._store.get_observable_by_name(sweep.id, "result.Cd")
    assert values[0].observable_id == obs.id
    assert values[0].scalar_value == 0.023


def test_record_into_sweep_local_observable(cat):
    sweep = cat.create_sweep(
        "s", {"x": [1]},
        observables=[Observable("local", dtype="scalar")],
    )
    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("local", 1.0)
        rid = run.id
    values = cat._store.list_values_for_run(rid)
    assert len(values) == 1
    assert values[0].scalar_value == 1.0


def test_record_unknown_observable_raises(cat):
    sweep = cat.create_sweep("s", {"x": [1]}, observables=[])
    with sweep.run(allow_dirty=True, x=1) as run:
        with pytest.raises(ValueError, match="not declared"):
            run.record("nonexistent", 1.0)
