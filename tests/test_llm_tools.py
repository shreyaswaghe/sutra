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


# ── Action / mutating tools — bookmark, notes, mark_stale, etc. ────────


class TestBookmarkRun:
    def test_toggles_bookmark_and_emits_ui_action(self, handler, populated):
        run_uuid = populated["runs"][0].uuid
        out1, action1 = handler.dispatch("bookmark_run", {"run_uuid": run_uuid})
        assert "Pinned" in out1
        assert action1["kind"] == "invalidate"
        # Toggle off — second call un-pins.
        out2, _ = handler.dispatch("bookmark_run", {"run_uuid": run_uuid})
        assert "Un-pinned" in out2

    def test_bad_uuid(self, handler):
        out, _ = handler.dispatch("bookmark_run", {"run_uuid": "run-nope"})
        assert "not found" in out.lower() or "no run" in out.lower()


class TestAddRunNote:
    def test_sets_note(self, handler, store, populated):
        run_uuid = populated["runs"][0].uuid
        out, action = handler.dispatch("add_run_note",
                                        {"run_uuid": run_uuid, "text": "hello"})
        assert "Set note" in out
        assert action["undo"]["tool"] == "add_run_note"
        # Persisted on the run row.
        run = store.get_run(populated["runs"][0].id)
        assert run.notes == "hello"

    def test_append_mode_concatenates(self, handler, store, populated):
        run_uuid = populated["runs"][0].uuid
        handler.dispatch("add_run_note", {"run_uuid": run_uuid, "text": "first"})
        out, _ = handler.dispatch(
            "add_run_note",
            {"run_uuid": run_uuid, "text": "second", "append": True},
        )
        assert "Appended" in out
        run = store.get_run(populated["runs"][0].id)
        assert "first" in run.notes and "second" in run.notes


class TestMarkStale:
    def test_unknown_prefix(self, handler):
        out, action = handler.dispatch("mark_stale", {"uuid": "weird-xyz"})
        assert "prefix not recognised" in out
        assert action["level"] == "warn"

    def test_marks_run_and_descendants(self, handler, store, populated):
        run_uuid = populated["runs"][0].uuid
        out, action = handler.dispatch("mark_stale", {"uuid": run_uuid})
        assert "stale" in out.lower()
        assert action["kind"] == "invalidate"


class TestSelectRuns:
    def test_emits_select_action(self, handler, populated):
        out, action = handler.dispatch(
            "select_runs",
            {"run_uuids": [populated["runs"][0].uuid,
                           populated["runs"][1].uuid]},
        )
        assert action["kind"] == "select_runs"
        assert len(action["run_uuids"]) == 2
        # Undo clears.
        assert action["undo"]["args"]["run_uuids"] == []

    def test_empty_list_has_no_undo(self, handler):
        out, action = handler.dispatch("select_runs", {"run_uuids": []})
        assert action["kind"] == "select_runs"
        assert "undo" not in action


class TestCreatePlot:
    def test_create_scalar_plot(self, handler, populated):
        out, action = handler.dispatch("create_plot", {
            "name": "Cd vs Re",
            "plot_type": "scalar",
            "x": "p:Re", "y": "o:result.Cd",
        })
        assert "Created" in out
        assert action["kind"] == "navigate"
        assert action["to"].startswith("/plots/nplot-")

    def test_create_code_plot(self, handler, populated):
        out, action = handler.dispatch("create_plot", {
            "name": "custom",
            "plot_type": "code_plot",
            "source": 'ax.plot([0, 1], [0, 1])',
        })
        assert "code_plot" in out
        assert action["kind"] == "navigate"

    def test_create_rejects_unknown_plot_type(self, handler):
        out, action = handler.dispatch("create_plot",
                                       {"name": "x", "plot_type": "scribble"})
        assert "Unknown plot_type" in out
        assert action["level"] == "warn"


class TestUpdatePlot:
    def test_patch_updates_config(self, handler, store, populated):
        store.create_named_plot(populated["cat"].id, "p",
                                {"plot_type": "scalar", "x": "old"})
        plot = store.list_named_plots(populated["cat"].id)[0]
        out, action = handler.dispatch("update_plot", {
            "plot_uuid": plot.uuid, "patch": {"x": "new"},
        })
        assert "Updated" in out
        # Undo reverses to the prior value.
        assert action["undo"]["args"]["patch"]["x"] == "old"

    def test_unknown_uuid_warns(self, handler):
        out, action = handler.dispatch("update_plot",
                                       {"plot_uuid": "nplot-x", "patch": {}})
        assert "not found" in out
        assert action["level"] == "warn"


