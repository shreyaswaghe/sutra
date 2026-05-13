"""Unit tests for ArrayStore (HDF5-backed array persistence)."""
from __future__ import annotations

import numpy as np
import pytest

from sutra.core.array_store import ArrayStore


@pytest.fixture
def store(tmp_path):
    return ArrayStore(tmp_path / "arrays.h5")


# ── write / read round-trips ──────────────────────────────────────────────────

def test_write_and_read_1d(store):
    arr = np.array([1.0, 2.0, 3.0, 4.0])
    key = store.write(1, "result.y", arr)
    loaded = store.read(key)
    np.testing.assert_array_equal(loaded, arr)


def test_write_and_read_2d(store):
    arr = np.random.rand(8, 16)
    key = store.write(2, "result.pressure", arr)
    loaded = store.read(key)
    assert loaded.shape == (8, 16)
    np.testing.assert_array_almost_equal(loaded, arr)


def test_write_and_read_3d(store):
    arr = np.ones((4, 5, 6), dtype=np.float32)
    key = store.write(3, "result.volume", arr)
    loaded = store.read(key)
    assert loaded.shape == (4, 5, 6)


def test_key_format(store):
    key = store.write(10, "result.curve", np.array([1.0]))
    assert key == "runs/10/result.curve"


def test_dotted_name_with_slash_is_sanitized(store):
    """Observable names with '/' must not create nested HDF5 groups unexpectedly."""
    arr = np.array([1.0, 2.0])
    key = store.write(5, "stage/obs", arr)
    assert "/" not in key.split("runs/5/")[1]
    np.testing.assert_array_equal(store.read(key), arr)


def test_write_overwrites_existing(store):
    store.write(1, "result.y", np.array([1.0, 2.0]))
    store.write(1, "result.y", np.array([9.0, 8.0, 7.0]))
    loaded = store.read("runs/1/result.y")
    np.testing.assert_array_equal(loaded, [9.0, 8.0, 7.0])


def test_multiple_observables_same_run(store):
    store.write(1, "obs.a", np.array([1.0]))
    store.write(1, "obs.b", np.array([2.0, 3.0]))
    np.testing.assert_array_equal(store.read("runs/1/obs.a"), [1.0])
    np.testing.assert_array_equal(store.read("runs/1/obs.b"), [2.0, 3.0])


def test_multiple_runs_independent(store):
    store.write(1, "result.y", np.array([1.0]))
    store.write(2, "result.y", np.array([2.0]))
    np.testing.assert_array_equal(store.read("runs/1/result.y"), [1.0])
    np.testing.assert_array_equal(store.read("runs/2/result.y"), [2.0])


# ── exists ────────────────────────────────────────────────────────────────────

def test_exists_returns_true_after_write(store):
    key = store.write(1, "obs", np.array([1.0]))
    assert store.exists(key) is True


def test_exists_returns_false_for_missing_key(store):
    store.write(1, "obs", np.array([1.0]))
    assert store.exists("runs/1/nonexistent") is False


def test_exists_returns_false_when_no_h5_file(tmp_path):
    s = ArrayStore(tmp_path / "new.h5")
    assert s.exists("runs/1/anything") is False


# ── delete_run ────────────────────────────────────────────────────────────────

def test_delete_run_removes_data(store):
    key = store.write(1, "obs", np.array([1.0, 2.0]))
    assert store.exists(key)
    store.delete_run(1)
    assert not store.exists(key)


def test_delete_run_removes_all_observables_for_run(store):
    store.write(1, "obs.a", np.array([1.0]))
    store.write(1, "obs.b", np.array([2.0]))
    store.delete_run(1)
    assert not store.exists("runs/1/obs.a")
    assert not store.exists("runs/1/obs.b")


def test_delete_run_does_not_affect_other_runs(store):
    store.write(1, "obs", np.array([1.0]))
    store.write(2, "obs", np.array([2.0]))
    store.delete_run(1)
    assert store.exists("runs/2/obs")


def test_delete_run_no_error_if_h5_absent(tmp_path):
    s = ArrayStore(tmp_path / "missing.h5")
    s.delete_run(99)  # must not raise


def test_delete_run_no_error_if_run_key_absent(store):
    store.write(1, "obs", np.array([1.0]))
    store.delete_run(999)  # run 999 never written — must not raise


# ── data types ────────────────────────────────────────────────────────────────

def test_integer_array_roundtrip(store):
    arr = np.arange(10, dtype=np.int32)
    key = store.write(1, "counts", arr)
    loaded = store.read(key)
    np.testing.assert_array_equal(loaded, arr)


def test_large_array_compressed(store):
    arr = np.random.rand(1000, 1000)
    key = store.write(1, "big", arr)
    loaded = store.read(key)
    assert loaded.shape == (1000, 1000)
    np.testing.assert_array_almost_equal(loaded, arr)
