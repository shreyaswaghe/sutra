from __future__ import annotations

import pytest

from sutra import Catalogue, Observable


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


def test_default_version_is_1(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    obs = cat.list_observables()
    assert obs[0].version == 1


def test_redeclare_with_bumped_version_creates_new_row(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    cat.declare_observables([
        Observable("result.Cd", dtype="scalar", unit="-", version=2,
                   description="Recomputed using new force integration"),
    ])
    obs = cat.list_observables()
    assert len(obs) == 2
    versions = {o.version for o in obs}
    assert versions == {1, 2}


def test_get_returns_latest_version(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    cat.declare_observables([Observable("result.Cd", dtype="scalar", version=2)])
    sweep = cat.create_sweep("s", {"x": [1]}, observables=["result.Cd"])

    latest = cat._store.get_observable_by_name(sweep.id, "result.Cd")
    v1 = cat._store.get_observable_by_name(sweep.id, "result.Cd", version=1)
    v2 = cat._store.get_observable_by_name(sweep.id, "result.Cd", version=2)

    assert latest.version == 2
    assert v1.version == 1
    assert v2.version == 2
    assert latest.id == v2.id


def test_record_picks_latest_by_default(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    cat.declare_observables([Observable("result.Cd", dtype="scalar", version=2)])
    sweep = cat.create_sweep("s", {"x": [1]}, observables=["result.Cd"])
    v2_obs = cat._store.get_observable_by_name(sweep.id, "result.Cd", version=2)

    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.Cd", 0.023)
        rid = run.id

    [val] = cat._store.list_values_for_run(rid)
    assert val.observable_id == v2_obs.id
    assert val.scalar_value == 0.023


def test_record_with_explicit_version(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    cat.declare_observables([Observable("result.Cd", dtype="scalar", version=2)])
    sweep = cat.create_sweep("s", {"x": [1]}, observables=["result.Cd"])
    v1_obs = cat._store.get_observable_by_name(sweep.id, "result.Cd", version=1)

    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.Cd", 0.019, version=1)
        run.record("result.Cd", 0.023)  # latest = v2
        rid = run.id

    vals = cat._store.list_values_for_run(rid)
    by_obs = {v.observable_id: v.scalar_value for v in vals}
    assert by_obs[v1_obs.id] == 0.019


def test_record_unknown_version_raises(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar")])
    sweep = cat.create_sweep("s", {"x": [1]}, observables=["result.Cd"])
    with sweep.run(allow_dirty=True, x=1) as run:
        with pytest.raises(ValueError, match="version=2"):
            run.record("result.Cd", 0.023, version=2)


def test_dtype_change_at_same_version_raises(cat):
    cat.declare_observables([Observable("result.x", dtype="scalar")])
    with pytest.raises(ValueError, match="dtype"):
        cat.declare_observables([Observable("result.x", dtype="array_1d")])


def test_dtype_change_with_bumped_version_allowed_via_distinct_rows(cat):
    """Different version rows can have different dtypes — they are separate observables."""
    cat.declare_observables([Observable("result.x", dtype="scalar")])
    # v2 with a new dtype is a separate row entirely
    cat.declare_observables([Observable("result.x", dtype="array_1d", version=2)])
    obs = cat.list_observables()
    by_v = {o.version: o for o in obs}
    assert by_v[1].dtype.value == "scalar"
    assert by_v[2].dtype.value == "array_1d"


def test_unit_change_across_versions_allowed(cat):
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="-")])
    cat.declare_observables([Observable("result.Cd", dtype="scalar", unit="N/m^2", version=2)])
    obs = cat.list_observables()
    by_v = {o.version: o for o in obs}
    assert by_v[1].unit == "-"
    assert by_v[2].unit == "N/m^2"
