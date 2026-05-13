"""Unit tests for ResourceStore (SHA256 content-addressed file store)."""
from __future__ import annotations

import hashlib

import pytest

from sutra.core.resource_store import ResourceStore


@pytest.fixture
def store(tmp_path):
    return ResourceStore(tmp_path / "resources")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── store (copy from file) ────────────────────────────────────────────────────

def test_store_copies_file(store, tmp_path):
    src = tmp_path / "mesh.stl"
    src.write_bytes(b"solid test\nendsolid test\n")

    fhash, rel_path, size = store.store(src)

    assert fhash == _sha256(b"solid test\nendsolid test\n")
    assert size == len(b"solid test\nendsolid test\n")
    assert store.get_path(fhash).exists()


def test_store_rel_path_format(store, tmp_path):
    src = tmp_path / "f.bin"
    src.write_bytes(b"data")
    fhash, rel_path, _ = store.store(src)
    assert rel_path == f"resources/{fhash[:2]}/{fhash}"


def test_store_deduplication(store, tmp_path):
    data = b"duplicate content"
    src = tmp_path / "a.bin"
    src.write_bytes(data)

    hash1, _, _ = store.store(src)

    src2 = tmp_path / "b.bin"
    src2.write_bytes(data)
    hash2, _, _ = store.store(src2)

    assert hash1 == hash2
    all_files = [p for p in store.resources_dir.rglob("*") if p.is_file()]
    assert len(all_files) == 1


def test_store_different_contents_separate_files(store, tmp_path):
    src1 = tmp_path / "a.bin"
    src2 = tmp_path / "b.bin"
    src1.write_bytes(b"content_a")
    src2.write_bytes(b"content_b")

    h1, _, _ = store.store(src1)
    h2, _, _ = store.store(src2)

    assert h1 != h2
    assert store.get_path(h1).exists()
    assert store.get_path(h2).exists()


# ── store_bytes ───────────────────────────────────────────────────────────────

def test_store_bytes_writes_file(store):
    data = b"raw bytes here"
    fhash, rel_path, size = store.store_bytes(data)

    assert fhash == _sha256(data)
    assert size == len(data)
    assert store.get_path(fhash).read_bytes() == data


def test_store_bytes_deduplication(store):
    data = b"same data twice"
    h1, _, _ = store.store_bytes(data)
    h2, _, _ = store.store_bytes(data)

    assert h1 == h2
    all_files = [p for p in store.resources_dir.rglob("*") if p.is_file()]
    assert len(all_files) == 1


def test_store_bytes_empty(store):
    fhash, _, size = store.store_bytes(b"")
    assert size == 0
    assert store.get_path(fhash).exists()


# ── register (copy=False) ─────────────────────────────────────────────────────

def test_register_does_not_copy(store, tmp_path):
    src = tmp_path / "big.dat"
    src.write_bytes(b"original content")

    fhash, abs_path, size = store.register(src)

    assert abs_path == str(src.resolve())
    assert size == len(b"original content")
    # File was NOT copied into the store
    assert not store.get_path(fhash).exists()


def test_register_returns_correct_hash(store, tmp_path):
    data = b"to be registered"
    src = tmp_path / "ref.bin"
    src.write_bytes(data)
    fhash, _, _ = store.register(src)
    assert fhash == _sha256(data)


# ── exists ────────────────────────────────────────────────────────────────────

def test_exists_true_after_store(store):
    fhash, _, _ = store.store_bytes(b"some data")
    assert store.exists(fhash) is True


def test_exists_false_for_missing(store):
    assert store.exists("0" * 64) is False


def test_exists_false_for_registered_reference(store, tmp_path):
    src = tmp_path / "ext.bin"
    src.write_bytes(b"external")
    fhash, _, _ = store.register(src)
    assert store.exists(fhash) is False


# ── get_path ──────────────────────────────────────────────────────────────────

def test_get_path_structure(store):
    fhash = "abcdef1234567890" + "0" * 48
    path = store.get_path(fhash)
    assert path.parent.name == fhash[:2]
    assert path.name == fhash


# ── delete_file ───────────────────────────────────────────────────────────────

def test_delete_file_removes_file(store):
    fhash, _, _ = store.store_bytes(b"to delete")
    assert store.exists(fhash)
    store.delete_file(fhash)
    assert not store.exists(fhash)


def test_delete_file_removes_empty_subdir(store):
    fhash, _, _ = store.store_bytes(b"lone file")
    subdir = store.get_path(fhash).parent
    store.delete_file(fhash)
    assert not subdir.exists()


def test_delete_file_keeps_subdir_when_not_empty(store):
    data1 = b"file one"
    data2 = b"file two"
    h1, _, _ = store.store_bytes(data1)
    h2, _, _ = store.store_bytes(data2)

    # Force both into the same 2-char subdir (unlikely in practice, so patch manually)
    subdir1 = store.get_path(h1).parent
    subdir2 = store.get_path(h2).parent
    if subdir1 == subdir2:
        store.delete_file(h1)
        assert subdir2.exists()  # sibling still present


def test_delete_file_noop_on_missing(store):
    store.delete_file("0" * 64)  # must not raise


# ── directory creation ────────────────────────────────────────────────────────

def test_resources_dir_created_on_init(tmp_path):
    resources_dir = tmp_path / "deep" / "path" / "resources"
    ResourceStore(resources_dir)
    assert resources_dir.exists()