class TestPinNamedPlot:
    def test_toggles_bookmark(self, handler, store, populated):
        store.create_named_plot(populated["cat"].id, "p",
                                {"plot_type": "scalar"})
        plot = store.list_named_plots(populated["cat"].id)[0]
        out1, _ = handler.dispatch("pin_named_plot", {"plot_uuid": plot.uuid})
        assert "Pinned" in out1
        out2, _ = handler.dispatch("pin_named_plot", {"plot_uuid": plot.uuid})
        assert "Un-pinned" in out2


class TestAddObservableToSweep:
    def test_declares_observable(self, handler, store, populated):
        sweep_uuid = populated["sweep"].uuid
        out, action = handler.dispatch("add_observable_to_sweep", {
            "sweep_uuid": sweep_uuid,
            "name": "result.new", "dtype": "scalar", "unit": "m",
        })
        assert "Declared" in out
        assert action["kind"] == "invalidate"
        names = {o.name for o in store.list_observables(populated["sweep"].id)}
        assert "result.new" in names

    def test_rejects_unknown_dtype(self, handler, populated):
        out, action = handler.dispatch("add_observable_to_sweep", {
            "sweep_uuid": populated["sweep"].uuid,
            "name": "x", "dtype": "blob",
        })
        assert "dtype" in out
        assert action["level"] == "warn"


class TestRecordValue:
    def test_records_existing_observable(self, handler, store, populated):
        run_uuid = populated["runs"][0].uuid
        # Declare a new observable + record it.
        handler.dispatch("add_observable_to_sweep", {
            "sweep_uuid": populated["sweep"].uuid,
            "name": "result.delta", "dtype": "scalar",
        })
        out, action = handler.dispatch("record_value", {
            "run_uuid": run_uuid,
            "observable_name": "result.delta",
            "value": 4.2,
        })
        assert "Recorded" in out
        assert action["kind"] == "invalidate"

    def test_rejects_undeclared_observable(self, handler, populated):
        out, action = handler.dispatch("record_value", {
            "run_uuid": populated["runs"][0].uuid,
            "observable_name": "result.ghost", "value": 1.0,
        })
        assert "not visible" in out or "Declare" in out
        assert action["level"] == "warn"


class TestSearchText:
    def test_finds_match_in_notes(self, handler, store, populated):
        store.update_run_notes(populated["runs"][0].id, "experiment-X distinctive")
        out, _ = handler.dispatch("search_text",
                                  {"query": "distinctive", "limit": 5})
        assert populated["runs"][0].uuid in out

    def test_empty_query_returns_empty(self, handler):
        out, _ = handler.dispatch("search_text", {"query": "", "limit": 5})
        # Either "no matches" or just an empty result table — both acceptable.
        assert "match" in out.lower() or "result" in out.lower() or len(out) < 500


class TestSetFilterAction:
    def test_set_filter_returns_ui_action(self, handler):
        out, action = handler.dispatch("set_filter", {"filter": "completed"})
        assert action["kind"] == "set_filter"
        assert action["filter"] == "completed"

    def test_clear_filter_has_no_undo(self, handler):
        out, action = handler.dispatch("set_filter", {"filter": ""})
        assert action["filter"] == ""
        assert "undo" not in action


# ── Analytical query tools ─────────────────────────────────────────────


class TestAggregateValues:
    def test_groupby_returns_per_group_aggregate(self, handler, populated):
        out, _ = handler.dispatch("aggregate_values", {
            "sweep_uuid": populated["sweep"].uuid,
            "observable": "result.Cd",
            "group_by":   "Re",
            "agg":        "mean",
        })
        # Three Re values → three rows in the output.
        assert "Re=10000" in out
        assert "Re=100000" in out
        assert "Re=1000000" in out

    def test_overall_aggregate_without_group_by(self, handler, populated):
        out, _ = handler.dispatch("aggregate_values", {
            "sweep_uuid": populated["sweep"].uuid,
            "observable": "result.Cd",
            "agg":        "max",
        })
        # max(result.Cd) = 0.05 across the three populated runs.
        assert "0.05" in out

    def test_unknown_observable_returns_helpful_error(self, handler, populated):
        out, _ = handler.dispatch("aggregate_values", {
            "sweep_uuid": populated["sweep"].uuid,
            "observable": "result.ghost",
        })
        assert "not in sweep" in out
        assert "result.Cd" in out          # surfaces what IS available


