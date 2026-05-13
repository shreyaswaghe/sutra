"""Tests for array overlay plot type."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from sutra.ui.plot_utils import _build_overlay_figure, _auto_name, _default_card


# ── Fake array store ──────────────────────────────────────────────────────────

class _FakeStore:
    def __init__(self, arrays: dict[str, np.ndarray]):
        self._arrays = arrays

    def read_batch(self, keys: list[str]) -> dict[str, np.ndarray]:
        return {k: self._arrays[k] for k in keys if k in self._arrays}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _df(*run_ids, **param_cols) -> pd.DataFrame:
    data = {"_run_id": list(run_ids)}
    data.update(param_cols)
    return pd.DataFrame(data)


def _store(*run_ids, obs="y", length=10) -> _FakeStore:
    arrays = {}
    for i, rid in enumerate(run_ids):
        key = f"runs/{rid}/{obs}"
        arrays[key] = np.linspace(float(i), float(i + 1), length)
    return _FakeStore(arrays)


# ── _build_overlay_figure ────────────────────────────────────────────────────

class TestBuildOverlayFigure:
    def _cfg(self, **kw) -> dict:
        base = {"array_obs": "y", "x_array_obs": "", "color": "",
                "colorscale": "Viridis", "y_scale": "linear", "x_scale": "linear",
                "filter_expr": ""}
        base.update(kw)
        return base

    def test_no_array_obs_returns_message(self):
        fig = _build_overlay_figure(
            self._cfg(array_obs=""),
            _df(1, 2, Re=[1e4, 1e5]),
            _store(1, 2),
        )
        assert fig.layout.annotations[0].text == "Select an array observable."

    def test_no_array_store_returns_message(self):
        fig = _build_overlay_figure(self._cfg(), _df(1, Re=[1e4]), None)
        assert "not available" in fig.layout.annotations[0].text

    def test_empty_df_returns_message(self):
        fig = _build_overlay_figure(self._cfg(), pd.DataFrame(), _store(1))
        assert fig.data == ()

    def test_basic_overlay_two_runs(self):
        df = _df(1, 2, Re=[1e4, 1e5])
        store = _store(1, 2)
        fig = _build_overlay_figure(self._cfg(), df, store)
        assert len(fig.data) == 2
        assert all(t.mode == "lines" for t in fig.data)

    def test_x_index_used_when_no_x_array(self):
        df = _df(1, Re=[1e4])
        store = _store(1, length=5)
        fig = _build_overlay_figure(self._cfg(), df, store)
        np.testing.assert_array_equal(fig.data[0].x, [0, 1, 2, 3, 4])

    def test_x_array_obs_used_when_set(self):
        df = _df(1, Re=[1e4])
        arrays = {
            "runs/1/y": np.array([10.0, 20.0, 30.0]),
            "runs/1/x_axis": np.array([0.1, 0.2, 0.3]),
        }
        store = _FakeStore(arrays)
        fig = _build_overlay_figure(self._cfg(x_array_obs="x_axis"), df, store)
        np.testing.assert_allclose(fig.data[0].x, [0.1, 0.2, 0.3])

    def test_discrete_color_uses_qualitative_palette(self):
        df = _df(1, 2, solver=["A", "B"])
        store = _store(1, 2)
        fig = _build_overlay_figure(self._cfg(color="solver"), df, store)
        # 2 traces (no colorbar dummy trace for discrete)
        assert len(fig.data) == 2
        assert fig.data[0].line.color != fig.data[1].line.color

    def test_continuous_color_adds_colorbar_trace(self):
        df = _df(1, 2, 3, Re=[1e4, 1e5, 1e6])
        store = _store(1, 2, 3)
        fig = _build_overlay_figure(self._cfg(color="Re"), df, store)
        # N run traces + 1 invisible colorbar trace
        assert len(fig.data) == 4
        last = fig.data[-1]
        assert last.showlegend is False
        assert last.marker.showscale is True

    def test_identical_color_values_treated_as_discrete(self):
        df = _df(1, 2, Re=[5e4, 5e4])
        store = _store(1, 2)
        fig = _build_overlay_figure(self._cfg(color="Re"), df, store)
        # no colorbar trace — identical values → not continuous
        assert all(t.marker is None or not getattr(t.marker, "showscale", False)
                   for t in fig.data)

    def test_runs_missing_array_skipped(self):
        df = _df(1, 2, 3, Re=[1e4, 1e5, 1e6])
        # Only run 1 and 3 have the array
        arrays = {
            "runs/1/y": np.ones(5),
            "runs/3/y": np.ones(5) * 2,
        }
        store = _FakeStore(arrays)
        fig = _build_overlay_figure(self._cfg(), df, store)
        assert len(fig.data) == 2  # run 2 skipped

    def test_filter_expr_applied(self):
        df = _df(1, 2, 3, Re=[1e4, 1e5, 1e6])
        store = _store(1, 2, 3)
        fig = _build_overlay_figure(self._cfg(filter_expr="Re <= 1e5"), df, store)
        assert len(fig.data) == 2  # run 3 (Re=1e6) excluded

    def test_filter_no_rows_returns_message(self):
        df = _df(1, 2, Re=[1e4, 1e5])
        store = _store(1, 2)
        fig = _build_overlay_figure(self._cfg(filter_expr="Re > 1e9"), df, store)
        assert "after filter" in fig.layout.annotations[0].text

    def test_no_matching_arrays_returns_message(self):
        df = _df(1, 2, Re=[1e4, 1e5])
        store = _FakeStore({})  # no arrays at all
        fig = _build_overlay_figure(self._cfg(), df, store)
        assert "No" in fig.layout.annotations[0].text

    def test_x_scale_propagated(self):
        df = _df(1, Re=[1e4])
        store = _store(1)
        fig = _build_overlay_figure(self._cfg(x_scale="log"), df, store)
        assert fig.layout.xaxis.type == "log"

    def test_y_scale_propagated(self):
        df = _df(1, Re=[1e4])
        store = _store(1)
        fig = _build_overlay_figure(self._cfg(y_scale="log"), df, store)
        assert fig.layout.yaxis.type == "log"


# ── _auto_name for array_overlay ──────────────────────────────────────────────

class TestAutoNameOverlay:
    def test_with_obs_and_color(self):
        cfg = _default_card(0, ["Re"], ["Cd"])
        cfg["plot_type"] = "array_overlay"
        cfg["array_obs"] = "result.convergence"
        cfg["color"] = "Re"
        name = _auto_name(cfg)
        assert "overlay" in name
        assert "convergence" in name
        assert "Re" in name

    def test_with_obs_only(self):
        cfg = _default_card(0, [], [])
        cfg["plot_type"] = "array_overlay"
        cfg["array_obs"] = "result.pressure"
        cfg["color"] = ""
        name = _auto_name(cfg)
        assert "overlay" in name
        assert "pressure" in name

    def test_empty_obs(self):
        cfg = _default_card(0, [], [])
        cfg["plot_type"] = "array_overlay"
        cfg["array_obs"] = ""
        name = _auto_name(cfg)
        assert name == "array_overlay"


# ── ArrayStore.read_batch ─────────────────────────────────────────────────────

class TestArrayStoreReadBatch:
    def test_read_batch_returns_requested_keys(self, tmp_path):
        import h5py
        from sutra.core.array_store import ArrayStore

        h5 = tmp_path / "arrays.h5"
        store = ArrayStore(h5)
        a1 = np.array([1.0, 2.0, 3.0])
        a2 = np.array([4.0, 5.0])
        store.write(1, "obs_a", a1)
        store.write(2, "obs_b", a2)

        result = store.read_batch(["runs/1/obs_a", "runs/2/obs_b"])
        assert len(result) == 2
        np.testing.assert_array_equal(result["runs/1/obs_a"], a1)
        np.testing.assert_array_equal(result["runs/2/obs_b"], a2)

    def test_read_batch_skips_missing_keys(self, tmp_path):
        from sutra.core.array_store import ArrayStore
        store = ArrayStore(tmp_path / "arrays.h5")
        store.write(1, "obs", np.ones(3))
        result = store.read_batch(["runs/1/obs", "runs/99/missing"])
        assert "runs/1/obs" in result
        assert "runs/99/missing" not in result

    def test_read_batch_empty_when_file_absent(self, tmp_path):
        from sutra.core.array_store import ArrayStore
        store = ArrayStore(tmp_path / "nonexistent.h5")
        result = store.read_batch(["runs/1/obs"])
        assert result == {}
