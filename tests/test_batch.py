"""Tests for batch/Slurm execution: plan(), Run.resume(), extractors, harvest()."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pytest

from sutra import Catalogue, Observable
from sutra.sdk import ExtractorDef, Run, Sweep
from sutra.core.models import RunStatus


@pytest.fixture()
def cat(tmp_path):
    return Catalogue.open(tmp_path / "cat")


@pytest.fixture()
def sweep(cat):
    return cat.create_sweep(
        name="batch_sweep",
        parameters={"alpha": [1, 2, 3]},
        observables=[
            Observable("result.value", dtype="scalar", unit="-"),
            Observable("result.curve", dtype="array_1d", unit="-"),
        ],
    )


# ── plan() ────────────────────────────────────────────────────────────────────

class TestPlan:
    def test_plan_creates_pending_runs(self, sweep):
        configs = [{"alpha": 1}, {"alpha": 2}, {"alpha": 3}]
        runs = sweep.plan(configs)

        assert len(runs) == 3
        for run in runs:
            assert run.id > 0

    def test_plan_run_status_is_pending(self, cat, sweep):
        configs = [{"alpha": 10}, {"alpha": 20}]
        runs = sweep.plan(configs)

        for run in runs:
            db_run = cat._store.get_run(run.id)
            assert db_run.status == RunStatus.pending

    def test_plan_preserves_parameters(self, cat, sweep):
        configs = [{"alpha": 42}]
        runs = sweep.plan(configs)

        db_run = cat._store.get_run(runs[0].id)
        assert db_run.parameters["alpha"] == 42

    def test_plan_returns_run_objects(self, sweep):
        configs = [{"alpha": 1}]
        runs = sweep.plan(configs)
        assert isinstance(runs[0], Run)


# ── Run.resume() ──────────────────────────────────────────────────────────────

class TestResume:
    def test_resume_marks_running_on_enter(self, cat, sweep, tmp_path):
        runs = sweep.plan([{"alpha": 5}])
        run_id = runs[0].id
        cat_path = tmp_path / "cat"

        with Run.resume(cat_path, run_id) as _run:
            db_run = cat._store.get_run(run_id)
            assert db_run.status == RunStatus.running
            assert db_run.started_at is not None

    def test_resume_marks_completed_on_clean_exit(self, cat, sweep, tmp_path):
        runs = sweep.plan([{"alpha": 5}])
        run_id = runs[0].id
        cat_path = tmp_path / "cat"

        with Run.resume(cat_path, run_id):
            pass

        db_run = cat._store.get_run(run_id)
        assert db_run.status == RunStatus.completed
        assert db_run.completed_at is not None

    def test_resume_marks_failed_on_exception(self, cat, sweep, tmp_path):
        runs = sweep.plan([{"alpha": 5}])
        run_id = runs[0].id
        cat_path = tmp_path / "cat"

        with pytest.raises(ValueError, match="boom"):
            with Run.resume(cat_path, run_id):
                raise ValueError("boom")

        db_run = cat._store.get_run(run_id)
        assert db_run.status == RunStatus.failed

    def test_resume_can_record_values(self, cat, sweep, tmp_path):
        runs = sweep.plan([{"alpha": 5}])
        run_id = runs[0].id
        cat_path = tmp_path / "cat"

        with Run.resume(cat_path, run_id) as run:
            run.record("result.value", 3.14)

        values = cat._store.list_values_for_run(run_id)
        assert len(values) == 1
        assert abs(values[0].scalar_value - 3.14) < 1e-9

    def test_resume_raises_for_unknown_run(self, tmp_path):
        cat_path = tmp_path / "cat"
        Catalogue.open(cat_path)  # initialise DB

        with pytest.raises(ValueError, match="999"):
            with Run.resume(cat_path, 999):
                pass

    def test_resume_from_env(self, cat, sweep, tmp_path, monkeypatch):
        runs = sweep.plan([{"alpha": 7}])
        run_id = runs[0].id
        cat_path = tmp_path / "cat"

        monkeypatch.setenv("SUTRA_CATALOGUE_PATH", str(cat_path))
        monkeypatch.setenv("SUTRA_RUN_ID", str(run_id))

        run = Run.resume_from_env()
        assert run.id == run_id
        run.mark_completed()

        db_run = cat._store.get_run(run_id)
        assert db_run.status == RunStatus.completed

    def test_resume_from_env_raises_without_env(self, monkeypatch):
        monkeypatch.delenv("SUTRA_CATALOGUE_PATH", raising=False)
        monkeypatch.delenv("SUTRA_RUN_ID", raising=False)

        with pytest.raises(RuntimeError, match="SUTRA_CATALOGUE_PATH"):
            Run.resume_from_env()


# ── ExtractorDef / add_extractor() ───────────────────────────────────────────

class TestExtractors:
    def test_add_extractor_registers_def(self, sweep):
        sweep.add_extractor("result.value", "output.txt", lambda p: 1.0)
        assert len(sweep._extractors) == 1
        ext = sweep._extractors[0]
        assert ext.observable == "result.value"
        assert ext.resource_name == "output.txt"

    def test_extractor_runs_on_resource_by_name(self, cat, tmp_path):
        """Extractor matched by resource name calls fn and records the value."""
        sweep = cat.create_sweep(
            name="ext_sweep",
            parameters={"k": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )

        output_file = tmp_path / "cat" / "result.txt"
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text("3.7")

        sweep.add_extractor("result.value", "result.txt", lambda p: float(p.read_text()))

        with sweep.run(k=1) as run:
            run.attach_resource("result.txt", output_file, resource_type="text")
            run.extract_observables()

        values = cat._store.list_values_for_run(run.id)
        assert any(abs(v.scalar_value - 3.7) < 1e-9 for v in values)

    def test_extractor_runs_on_resource_by_type(self, cat, tmp_path):
        """Extractor matched by resource_type when name doesn't match."""
        sweep = cat.create_sweep(
            name="ext_by_type",
            parameters={"k": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )

        output_file = tmp_path / "cat" / "out.dat"
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text("9.99")

        sweep.add_extractor("result.value", "solver_output", lambda p: float(p.read_text()))

        with sweep.run(k=1) as run:
            run.attach_resource("some_other_name", output_file, resource_type="solver_output")
            run.extract_observables()

        values = cat._store.list_values_for_run(run.id)
        assert any(abs(v.scalar_value - 9.99) < 1e-9 for v in values)

    def test_extractor_skips_missing_resource(self, cat, sweep):
        """No error if the named resource isn't attached."""
        sweep.add_extractor("result.value", "nonexistent.dat", lambda p: 1.0)

        with sweep.run(alpha=1) as run:
            run.extract_observables()

        values = cat._store.list_values_for_run(run.id)
        assert values == []

    def test_extractor_records_array(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="arr_ext",
            parameters={"k": [1]},
            observables=[Observable("result.curve", dtype="array_1d")],
        )

        arr_file = tmp_path / "cat" / "curve.npy"
        arr_file.parent.mkdir(parents=True, exist_ok=True)
        expected = np.array([1.0, 2.0, 3.0])
        np.save(arr_file, expected)

        sweep.add_extractor("result.curve", "curve.npy", np.load)

        with sweep.run(k=1) as run:
            run.attach_resource("curve.npy", arr_file, resource_type="npy")
            run.extract_observables()

        values = cat._store.list_values_for_run(run.id)
        assert len(values) == 1
        assert values[0].array_key is not None


# ── harvest() ─────────────────────────────────────────────────────────────────

class TestHarvest:
    def _make_run_with_resource(self, cat, sweep, alpha, text_value, tmp_path):
        """Helper: run sweep with an attached text file containing text_value."""
        out_file = tmp_path / f"out_{alpha}.txt"
        out_file.write_text(str(text_value))

        with sweep.run(alpha=alpha) as run:
            run.attach_resource("output.txt", out_file, resource_type="text")

        return run.id

    def test_harvest_processes_completed_runs(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="harvest_test",
            parameters={"alpha": [1, 2]},
            observables=[Observable("result.value", dtype="scalar")],
        )
        sweep.add_extractor("result.value", "output.txt", lambda p: float(p.read_text()))

        self._make_run_with_resource(cat, sweep, 1, 1.1, tmp_path / "cat")
        self._make_run_with_resource(cat, sweep, 2, 2.2, tmp_path / "cat")

        n = sweep.harvest()
        assert n == 2

    def test_harvest_marks_runs_harvested(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="harvest_status",
            parameters={"alpha": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )
        sweep.add_extractor("result.value", "output.txt", lambda p: float(p.read_text()))

        run_id = self._make_run_with_resource(cat, sweep, 1, 5.5, tmp_path / "cat")

        sweep.harvest()

        db_run = cat._store.get_run(run_id)
        assert db_run.status == RunStatus.harvested

    def test_harvest_records_correct_values(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="harvest_values",
            parameters={"alpha": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )
        sweep.add_extractor("result.value", "output.txt", lambda p: float(p.read_text()))

        run_id = self._make_run_with_resource(cat, sweep, 1, 7.77, tmp_path / "cat")

        sweep.harvest()

        values = cat._store.list_values_for_run(run_id)
        assert len(values) == 1
        assert abs(values[0].scalar_value - 7.77) < 1e-9

    def test_harvest_skips_already_processed(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="harvest_skip",
            parameters={"alpha": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )
        call_count = [0]

        def counting_fn(p):
            call_count[0] += 1
            return float(p.read_text())

        sweep.add_extractor("result.value", "output.txt", counting_fn)

        self._make_run_with_resource(cat, sweep, 1, 1.0, tmp_path / "cat")

        sweep.harvest()
        sweep.harvest()  # second call should skip

        assert call_count[0] == 1

    def test_harvest_force_reprocesses(self, cat, tmp_path):
        sweep = cat.create_sweep(
            name="harvest_force",
            parameters={"alpha": [1]},
            observables=[Observable("result.value", dtype="scalar")],
        )
        call_count = [0]

        def counting_fn(p):
            call_count[0] += 1
            return float(p.read_text())

        sweep.add_extractor("result.value", "output.txt", counting_fn)

        self._make_run_with_resource(cat, sweep, 1, 1.0, tmp_path / "cat")

        sweep.harvest()
        sweep.harvest(force=True)

        assert call_count[0] == 2

    def test_harvest_skips_runs_without_resources(self, cat, sweep):
        """Runs with no attached resources should not be processed."""
        sweep.add_extractor("result.value", "output.txt", lambda p: float(p.read_text()))

        with sweep.run(alpha=1) as _run:
            pass  # no attach_resource

        n = sweep.harvest()
        assert n == 0


# ── mark_completed / mark_failed ──────────────────────────────────────────────

class TestMarkStatus:
    def test_mark_completed(self, cat, sweep):
        runs = sweep.plan([{"alpha": 1}])
        run = runs[0]
        run.mark_completed()

        db_run = cat._store.get_run(run.id)
        assert db_run.status == RunStatus.completed

    def test_mark_failed(self, cat, sweep):
        runs = sweep.plan([{"alpha": 1}])
        run = runs[0]
        run.mark_failed()

        db_run = cat._store.get_run(run.id)
        assert db_run.status == RunStatus.failed