class TestDescribeObservable:
    def test_describes_sweep_scoped_observable(self, handler, populated):
        out, _ = handler.dispatch("describe_observable", {
            "observable": "result.Cd",
            "scope_uuid": populated["sweep"].uuid,
        })
        assert "n        =          3" in out
        assert "min      =       0.01" in out
        assert "max      =       0.05" in out

    def test_catalogue_scope_when_no_scope_uuid(self, handler, populated):
        out, _ = handler.dispatch("describe_observable", {
            "observable": "result.Cl",
        })
        assert "n        =          3" in out

    def test_unknown_observable(self, handler, populated):
        out, _ = handler.dispatch("describe_observable", {
            "observable": "result.never_recorded",
        })
        assert "no recorded values" in out


class TestGrepRunLogs:
    def test_empty_query_rejected(self, handler):
        out, _ = handler.dispatch("grep_run_logs", {"query": ""})
        assert "empty" in out

    def test_no_matches_when_no_logs(self, handler, populated):
        # The fixture catalogue has no stored stdout — grep finds nothing.
        out, _ = handler.dispatch("grep_run_logs", {
            "query": "anything",
        })
        assert "No log matches" in out


class TestGetRunProvenance:
    def test_returns_empty_message_when_no_provenance(self, handler, populated):
        out, _ = handler.dispatch("get_run_provenance", {
            "run_uuid": populated["runs"][0].uuid,
        })
        # populated fixture creates runs via Store directly, no provenance.
        assert "no recorded provenance" in out

    def test_returns_provenance_dict_when_present(self, handler, store, populated):
        # Inject a minimal provenance row directly.
        run = populated["runs"][0]
        from sqlmodel import select
        from sutra.core.models import Run
        with store.session() as s:
            row = s.exec(select(Run).where(Run.id == run.id)).first()
            row.provenance = {
                "argv": ["python", "x.py"],
                "git_commit": "deadbeef",
                "git_branch": "main",
                "git_dirty": False,
                "env": {"hostname": "host", "python": "3.11", "packages": {"sutra": "0.1.0", "numpy": "1.26"}},
            }
            s.add(row)
            s.commit()

        out, _ = handler.dispatch("get_run_provenance", {"run_uuid": run.uuid})
        assert '"git_commit": "deadbeef"' in out
        assert '"git_branch": "main"' in out
        # Packages list is summarised, not dumped raw.
        assert "Installed packages" in out
        assert "sutra" in out


class TestPivotTable:
    def test_pivots_two_params(self, handler, store, populated):
        # Extend the fixture: add a second param 'M' on each existing run.
        # Easier: declare a third sweep with 2-axis grid.
        cat = populated["cat"]
        sweep = store.create_sweep(cat.id, "grid", "desc",
                                   {"a": [1, 2], "b": [10, 20]}, {})
        obs = store.create_observable(cat.id, "result.z", "result", "scalar",
                                       None, None, sweep_id=sweep.id)
        from sutra.core.models import RunStatus
        for a, b, z in [(1, 10, 0.1), (1, 20, 0.2),
                        (2, 10, 0.3), (2, 20, 0.4)]:
            r = store.create_run(sweep.id, {"a": a, "b": b}, {})
            store.update_run_status(r.id, RunStatus.completed)
            store.record_value(r.id, obs.id, z, None)

        out, _ = handler.dispatch("pivot_table", {
            "sweep_uuid": sweep.uuid,
            "observable": "result.z",
            "row_param":  "a",
            "col_param":  "b",
        })
        assert "0.1" in out and "0.4" in out

    def test_missing_column(self, handler, populated):
        out, _ = handler.dispatch("pivot_table", {
            "sweep_uuid": populated["sweep"].uuid,
            "observable": "result.Cd",
            "row_param":  "Re",
            "col_param":  "ghost",
        })
        assert "not in sweep" in out
