"""Tests for run-page template inheritance (Step 3)."""
from __future__ import annotations

import json
import pytest

from sutra.core.store import Store
from sutra.ui.plot_utils import make_run_initial_store as _make_run_initial_store


@pytest.fixture
def db(tmp_path):
    return Store(tmp_path / "cat.db")


@pytest.fixture
def sweep_with_templates(db):
    cat = db.create_catalogue("test", None, "/tmp/test")
    sweep = db.create_sweep(cat.id, "s1", None, {"Re": [1e4, 1e5]}, {})
    # Create two template cards for this sweep
    tmpl1 = db.upsert_plot_card(
        sweep_id=sweep.id,
        name="convergence",
        config={
            "plot_type": "line", "x": "index", "y": "result.convergence",
            "x_scale": "linear", "y_scale": "log", "color": "", "filter_expr": "",
            "colorscale": "Viridis", "height": 1.0, "controls_open": False,
            "minimized": False, "name": "convergence", "y2": "", "y_multi": [],
            "overlay": [], "y2_scale": "linear", "y1_color": "#636EFA",
            "y2_color": "#EF553B", "marker_size": 8, "nbins": 20,
            "bookmarked": False, "db_id": None, "array_obs": "", "x_array_obs": "",
        },
        is_template=True,
        sort_order=0,
    )
    tmpl2 = db.upsert_plot_card(
        sweep_id=sweep.id,
        name="drag",
        config={
            "plot_type": "scatter", "x": "index", "y": "result.drag",
            "x_scale": "linear", "y_scale": "linear", "color": "", "filter_expr": "",
            "colorscale": "Viridis", "height": 1.0, "controls_open": False,
            "minimized": False, "name": "drag", "y2": "", "y_multi": [],
            "overlay": [], "y2_scale": "linear", "y1_color": "#636EFA",
            "y2_color": "#EF553B", "marker_size": 8, "nbins": 20,
            "bookmarked": False, "db_id": None, "array_obs": "", "x_array_obs": "",
        },
        is_template=True,
        sort_order=1,
    )
    # A non-template sweep card — should NOT appear
    db.upsert_plot_card(
        sweep_id=sweep.id,
        name="not-a-template",
        config={"plot_type": "scatter"},
        is_template=False,
    )
    run = db.create_run(sweep.id, {"Re": 1e4}, {})
    return dict(db=db, sweep=sweep, run=run, tmpl1=tmpl1, tmpl2=tmpl2)


class TestMakeRunInitialStore:
    def test_no_templates_produces_one_card_per_array(self):
        store = _make_run_initial_store(1, ["obs_a", "obs_b"])
        assert len(store["cards"]) == 2
        assert store["next_id"] == 2

    def test_template_cards_appended_after_array_cards(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, ["obs_a"], templates)
        cards = store["cards"]
        # 1 array card + 2 template cards
        assert len(cards) == 3
        assert store["next_id"] == 3

    def test_template_card_has_from_template_flag(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, ["obs_a"], templates)
        tmpl_cards = [c for c in store["cards"] if c.get("from_template")]
        assert len(tmpl_cards) == 2
        assert all(c["from_template"] for c in tmpl_cards)

    def test_template_card_preserves_config(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, [], templates)
        names = {c.get("template_name") for c in store["cards"] if c.get("from_template")}
        assert names == {"convergence", "drag"}

    def test_template_card_y_scale_preserved(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, [], templates)
        conv = next(c for c in store["cards"] if c.get("template_name") == "convergence")
        assert conv["y_scale"] == "log"

    def test_template_card_db_id_cleared(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, [], templates)
        for c in store["cards"]:
            if c.get("from_template"):
                assert c["db_id"] is None  # must not write back to sweep's DB card

    def test_template_card_ids_are_sequential(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        run = sweep_with_templates["run"]
        templates = db.list_templates_for_sweep(sweep.id)

        store = _make_run_initial_store(run.id, ["obs_a", "obs_b"], templates)
        ids = [c["id"] for c in store["cards"]]
        assert ids == [0, 1, 2, 3]

    def test_empty_template_list_unchanged(self):
        store_no_tmpl = _make_run_initial_store(1, ["obs_a"])
        store_empty   = _make_run_initial_store(1, ["obs_a"], [])
        assert store_no_tmpl["cards"] == store_empty["cards"]


class TestListTemplatesForSweep:
    def test_returns_only_template_cards(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        templates = db.list_templates_for_sweep(sweep.id)
        assert len(templates) == 2
        assert all(t.is_template for t in templates)

    def test_ordered_by_sort_order(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        sweep = sweep_with_templates["sweep"]
        templates = db.list_templates_for_sweep(sweep.id)
        names = [t.name for t in templates]
        assert names == ["convergence", "drag"]

    def test_wrong_sweep_returns_empty(self, sweep_with_templates):
        db = sweep_with_templates["db"]
        assert db.list_templates_for_sweep(9999) == []
