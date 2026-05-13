"""Unit tests for the Store CRUD layer (no SDK, no API)."""
from __future__ import annotations

import pytest

from sutra.core.models import ObservableDtype, RunStatus
from sutra.core.store import Store


@pytest.fixture
def db(tmp_path):
    return Store(tmp_path / "cat.db")


@pytest.fixture
def populated(db):
    """DB with one catalogue, one sweep, two observables, two runs."""
    cat = db.create_catalogue("test", None, "/tmp/test")
    sweep = db.create_sweep(cat.id, "sweep1", None, {"x": [1, 2]}, {})
    obs_s = db.create_observable(cat.id, "result.scalar", "result", "scalar", None, None, sweep_id=sweep.id)
    obs_a = db.create_observable(cat.id, "result.arr", "result", "array_1d", None, None, sweep_id=sweep.id)
    run1 = db.create_run(sweep.id, {"x": 1}, {})
    run2 = db.create_run(sweep.id, {"x": 2}, {})
    return dict(cat=cat, sweep=sweep, obs_s=obs_s, obs_a=obs_a, run1=run1, run2=run2)


# ── Catalogue ─────────────────────────────────────────────────────────────────

class TestCatalogue:
    def test_create_and_get(self, db):
        cat = db.create_catalogue("my_cat", "desc", "/tmp/c")
        fetched = db.get_catalogue(cat.id)
        assert fetched.name == "my_cat"
        assert fetched.description == "desc"

    def test_get_by_path(self, db):
        db.create_catalogue("c", None, "/tmp/unique_path")
        fetched = db.get_catalogue_by_path("/tmp/unique_path")
        assert fetched is not None
        assert fetched.name == "c"

    def test_list_catalogues(self, db):
        db.create_catalogue("a", None, "/a")
        db.create_catalogue("b", None, "/b")
        cats = db.list_catalogues()
        assert len(cats) == 2

    def test_get_nonexistent_returns_none(self, db):
        assert db.get_catalogue(999) is None


# ── Sweep ─────────────────────────────────────────────────────────────────────

class TestSweep:
    def test_create_and_get(self, db):
        cat = db.create_catalogue("c", None, "/c")
        sweep = db.create_sweep(cat.id, "s", "desc", {"a": [1]}, {"tag": "v"})
        fetched = db.get_sweep(sweep.id)
        assert fetched.name == "s"
        assert fetched.parameter_schema == {"a": [1]}
        assert fetched.tags == {"tag": "v"}

    def test_list_sweeps(self, db):
        cat = db.create_catalogue("c", None, "/c2")
        db.create_sweep(cat.id, "s1", None, {}, {})
        db.create_sweep(cat.id, "s2", None, {}, {})
        sweeps = db.list_sweeps(cat.id)
        assert len(sweeps) == 2
        assert {s.name for s in sweeps} == {"s1", "s2"}

    def test_uuid_auto_assigned(self, db):
        cat = db.create_catalogue("c", None, "/cu")
        sweep = db.create_sweep(cat.id, "s", None, {}, {})
        assert sweep.uuid.startswith("sweep-")

    def test_get_by_uuid(self, db):
        cat = db.create_catalogue("c", None, "/cu2")
        sweep = db.create_sweep(cat.id, "s", None, {}, {})
        fetched = db.get_sweep_by_uuid(sweep.uuid)
        assert fetched.id == sweep.id

    def test_get_nonexistent_returns_none(self, db):
        assert db.get_sweep(999) is None

    def test_update_description(self, db):
        cat = db.create_catalogue("c", None, "/cd")
        sweep = db.create_sweep(cat.id, "s", None, {}, {})
        db.update_sweep_description(sweep.id, "new description")
        assert db.get_sweep(sweep.id).description == "new description"

    def test_update_description_clear(self, db):
        cat = db.create_catalogue("c", None, "/cd2")
        sweep = db.create_sweep(cat.id, "s", "original", {}, {})
        db.update_sweep_description(sweep.id, "")
        assert db.get_sweep(sweep.id).description == ""


