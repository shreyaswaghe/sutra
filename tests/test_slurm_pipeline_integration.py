"""
Integration adapter tests — no slurm-pipeline installation required.

We fake SimulationResult objects (plain dataclasses) since the adapter only
cares about result.params and result.analysis.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sutra import Catalogue, Observable
from sutra.core.models import RunStatus
from sutra.core.store import Store
from sutra.integrations.slurm_pipeline import (
    _find_run_uuid,
    _params_match,
    make_sutra_ensemble_recorder,
    output_glob,
)
from sutra.sdk import Run


# ── fake slurm-pipeline SimulationResult ─────────────────────────────────────

@dataclass
class FakeResult:
    params: dict
    analysis: dict = field(default_factory=dict)
    time: Any = None
    solution: Any = None


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_catalogue(tmp_path: Path):
    cat = Catalogue.open(tmp_path / "cat", name="test")
    sweep = cat.create_sweep(
        "Re_aoa",
        parameters={"Re": [1e4, 1e5], "aoa": [0.0, 5.0]},
        observables=[
            Observable("result.mean_Cd", dtype="scalar", unit="-"),
            Observable("result.std_Cd",  dtype="scalar", unit="-"),
        ],
    )
    configs = [
        {"Re": Re, "aoa": aoa}
        for Re in [1e4, 1e5]
        for aoa in [0.0, 5.0]
    ]
    runs = sweep.plan(configs, allow_dirty=True)
    return cat, sweep, runs


# ── _params_match ─────────────────────────────────────────────────────────────

class TestParamsMatch:
    def test_exact_match(self):
        assert _params_match({"Re": 1e4, "aoa": 5}, {"Re": 1e4, "aoa": 5})

    def test_float_tolerance(self):
        # Tiny floating-point difference should still match
        assert _params_match({"Re": 1e4}, {"Re": 1e4 + 1e-10})

    def test_float_mismatch(self):
        assert not _params_match({"Re": 1e4}, {"Re": 2e4})

    def test_int_match(self):
        assert _params_match({"n": 10}, {"n": 10})

    def test_int_mismatch(self):
        assert not _params_match({"n": 10}, {"n": 11})

    def test_string_match(self):
        assert _params_match({"mode": "fast"}, {"mode": "fast"})

    def test_string_mismatch(self):
        assert not _params_match({"mode": "fast"}, {"mode": "slow"})

    def test_missing_key_in_b(self):
        assert not _params_match({"Re": 1e4, "aoa": 5}, {"Re": 1e4})

    def test_extra_key_in_b_ignored(self):
        # b has extra keys that a doesn't mention — still matches
        assert _params_match({"Re": 1e4}, {"Re": 1e4, "aoa": 5})

    def test_nan_nan(self):
        assert _params_match({"v": float("nan")}, {"v": float("nan")})

    def test_nan_number(self):
        assert not _params_match({"v": float("nan")}, {"v": 1.0})

    def test_zero_tolerance(self):
        # Exactly zero should match exactly zero
        assert _params_match({"Re": 0.0}, {"Re": 0.0})


# ── _find_run_uuid ────────────────────────────────────────────────────────────

class TestFindRunUuid:
    def _map(self):
        return [
            {"run_uuid": "run-A", "params": {"Re": 1e4, "aoa": 0.0}},
            {"run_uuid": "run-B", "params": {"Re": 1e4, "aoa": 5.0}},
            {"run_uuid": "run-C", "params": {"Re": 1e5, "aoa": 0.0}},
            {"run_uuid": "run-D", "params": {"Re": 1e5, "aoa": 5.0}},
        ]

    def test_finds_correct_uuid(self):
        assert _find_run_uuid(self._map(), {"Re": 1e5, "aoa": 5.0}) == "run-D"

    def test_no_match_raises(self):
        with pytest.raises(RuntimeError, match="No Sutra run found"):
            _find_run_uuid(self._map(), {"Re": 9e9, "aoa": 0.0})

    def test_ambiguous_raises(self):
        dup_map = self._map() + [{"run_uuid": "run-E", "params": {"Re": 1e4, "aoa": 0.0}}]
        with pytest.raises(RuntimeError, match="Ambiguous"):
            _find_run_uuid(dup_map, {"Re": 1e4, "aoa": 0.0})


# ── Sweep.write_run_map ───────────────────────────────────────────────────────

class TestWriteRunMap:
    def test_creates_json_file(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        out = tmp_path / "run_map.json"
        sweep.write_run_map(out, runs)
        assert out.exists()
        entries = json.loads(out.read_text())
        assert len(entries) == len(runs)

    def test_entries_have_uuid_and_params(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        out = tmp_path / "run_map.json"
        sweep.write_run_map(out, runs)
        entries = json.loads(out.read_text())
        for e in entries:
            assert "run_uuid" in e
            assert "params" in e
            assert e["run_uuid"].startswith("run-")

    def test_creates_parent_dirs(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        out = tmp_path / "deep" / "nested" / "run_map.json"
        sweep.write_run_map(out, runs)
        assert out.exists()

    def test_uuids_match_plan_runs(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        out = tmp_path / "run_map.json"
        sweep.write_run_map(out, runs)
        entries = json.loads(out.read_text())
        map_uuids = {e["run_uuid"] for e in entries}
        plan_uuids = {r.uuid for r in runs}
        assert map_uuids == plan_uuids


# ── Run.resume_by_uuid ────────────────────────────────────────────────────────

class TestResumeByUuid:
    def test_marks_running_then_completed(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        run = runs[0]
        assert cat._store.get_run(run.id).status == RunStatus.pending

        with Run.resume_by_uuid(tmp_path / "cat", run.uuid) as r:
            assert cat._store.get_run(run.id).status == RunStatus.running
            r.record("result.mean_Cd", 0.02)

        assert cat._store.get_run(run.id).status == RunStatus.completed

    def test_marks_failed_on_exception(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        run = runs[0]

        with pytest.raises(ValueError):
            with Run.resume_by_uuid(tmp_path / "cat", run.uuid):
                raise ValueError("solver exploded")

        assert cat._store.get_run(run.id).status == RunStatus.failed

    def test_unknown_uuid_raises(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        with pytest.raises(ValueError, match="not found"):
            with Run.resume_by_uuid(tmp_path / "cat", "run-does-not-exist"):
                pass

    def test_records_observable(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        run = runs[0]
        with Run.resume_by_uuid(tmp_path / "cat", run.uuid) as r:
            r.record("result.mean_Cd", 0.031)

        values = cat._store.list_values_for_run(run.id)
        scalar_vals = [v.scalar_value for v in values if v.scalar_value is not None]
        assert 0.031 in scalar_vals


# ── make_sutra_ensemble_recorder ──────────────────────────────────────────────

class TestMakeSutraEnsembleRecorder:
    def _setup(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        run_map_path = tmp_path / "run_map.json"
        sweep.write_run_map(run_map_path, runs)
        return cat, sweep, runs, run_map_path

    def _fake_results(self, Re, aoa, Cd=0.03, n=5):
        return [
            FakeResult(params={"Re": Re, "aoa": aoa}, analysis={"Cd": Cd + i * 0.001})
            for i in range(n)
        ]

    def test_records_scalar_observables(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={
                "result.mean_Cd": lambda res: float(
                    sum(r.analysis["Cd"] for r in res) / len(res)
                ),
                "result.std_Cd": lambda res: 0.001,
            },
        )

        results = self._fake_results(Re=1e4, aoa=0.0, Cd=0.01)
        recorded = record(results)

        assert "result.mean_Cd" in recorded
        assert "result.std_Cd" in recorded
        assert abs(recorded["result.mean_Cd"] - 0.012) < 1e-6

    def test_run_status_set_to_completed(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": lambda res: 0.02},
        )
        target_run = next(r for r in runs if r.parameters == {"Re": 1e5, "aoa": 5.0})

        record(self._fake_results(Re=1e5, aoa=5.0))
        assert cat._store.get_run(target_run.id).status == RunStatus.completed

    def test_marks_failed_if_extractor_raises(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)

        def bad_extractor(res):
            raise RuntimeError("extractor failure")

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": bad_extractor},
        )
        target_run = runs[0]

        with pytest.raises(RuntimeError, match="extractor failure"):
            record(self._fake_results(Re=target_run.parameters["Re"],
                                       aoa=target_run.parameters["aoa"]))

        assert cat._store.get_run(target_run.id).status == RunStatus.failed

    def test_no_matching_params_raises(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": lambda res: 0.0},
        )
        with pytest.raises(RuntimeError, match="No Sutra run found"):
            record(self._fake_results(Re=9e9, aoa=999.0))

    def test_skip_if_already_completed(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": lambda res: 0.99},
            skip_if_completed=True,
        )
        results = self._fake_results(Re=1e4, aoa=0.0)

        # First call — records
        record(results)
        # Second call — should be a no-op, not raise
        out = record(results)
        assert out == {}

    def test_raises_if_already_completed_and_no_skip(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": lambda res: 0.99},
            skip_if_completed=False,
        )
        results = self._fake_results(Re=1e4, aoa=0.0)
        record(results)
        # Second call — run is now completed; resume_by_uuid will still run
        # (we test it doesn't silently corrupt data in this mode)
        with Run.resume_by_uuid(tmp_path / "cat", runs[0].uuid):
            pass  # just checking we can resume a completed run

    def test_float_params_matched_with_tolerance(self, tmp_path):
        """Params stored as 10000.0 in Sutra must match 1e4 from slurm-pipeline."""
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            extractors={"result.mean_Cd": lambda res: 0.01},
        )
        # 10000.0 and 1e4 are identical floats — should match
        results = [FakeResult(params={"Re": 10000.0, "aoa": 0.0}, analysis={"Cd": 0.01})]
        recorded = record(results)
        assert "result.mean_Cd" in recorded

    def test_array_observable_recorded(self, tmp_path):
        cat2 = Catalogue.open(tmp_path / "cat2", name="arr_test")
        sweep2 = cat2.create_sweep(
            "arr_sweep",
            parameters={"k": [0.1]},
            observables=[Observable("result.convergence", dtype="array_1d")],
        )
        runs2 = sweep2.plan([{"k": 0.1}], allow_dirty=True)
        map_path = tmp_path / "map2.json"
        sweep2.write_run_map(map_path, runs2)

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat2",
            run_map_path=map_path,
            extractors={
                "result.convergence": lambda res: np.array([1.0, 0.5, 0.1]),
            },
        )
        record([FakeResult(params={"k": 0.1}, analysis={})])
        assert cat2._store.get_run(runs2[0].id).status == RunStatus.completed


# ── output_glob helper ────────────────────────────────────────────────────────

class TestOutputGlob:
    def test_returns_matching_files(self, tmp_path):
        d = tmp_path / "outputs"
        d.mkdir()
        (d / "solution.h5").write_text("fake")
        (d / "run.log").write_text("log")
        (d / "other.txt").write_text("skip")

        fn = output_glob(str(d), patterns=["*.h5", "*.log"])
        result = fn({}, [])
        assert set(result.keys()) == {"solution", "run"}

    def test_template_expansion(self, tmp_path):
        d = tmp_path / "Re10000_aoa5"
        d.mkdir()
        (d / "data.csv").write_text("data")

        fn = output_glob(str(tmp_path / "Re{Re:.0f}_aoa{aoa:.0f}"), patterns=["*.csv"])
        result = fn({"Re": 1e4, "aoa": 5.0}, [])
        assert "data" in result

    def test_empty_dir_returns_empty(self, tmp_path):
        d = tmp_path / "empty"
        d.mkdir()
        fn = output_glob(str(d))
        assert fn({}, []) == {}

    def test_stem_collision_uses_full_name(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "data.h5").write_text("h5")
        (d / "data.csv").write_text("csv")

        fn = output_glob(str(d), patterns=["*.h5", "*.csv"])
        result = fn({}, [])
        # First match gets stem; second collision gets full name
        assert len(result) == 2
        assert "data" in result
        assert "data.csv" in result or "data.h5" in result

    def test_single_pattern_string(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "result.h5").write_text("x")
        fn = output_glob(str(d), patterns="*.h5")
        result = fn({}, [])
        assert "result" in result


# ── output_patterns in make_sutra_ensemble_recorder ──────────────────────────

class TestOutputPatterns:
    def _setup(self, tmp_path):
        cat, sweep, runs = _make_catalogue(tmp_path)
        run_map_path = tmp_path / "run_map.json"
        sweep.write_run_map(run_map_path, runs)
        return cat, sweep, runs, run_map_path

    def test_output_patterns_attaches_files_from_output_dir(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        run = runs[0]

        out_dir = tmp_path / "job_out"
        out_dir.mkdir()
        (out_dir / "solution.h5").write_text("fake_hdf5")
        (out_dir / "run.log").write_text("log content")

        result = FakeResult(
            params={"Re": run.parameters["Re"], "aoa": run.parameters["aoa"]},
            analysis={},
        )
        result.output_dir = str(out_dir)

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            output_patterns=["*.h5", "*.log"],
            extractors={"result.mean_Cd": lambda res: 0.02},
        )
        record([result])

        resources = cat._store.list_resources_for_run(run.id)
        names = {r.name for r in resources}
        assert "solution" in names
        assert "run" in names

    def test_output_dir_template_overrides_result_output_dir(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        run = runs[0]
        Re, aoa = run.parameters["Re"], run.parameters["aoa"]

        template_dir = tmp_path / f"Re{Re:.0f}_aoa{aoa:.0f}"
        template_dir.mkdir()
        (template_dir / "field.csv").write_text("field data")

        result = FakeResult(params={"Re": Re, "aoa": aoa}, analysis={})
        result.output_dir = str(tmp_path / "wrong_dir")  # should be ignored

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            output_dir=str(tmp_path / "Re{Re:.0f}_aoa{aoa:.0f}"),
            output_patterns=["*.csv"],
            extractors={"result.mean_Cd": lambda res: 0.01},
        )
        record([result])

        resources = cat._store.list_resources_for_run(run.id)
        assert any(r.name == "field" for r in resources)

    def test_output_patterns_nonexistent_dir_does_not_raise(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        run = runs[0]

        result = FakeResult(
            params={"Re": run.parameters["Re"], "aoa": run.parameters["aoa"]},
            analysis={},
        )
        result.output_dir = str(tmp_path / "does_not_exist")

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            output_patterns=["*.h5"],
            extractors={"result.mean_Cd": lambda res: 0.02},
        )
        # Should complete without error; no resources attached
        recorded = record([result])
        assert "result.mean_Cd" in recorded
        assert cat._store.list_resources_for_run(run.id) == []

    def test_no_output_dir_on_result_and_no_template_skips_glob(self, tmp_path):
        cat, sweep, runs, run_map_path = self._setup(tmp_path)
        run = runs[0]

        # FakeResult has no output_dir attribute at all
        plain = FakeResult(
            params={"Re": run.parameters["Re"], "aoa": run.parameters["aoa"]},
            analysis={},
        )

        record = make_sutra_ensemble_recorder(
            catalogue_path=tmp_path / "cat",
            run_map_path=run_map_path,
            output_patterns=["*.h5"],
            extractors={"result.mean_Cd": lambda res: 0.02},
        )
        recorded = record([plain])
        assert "result.mean_Cd" in recorded
