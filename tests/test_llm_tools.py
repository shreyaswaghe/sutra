"""Tests for the LLM ToolHandler — no model required, exercises each dispatch path."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sutra.core.models import RunStatus
from sutra.core.store import Store
from sutra.llm.tools import ToolHandler


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "cat.db")


@pytest.fixture
def populated(store, tmp_path):
    """Catalogue with one sweep, two observables, three runs, scalar values recorded."""
    cat = store.create_catalogue("test", None, str(tmp_path))
    sweep = store.create_sweep(cat.id, "Re_sweep", "desc", {"Re": [1e4, 1e5, 1e6]}, {})
    obs_cd = store.create_observable(cat.id, "result.Cd", "result", "scalar", "-", None, sweep_id=sweep.id)
    obs_cl = store.create_observable(cat.id, "result.Cl", "result", "scalar", "-", None, sweep_id=sweep.id)

    runs = []
    for Re, Cd, Cl in [(1e4, 0.01, 0.5), (1e5, 0.03, 1.2), (1e6, 0.05, 1.8)]:
        run = store.create_run(sweep.id, {"Re": Re}, {})
        store.update_run_status(run.id, RunStatus.completed)
        store.record_value(run.id, obs_cd.id, Cd, None)
        store.record_value(run.id, obs_cl.id, Cl, None)
        runs.append(run)

    return dict(cat=cat, sweep=sweep, obs_cd=obs_cd, obs_cl=obs_cl, runs=runs)


@pytest.fixture
def handler(store, populated, tmp_path):
    return ToolHandler(store, tmp_path / "resources", populated["cat"].id)


# ── dispatch routing ──────────────────────────────────────────────────────────

class TestDispatch:
    def test_unknown_tool_returns_error_string(self, handler):
        result, _ = handler.dispatch("nonexistent_tool", {})
        assert "Unknown tool" in result

    def test_tool_exception_is_caught(self, handler):
        # get_sweep_stats with a non-existent UUID should return an error string
        result, _ = handler.dispatch("get_sweep_stats", {"sweep_uuid": "sweep-does-not-exist"})
        assert "not found" in result.lower() or "error" in result.lower()


# ── list_sweeps ───────────────────────────────────────────────────────────────

class TestListSweeps:
    def test_returns_sweep_info(self, handler, populated):
        result, _ = handler.dispatch("list_sweeps", {})
        assert "Re_sweep" in result
        assert populated["sweep"].uuid in result

    def test_includes_run_count(self, handler):
        result, _ = handler.dispatch("list_sweeps", {})
        assert "runs=3" in result

    def test_includes_observables(self, handler):
        result, _ = handler.dispatch("list_sweeps", {})
        assert "result.Cd" in result

    def test_empty_catalogue(self, store, tmp_path):
        cat = store.create_catalogue("empty", None, str(tmp_path))
        h = ToolHandler(store, tmp_path / "resources", cat.id)
        assert "No sweeps" in h.dispatch("list_sweeps", {})[0]


# ── get_sweep_stats ───────────────────────────────────────────────────────────

class TestGetSweepStats:
    def test_returns_observable_stats(self, handler, populated):
        result, _ = handler.dispatch("get_sweep_stats", {"sweep_uuid": populated["sweep"].uuid})
        assert "result.Cd" in result
        assert "min=" in result
        assert "max=" in result

    def test_includes_parameter_range(self, handler, populated):
        result, _ = handler.dispatch("get_sweep_stats", {"sweep_uuid": populated["sweep"].uuid})
        assert "Re" in result

    def test_bad_uuid(self, handler):
        result, _ = handler.dispatch("get_sweep_stats", {"sweep_uuid": "sweep-nope"})
        assert "not found" in result.lower()

    def test_completed_count(self, handler, populated):
        result, _ = handler.dispatch("get_sweep_stats", {"sweep_uuid": populated["sweep"].uuid})
        assert "Completed: 3" in result


# ── query_runs ────────────────────────────────────────────────────────────────

class TestQueryRuns:
    def test_returns_all_runs(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {"sweep_uuid": populated["sweep"].uuid})
        assert "3 runs" in result

    def test_filter_expression(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {
            "sweep_uuid": populated["sweep"].uuid,
            "filter_expr": "Re > 5e4",
        })
        assert "2 runs" in result

    def test_sort_desc_returns_highest_first(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {
            "sweep_uuid": populated["sweep"].uuid,
            "sort_by": "result.Cd",
            "sort_desc": True,
        })
        lines = [l for l in result.splitlines() if "0." in l]
        # First data row should have the largest Cd (0.05)
        assert "0.05" in lines[0]

    def test_sort_asc_returns_lowest_first(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {
            "sweep_uuid": populated["sweep"].uuid,
            "sort_by": "result.Cd",
            "sort_desc": False,
        })
        lines = [l for l in result.splitlines() if "0." in l]
        assert "0.01" in lines[0]

    def test_bad_filter_returns_error(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {
            "sweep_uuid": populated["sweep"].uuid,
            "filter_expr": "not_a_column > 0",
        })
        assert "Filter error" in result or "No runs" in result

    def test_underscore_alias_works_in_filter(self, handler, populated):
        result, _ = handler.dispatch("query_runs", {
            "sweep_uuid": populated["sweep"].uuid,
            "filter_expr": "result_Cd < 0.02",
        })
        assert "1 runs" in result


# ── get_run_details ───────────────────────────────────────────────────────────

class TestGetRunDetails:
    def test_returns_parameters(self, handler, populated):
        run = populated["runs"][0]
        result, _ = handler.dispatch("get_run_details", {"run_uuid": run.uuid})
        assert "1e+04" in result or "10000" in result or "1.0e+04" in result

    def test_returns_observable_values(self, handler, populated):
        run = populated["runs"][0]
        result, _ = handler.dispatch("get_run_details", {"run_uuid": run.uuid})
        assert "result.Cd" in result
        assert "0.01" in result

    def test_returns_status(self, handler, populated):
        run = populated["runs"][0]
        result, _ = handler.dispatch("get_run_details", {"run_uuid": run.uuid})
        assert "completed" in result

    def test_bad_uuid(self, handler):
        result, _ = handler.dispatch("get_run_details", {"run_uuid": "run-nope"})
        assert "not found" in result.lower()


# ── read_run_log ──────────────────────────────────────────────────────────────

class TestReadRunLog:
    def test_no_log_resource(self, handler, populated):
        run = populated["runs"][0]
        result, _ = handler.dispatch("read_run_log", {
            "run_uuid": run.uuid,
            "log_type": "stdout",
        })
        assert "No stdout resource" in result

    def test_reads_stored_log(self, store, handler, populated, tmp_path):
        run = populated["runs"][0]
        log_content = "solver started\nstep 1 done\nstep 2 done\n"
        log_file = tmp_path / "resources" / "ab" / "abcdef"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text(log_content)

        store.create_resource(
            run.id, "stdout", "stdout",
            "abcdef", "ab/abcdef",
            len(log_content), None, {},
        )
        result, _ = handler.dispatch("read_run_log", {
            "run_uuid": run.uuid,
            "log_type": "stdout",
        })
        assert "solver started" in result

    def test_truncates_long_log(self, store, handler, populated, tmp_path):
        run = populated["runs"][1]
        lines = [f"line {i}" for i in range(200)]
        content = "\n".join(lines)
        log_file = tmp_path / "resources" / "cd" / "cdef1234"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text(content)

        store.create_resource(
            run.id, "stdout", "stdout",
            "cdef1234", "cd/cdef1234",
            len(content), None, {},
        )
        result, _ = handler.dispatch("read_run_log", {
            "run_uuid": run.uuid,
            "log_type": "stdout",
            "max_lines": 10,
        })
        assert "omitted" in result


# ── compare_runs ──────────────────────────────────────────────────────────────

class TestCompareRuns:
    def test_compare_two_runs(self, handler, populated):
        uuids = [r.uuid for r in populated["runs"][:2]]
        result, _ = handler.dispatch("compare_runs", {"run_uuids": uuids})
        assert "result.Cd" in result
        assert uuids[0] in result

    def test_too_few_runs(self, handler, populated):
        result, _ = handler.dispatch("compare_runs", {"run_uuids": []})
        assert "2 and 10" in result

    def test_too_many_runs(self, handler, populated):
        result, _ = handler.dispatch("compare_runs", {"run_uuids": ["x"] * 11})
        assert "2 and 10" in result

    def test_unknown_uuid_returns_error(self, handler, populated):
        uuids = [populated["runs"][0].uuid, "run-does-not-exist"]
        result, _ = handler.dispatch("compare_runs", {"run_uuids": uuids})
        assert "not found" in result.lower()


# ── list_named_plots / get_named_plot ─────────────────────────────────────────

class TestNamedPlots:
    def test_no_plots_returns_message(self, handler):
        result, _ = handler.dispatch("list_named_plots", {})
        assert "No named plots" in result

    def test_lists_created_plot(self, store, handler, populated):
        cat_id = populated["cat"].id
        store.create_named_plot(cat_id, "my_plot", {"plot_type": "scatter", "x_col": "Re"})
        result, _ = handler.dispatch("list_named_plots", {})
        assert "my_plot" in result
        assert "scatter" in result

    def test_get_plot_details(self, store, handler, populated):
        cat_id = populated["cat"].id
        p = store.create_named_plot(cat_id, "detail_plot", {
            "plot_type": "scatter",
            "x_col": "Re",
            "y_col": "result.Cd",
        })
        result, _ = handler.dispatch("get_named_plot", {"plot_uuid": p.uuid})
        assert "detail_plot" in result
        assert "x_col='Re'" in result

    def test_get_unknown_plot(self, handler):
        result, _ = handler.dispatch("get_named_plot", {"plot_uuid": "plot-nope"})
        assert "not found" in result.lower()

    def test_filter_by_sweep(self, store, handler, populated):
        cat_id = populated["cat"].id
        sweep = populated["sweep"]
        store.create_named_plot(
            cat_id, "sweep_plot",
            {"plot_type": "line", "sweep_uuids": [sweep.uuid]},
        )
        result, _ = handler.dispatch("list_named_plots", {"sweep_uuid": sweep.uuid})
        assert "sweep_plot" in result


# ── store deletion regression — ensure delete_run delegates correctly ─────────

class TestStoreDeleteRegression:
    def test_delete_run_via_bulk(self, store, tmp_path):
        """delete_run should now delegate to bulk_delete_runs; verify behaviour unchanged."""
        cat = store.create_catalogue("c", None, str(tmp_path))
        sweep = store.create_sweep(cat.id, "s", None, {}, {})
        run = store.create_run(sweep.id, {}, {})
        obs = store.create_observable(cat.id, "v", "result", "scalar", None, None, sweep_id=sweep.id)
        store.record_value(run.id, obs.id, 1.0, None)

        safe = store.delete_run(run.id)
        assert store.get_run(run.id) is None
        assert store.list_values_for_run(run.id) == []
        assert isinstance(safe, list)

    def test_bulk_delete_empty_list(self, store):
        assert store.bulk_delete_runs([]) == []

    def test_delete_sweep_uses_bulk_internally(self, store, tmp_path):
        """delete_sweep should leave no runs, observables, or the sweep itself."""
        cat = store.create_catalogue("c2", None, str(tmp_path))
        sweep = store.create_sweep(cat.id, "s2", None, {}, {})
        obs = store.create_observable(cat.id, "v", "result", "scalar", None, None, sweep_id=sweep.id)
        run1 = store.create_run(sweep.id, {"x": 1}, {})
        run2 = store.create_run(sweep.id, {"x": 2}, {})
        store.record_value(run1.id, obs.id, 1.0, None)

        run_ids, safe = store.delete_sweep(sweep.id)
        assert set(run_ids) == {run1.id, run2.id}
        assert store.get_sweep(sweep.id) is None
        assert store.list_observables(sweep.id) == []
        assert store.get_run(run1.id) is None


# ── Phase 2 tools: studies, lineage, staleness ──────────────────────────────

class TestStudyTools:
    def test_list_studies_empty(self, handler):
        assert "No studies" in handler.dispatch("list_studies", {})[0]

    def test_list_studies(self, handler, store, populated):
        st = store.create_study(populated["cat"].id, "campaign A")
        store.add_sweep_to_study(st.id, populated["sweep"].id)
        out, _ = handler.dispatch("list_studies", {})
        assert "campaign A" in out
        assert st.uuid in out
        assert "1 sweeps" in out

    def test_get_study_includes_aggregate_stats(self, handler, store, populated):
        st = store.create_study(populated["cat"].id, "campaign A")
        store.add_sweep_to_study(st.id, populated["sweep"].id)
        out, _ = handler.dispatch("get_study", {"study_uuid": st.uuid})
        assert "campaign A" in out
        assert populated["sweep"].uuid in out
        # Aggregate stats should include both scalars from the populated sweep
        assert "result.Cd" in out
        assert "result.Cl" in out

    def test_get_study_missing(self, handler):
        out, _ = handler.dispatch("get_study", {"study_uuid": "study-does-not-exist"})
        assert "not found" in out


class TestLineageTools:
    def test_lineage_query_unknown_prefix(self, handler):
        out, _ = handler.dispatch("lineage_query", {"uuid": "bad-xxx", "direction": "down"})
        assert "no recognized prefix" in out.lower() or "tool error" in out.lower()

    def test_lineage_query_missing_artifact(self, handler):
        out, _ = handler.dispatch(
            "lineage_query", {"uuid": "run-nonexistent", "direction": "down"}
        )
        assert "not found" in out.lower() or "tool error" in out.lower()

    def test_lineage_query_run_down(self, handler, store, populated):
        from sutra.core.models import ArtifactKind, EDGE_PRODUCED
        # Manually wire a produced edge so there's something to walk
        store.add_edge(
            ArtifactKind.run, populated["runs"][0].id,
            ArtifactKind.observable_value, 1,
            EDGE_PRODUCED,
        )
        out, _ = handler.dispatch(
            "lineage_query",
            {"uuid": populated["runs"][0].uuid, "direction": "down"},
        )
        assert "observable_value" in out


class TestStaleTools:
    def test_list_stale_empty(self, handler):
        assert "No stale" in handler.dispatch("list_stale", {})[0]

    def test_list_stale_after_marking(self, handler, store, populated):
        from sutra.core.models import ArtifactKind
        store.mark_stale(ArtifactKind.run, populated["runs"][0].id, True)
        out, _ = handler.dispatch("list_stale", {})
        assert "run" in out
        assert populated["runs"][0].uuid in out

    def test_list_stale_kind_filter(self, handler, store, populated):
        from sutra.core.models import ArtifactKind
        store.mark_stale(ArtifactKind.run, populated["runs"][0].id, True)
        # Filter to a kind with no stale entries → "No stale"
        out, _ = handler.dispatch("list_stale", {"kind": "named_plot"})
        assert "No stale" in out