# ── Run ───────────────────────────────────────────────────────────────────────

class TestRun:
    def test_create_and_get(self, db, populated):
        run = populated["run1"]
        fetched = db.get_run(run.id)
        assert fetched.parameters == {"x": 1}
        assert fetched.status == RunStatus.pending

    def test_uuid_auto_assigned(self, db, populated):
        run = populated["run1"]
        assert run.uuid.startswith("run-")

    def test_get_by_uuid(self, db, populated):
        run = populated["run1"]
        fetched = db.get_run_by_uuid(run.uuid)
        assert fetched.id == run.id

    def test_update_status_running(self, db, populated):
        from datetime import datetime, timezone
        rid = populated["run1"].id
        t = datetime.now(timezone.utc)
        db.update_run_status(rid, RunStatus.running, started_at=t)
        run = db.get_run(rid)
        assert run.status == RunStatus.running
        assert run.started_at is not None

    def test_update_status_completed(self, db, populated):
        from datetime import datetime, timezone
        rid = populated["run1"].id
        t = datetime.now(timezone.utc)
        db.update_run_status(rid, RunStatus.completed, completed_at=t)
        run = db.get_run(rid)
        assert run.status == RunStatus.completed
        assert run.completed_at is not None

    def test_update_notes(self, db, populated):
        rid = populated["run1"].id
        db.update_run_notes(rid, "interesting result")
        run = db.get_run(rid)
        assert run.notes == "interesting result"

    def test_update_notes_clears_with_empty_string(self, db, populated):
        rid = populated["run1"].id
        db.update_run_notes(rid, "some note")
        db.update_run_notes(rid, "")
        run = db.get_run(rid)
        assert run.notes is None

    def test_update_tags(self, db, populated):
        rid = populated["run1"].id
        db.update_run_tags(rid, {"env": "prod", "version": "v2"})
        run = db.get_run(rid)
        assert run.tags == {"env": "prod", "version": "v2"}

    def test_update_provenance(self, db, populated):
        rid = populated["run1"].id
        prov = {"git_commit": "abc123", "argv": ["script.py"]}
        db.update_run_provenance(rid, prov)
        run = db.get_run(rid)
        assert run.provenance["git_commit"] == "abc123"

    def test_toggle_bookmark_default_false(self, db, populated):
        run = db.get_run(populated["run1"].id)
        assert not run.bookmarked

    def test_toggle_bookmark_on(self, db, populated):
        rid = populated["run1"].id
        result = db.toggle_run_bookmark(rid)
        assert result is True
        run = db.get_run(rid)
        assert run.bookmarked

    def test_toggle_bookmark_off(self, db, populated):
        rid = populated["run1"].id
        db.toggle_run_bookmark(rid)   # on
        result = db.toggle_run_bookmark(rid)  # off
        assert result is False
        run = db.get_run(rid)
        assert not run.bookmarked

    def test_toggle_bookmark_independent_runs(self, db, populated):
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        db.toggle_run_bookmark(rid1)
        assert db.get_run(rid1).bookmarked
        assert not db.get_run(rid2).bookmarked

    def test_list_runs_by_status(self, db, populated):
        sid = populated["sweep"].id
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        db.update_run_status(rid1, RunStatus.running)
        db.update_run_status(rid2, RunStatus.completed)

        running = db.list_runs_by_status(sid, RunStatus.running)
        assert len(running) == 1
        assert running[0].id == rid1

        completed = db.list_runs_by_status(sid, RunStatus.completed)
        assert len(completed) == 1

        both = db.list_runs_by_status(sid, RunStatus.running, RunStatus.completed)
        assert len(both) == 2

    def test_list_runs_by_status_empty(self, db, populated):
        sid = populated["sweep"].id
        assert db.list_runs_by_status(sid, RunStatus.failed) == []

    def test_get_nonexistent_returns_none(self, db):
        assert db.get_run(999) is None


# ── ObservableValue ───────────────────────────────────────────────────────────

class TestObservableValue:
    def test_record_scalar(self, db, populated):
        run = populated["run1"]
        obs = populated["obs_s"]
        val = db.record_value(run.id, obs.id, 3.14, None)
        assert val.scalar_value == pytest.approx(3.14)
        assert val.array_key is None

    def test_record_array(self, db, populated):
        run = populated["run1"]
        obs = populated["obs_a"]
        val = db.record_value(run.id, obs.id, None, "runs/1/result.arr")
        assert val.scalar_value is None
        assert val.array_key == "runs/1/result.arr"

    def test_list_values_for_run(self, db, populated):
        run = populated["run1"]
        obs = populated["obs_s"]
        db.record_value(run.id, obs.id, 1.0, None)
        db.record_value(run.id, obs.id, 2.0, None)
        vals = db.list_values_for_run(run.id)
        assert len(vals) == 2

    def test_list_scalar_values_for_sweep(self, db, populated):
        sid = populated["sweep"].id
        obs = populated["obs_s"]
        db.record_value(populated["run1"].id, obs.id, 10.0, None)
        db.record_value(populated["run2"].id, obs.id, 20.0, None)

        rows = db.list_scalar_values_for_sweep(sid)
        assert len(rows) == 2
        values_by_x = {r["x"]: r["result.scalar"] for r in rows}
        assert values_by_x[1] == pytest.approx(10.0)
        assert values_by_x[2] == pytest.approx(20.0)


# ── Resource ──────────────────────────────────────────────────────────────────

class TestResource:
    def test_create_and_get(self, db, populated):
        rid = populated["run1"].id
        res = db.create_resource(
            run_id=rid, name="mesh", resource_type="stl",
            file_hash="abc123", rel_path="resources/ab/abc123",
            file_size=512, mime_type=None, metadata={},
        )
        fetched = db.get_resource(res.id)
        assert fetched.name == "mesh"
        assert fetched.file_hash == "abc123"

    def test_uuid_auto_assigned(self, db, populated):
        res = db.create_resource(
            run_id=populated["run1"].id, name="f", resource_type="t",
            file_hash="def456", rel_path="r/de/def456", file_size=1,
            mime_type=None, metadata={},
        )
        assert res.uuid.startswith("resource-")

    def test_list_resources_for_run(self, db, populated):
        rid = populated["run1"].id
        db.create_resource(rid, "a", "t", "hash1", "r/h/hash1", 1, None, {})
        db.create_resource(rid, "b", "t", "hash2", "r/h/hash2", 2, None, {})
        resources = db.list_resources_for_run(rid)
        assert len(resources) == 2

    def test_get_by_uuid(self, db, populated):
        res = db.create_resource(
            run_id=populated["run1"].id, name="x", resource_type="t",
            file_hash="ghi789", rel_path="r/gh/ghi789", file_size=1,
            mime_type=None, metadata={},
        )
        fetched = db.get_resource_by_uuid(res.uuid)
        assert fetched.id == res.id


# ── get_by_uuid dispatcher ────────────────────────────────────────────────────

class TestGetByUuid:
    def test_run_prefix(self, db, populated):
        run = populated["run1"]
        result = db.get_by_uuid(run.uuid)
        assert result.id == run.id

    def test_sweep_prefix(self, db, populated):
        sweep = populated["sweep"]
        result = db.get_by_uuid(sweep.uuid)
        assert result.id == sweep.id

    def test_resource_prefix(self, db, populated):
        res = db.create_resource(
            run_id=populated["run1"].id, name="z", resource_type="t",
            file_hash="jkl000", rel_path="r/jk/jkl000", file_size=1,
            mime_type=None, metadata={},
        )
        result = db.get_by_uuid(res.uuid)
        assert result.id == res.id

    def test_unknown_prefix_raises(self, db):
        with pytest.raises(ValueError, match="no recognized prefix"):
            db.get_by_uuid("blob-12345")


# ── Deletion ──────────────────────────────────────────────────────────────────

class TestDeleteRun:
    def test_removes_run_from_db(self, db, populated):
        rid = populated["run1"].id
        db.delete_run(rid)
        assert db.get_run(rid) is None

    def test_removes_observable_values(self, db, populated):
        rid = populated["run1"].id
        obs = populated["obs_s"]
        db.record_value(rid, obs.id, 1.0, None)
        db.delete_run(rid)
        assert db.list_values_for_run(rid) == []

    def test_removes_resources(self, db, populated):
        rid = populated["run1"].id
        db.create_resource(rid, "f", "t", "hx", "r/hx/hx", 1, None, {})
        db.delete_run(rid)
        assert db.list_resources_for_run(rid) == []

    def test_returns_hash_when_last_reference(self, db, populated):
        rid = populated["run1"].id
        db.create_resource(rid, "f", "t", "unique_hash", "r/un/unique_hash", 1, None, {})
        safe = db.delete_run(rid)
        assert "unique_hash" in safe

    def test_does_not_return_hash_when_shared(self, db, populated):
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        db.create_resource(rid1, "f1", "t", "shared_hash", "r/sh/shared_hash", 1, None, {})
        db.create_resource(rid2, "f2", "t", "shared_hash", "r/sh/shared_hash", 1, None, {})
        safe = db.delete_run(rid1)
        assert "shared_hash" not in safe

    def test_other_run_unaffected(self, db, populated):
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        db.delete_run(rid1)
        assert db.get_run(rid2) is not None


class TestDeleteSweep:
    def test_removes_all_runs(self, db, populated):
        sid = populated["sweep"].id
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        db.delete_sweep(sid)
        assert db.get_run(rid1) is None
        assert db.get_run(rid2) is None

    def test_removes_sweep(self, db, populated):
        sid = populated["sweep"].id
        db.delete_sweep(sid)
        assert db.get_sweep(sid) is None

    def test_removes_observables(self, db, populated):
        sid = populated["sweep"].id
        db.delete_sweep(sid)
        assert db.list_observables(sid) == []

    def test_returns_run_ids_and_safe_hashes(self, db, populated):
        sid = populated["sweep"].id
        rid1 = populated["run1"].id
        db.create_resource(rid1, "f", "t", "only_hash", "r/on/only_hash", 1, None, {})
        run_ids, safe_hashes = db.delete_sweep(sid)
        assert rid1 in run_ids
        assert "only_hash" in safe_hashes

    def test_safe_hashes_excludes_cross_sweep_shared(self, db, populated):
        """A hash shared with a resource in another sweep must not appear in safe list."""
        cat = populated["cat"]
        sid = populated["sweep"].id
        rid1 = populated["run1"].id

        sweep2 = db.create_sweep(cat.id, "sweep2", None, {}, {})
        run3 = db.create_run(sweep2.id, {}, {})

        db.create_resource(rid1, "f1", "t", "cross_hash", "r/cr/cross_hash", 1, None, {})
        db.create_resource(run3.id, "f2", "t", "cross_hash", "r/cr/cross_hash", 1, None, {})

        _run_ids, safe_hashes = db.delete_sweep(sid)
        assert "cross_hash" not in safe_hashes


class TestDeleteResource:
    def test_last_reference_marked_for_deletion(self, db, populated):
        rid = populated["run1"].id
        res = db.create_resource(rid, "f", "t", "sole_hash", "r/so/sole_hash", 1, None, {})
        fhash, should_delete = db.delete_resource(res.id)
        assert fhash == "sole_hash"
        assert should_delete is True

    def test_shared_reference_not_marked_for_deletion(self, db, populated):
        rid1 = populated["run1"].id
        rid2 = populated["run2"].id
        res1 = db.create_resource(rid1, "f", "t", "both_hash", "r/bo/both_hash", 1, None, {})
        db.create_resource(rid2, "g", "t", "both_hash", "r/bo/both_hash", 1, None, {})
        fhash, should_delete = db.delete_resource(res1.id)
        assert should_delete is False

    def test_referenced_resource_not_marked_for_deletion(self, db, populated):
        rid = populated["run1"].id
        res = db.create_resource(
            rid, "f", "t", "ext_hash", "r/ex/ext_hash", 1, None, {},
            stored=False, abs_path="/some/path",
        )
        fhash, should_delete = db.delete_resource(res.id)
        assert should_delete is False

    def test_returns_none_for_missing_resource(self, db):
        fhash, should_delete = db.delete_resource(999)
        assert fhash is None
        assert should_delete is False


# ── PlotCard templates ───────────────────────────────────────────────────────

class TestPlotCardTemplate:
    def _setup(self, db):
        cat = db.create_catalogue("c", None, "/pc_test")
        sweep = db.create_sweep(cat.id, "s", None, {}, {})
        return sweep

    def test_default_is_not_template(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(sweep_id=sweep.id, name="p1", config={"x": 1})
        assert card.is_template is False
        assert card.sort_order == 0

    def test_create_template(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(
            sweep_id=sweep.id, name="tpl", config={"x": 1},
            is_template=True, sort_order=2,
        )
        assert card.is_template is True
        assert card.sort_order == 2

    def test_list_templates_empty(self, db):
        sweep = self._setup(db)
        db.upsert_plot_card(sweep_id=sweep.id, name="plain", config={})
        assert db.list_templates_for_sweep(sweep.id) == []

    def test_list_templates_returns_only_templates(self, db):
        sweep = self._setup(db)
        db.upsert_plot_card(sweep_id=sweep.id, name="plain", config={})
        db.upsert_plot_card(sweep_id=sweep.id, name="tpl1", config={"a": 1},
                            is_template=True, sort_order=1)
        db.upsert_plot_card(sweep_id=sweep.id, name="tpl2", config={"a": 2},
                            is_template=True, sort_order=0)
        tmpls = db.list_templates_for_sweep(sweep.id)
        assert len(tmpls) == 2
        assert [t.name for t in tmpls] == ["tpl2", "tpl1"]  # sorted by sort_order

    def test_list_templates_isolated_per_sweep(self, db):
        cat = db.create_catalogue("c2", None, "/pc2")
        s1 = db.create_sweep(cat.id, "s1", None, {}, {})
        s2 = db.create_sweep(cat.id, "s2", None, {}, {})
        db.upsert_plot_card(sweep_id=s1.id, name="t", config={}, is_template=True)
        assert db.list_templates_for_sweep(s2.id) == []

    def test_promote_to_template(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(sweep_id=sweep.id, name="plain", config={})
        assert card.is_template is False
        updated = db.set_plot_card_template(card.uuid, True)
        assert updated.is_template is True
        assert db.list_templates_for_sweep(sweep.id)[0].uuid == card.uuid

    def test_demote_from_template(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(sweep_id=sweep.id, name="t", config={},
                                   is_template=True)
        db.set_plot_card_template(card.uuid, False)
        assert db.list_templates_for_sweep(sweep.id) == []

    def test_set_template_unknown_uuid_raises(self, db):
        with pytest.raises(ValueError):
            db.set_plot_card_template("no-such-uuid", True)

    def test_update_sort_order(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(sweep_id=sweep.id, name="t", config={},
                                   is_template=True, sort_order=0)
        db.update_plot_card_sort_order(card.uuid, 5)
        tmpls = db.list_templates_for_sweep(sweep.id)
        assert tmpls[0].sort_order == 5

    def test_upsert_updates_template_flag(self, db):
        sweep = self._setup(db)
        card = db.upsert_plot_card(sweep_id=sweep.id, name="t", config={})
        assert card.is_template is False
        updated = db.upsert_plot_card(
            sweep_id=sweep.id, name="t", config={},
            is_template=True, db_id=card.uuid,
        )
        assert updated.is_template is True
        assert updated.uuid == card.uuid  # same row updated

    def test_new_columns_on_existing_db(self, tmp_path):
        """Opening a DB created before the migration adds columns idempotently."""
        Store(tmp_path / "old.db")
        Store(tmp_path / "old.db")  # second open must not raise


# ── Migration idempotence ─────────────────────────────────────────────────────

def test_double_init_is_idempotent(tmp_path):
    """Opening the same DB path twice must not raise."""
    db_path = tmp_path / "cat.db"
    Store(db_path)
    Store(db_path)  # second open should not raise


def test_bookmarked_column_exists_after_migration(db, populated):
    """Runs created after migration have bookmarked=False by default."""
    run = db.get_run(populated["run1"].id)
    assert hasattr(run, "bookmarked")
    assert run.bookmarked is False


# ── NamedPlot ─────────────────────────────────────────────────────────────────

class TestNamedPlot:
    def _cat(self, db):
        return db.create_catalogue("c", None, "/np_test")

    def test_upsert_creates_new(self, db):
        cat = self._cat(db)
        plot = db.upsert_named_plot(
            catalogue_id=cat.id, name="p1", config={"plot_type": "scatter"},
        )
        assert plot.id is not None
        assert plot.uuid.startswith("nplot-")
        assert plot.name == "p1"

    def test_upsert_updates_by_uuid(self, db):
        cat = self._cat(db)
        plot = db.upsert_named_plot(
            catalogue_id=cat.id, name="p1", config={"plot_type": "scatter"},
        )
        updated = db.upsert_named_plot(
            catalogue_id=cat.id, name="p1", config={"plot_type": "heatmap"},
            uuid=plot.uuid,
        )
        assert updated.id == plot.id
        import json
        assert json.loads(updated.config_json)["plot_type"] == "heatmap"

    def test_upsert_finds_by_name_when_no_uuid(self, db):
        cat = self._cat(db)
        p1 = db.upsert_named_plot(catalogue_id=cat.id, name="shared", config={})
        p2 = db.upsert_named_plot(catalogue_id=cat.id, name="shared", config={"x": 1})
        assert p1.id == p2.id

    def test_get_named_plot(self, db):
        cat = self._cat(db)
        plot = db.upsert_named_plot(catalogue_id=cat.id, name="q", config={})
        fetched = db.get_named_plot(plot.uuid)
        assert fetched.id == plot.id

    def test_get_named_plot_unknown_uuid_returns_none(self, db):
        assert db.get_named_plot("nplot-doesnotexist") is None

    def test_list_named_plots(self, db):
        cat = self._cat(db)
        db.upsert_named_plot(catalogue_id=cat.id, name="a", config={})
        db.upsert_named_plot(catalogue_id=cat.id, name="b", config={})
        plots = db.list_named_plots(cat.id)
        assert len(plots) == 2
        assert {p.name for p in plots} == {"a", "b"}

    def test_toggle_bookmark(self, db):
        cat = self._cat(db)
        plot = db.upsert_named_plot(catalogue_id=cat.id, name="bm", config={})
        assert not plot.bookmarked
        toggled = db.toggle_named_plot_bookmark(plot.uuid)
        assert toggled.bookmarked
        toggled2 = db.toggle_named_plot_bookmark(plot.uuid)
        assert not toggled2.bookmarked

    def test_list_bookmarked(self, db):
        cat = self._cat(db)
        p1 = db.upsert_named_plot(catalogue_id=cat.id, name="x", config={})
        db.upsert_named_plot(catalogue_id=cat.id, name="y", config={})
        db.toggle_named_plot_bookmark(p1.uuid)
        bm = db.list_bookmarked_named_plots()
        assert len(bm) == 1
        assert bm[0].id == p1.id

    def test_delete_named_plot(self, db):
        cat = self._cat(db)
        plot = db.upsert_named_plot(catalogue_id=cat.id, name="del", config={})
        db.delete_named_plot(plot.uuid)
        assert db.get_named_plot(plot.uuid) is None

    def test_delete_unknown_uuid_is_noop(self, db):
        db.delete_named_plot("nplot-ghost")  # must not raise


# ── PlotRef ───────────────────────────────────────────────────────────────────

class TestPlotRef:
    def _setup(self, db):
        cat  = db.create_catalogue("c", None, "/pr_test")
        plot = db.upsert_named_plot(catalogue_id=cat.id, name="p", config={})
        sweep = db.create_sweep(cat.id, "s", None, {"x": [1]}, {})
        run   = db.create_run(sweep.id, {"x": 1}, {})
        return cat, plot, sweep, run

    def test_set_sweep_ref(self, db):
        _cat, plot, sweep, _run = self._setup(db)
        refs = db.set_plot_refs(plot.id, [{"sweep_id": sweep.id, "label": "my sweep"}])
        assert len(refs) == 1
        assert refs[0].sweep_id == sweep.id
        assert refs[0].label == "my sweep"

    def test_set_run_ids_ref(self, db):
        import json
        _cat, plot, _sweep, run = self._setup(db)
        refs = db.set_plot_refs(plot.id, [{"run_ids": [run.id], "label": "run set"}])
        assert refs[0].run_ids_json == json.dumps([run.id])

    def test_set_refs_replaces_existing(self, db):
        _cat, plot, sweep, run = self._setup(db)
        db.set_plot_refs(plot.id, [{"sweep_id": sweep.id}])
        db.set_plot_refs(plot.id, [{"run_ids": [run.id]}])
        refs = db.list_plot_refs(plot.id)
        assert len(refs) == 1
        assert refs[0].sweep_id is None

    def test_list_named_plots_for_sweep(self, db):
        _cat, plot, sweep, _run = self._setup(db)
        db.set_plot_refs(plot.id, [{"sweep_id": sweep.id}])
        plots = db.list_named_plots_for_sweep(sweep.id)
        assert any(p.id == plot.id for p in plots)

    def test_list_named_plots_for_sweep_empty(self, db):
        _cat, _plot, sweep, _run = self._setup(db)
        assert db.list_named_plots_for_sweep(sweep.id) == []

    def test_list_named_plots_for_run(self, db):
        import json
        _cat, plot, _sweep, run = self._setup(db)
        db.set_plot_refs(plot.id, [{"run_ids": [run.id]}])
        plots = db.list_named_plots_for_run(run.id)
        assert any(p.id == plot.id for p in plots)

    def test_list_named_plots_for_run_no_match(self, db):
        _cat, plot, _sweep, run = self._setup(db)
        db.set_plot_refs(plot.id, [{"run_ids": [run.id + 999]}])
        assert db.list_named_plots_for_run(run.id) == []

    def test_delete_named_plot_cascades_refs(self, db):
        _cat, plot, sweep, _run = self._setup(db)
        db.set_plot_refs(plot.id, [{"sweep_id": sweep.id}])
        db.delete_named_plot(plot.uuid)
        assert db.list_plot_refs(plot.id) == []

    def test_set_ref_with_aliases(self, db):
        import json
        _cat, plot, sweep, _run = self._setup(db)
        refs = db.set_plot_refs(plot.id, [
            {"sweep_id": sweep.id, "aliases": {"result.Cd": "Cd"}}
        ])
        assert json.loads(refs[0].aliases_json) == {"result.Cd": "Cd"}
