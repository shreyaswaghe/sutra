from __future__ import annotations

import numpy as np
import pytest

from sutra import Catalogue, Observable

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


def _make_sweep(cat, dtype: str = "image_set"):
    return cat.create_sweep(
        "s", parameters={"x": [1]},
        observables=[Observable("result.slices", dtype=dtype)],
    )


def test_record_image_set_unlabelled(cat):
    sweep = _make_sweep(cat)
    frames = [np.zeros((4, 4), dtype=np.uint8), np.full((4, 4), 128, dtype=np.uint8)]
    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.slices", frames)
        rid = run.id

    [val] = cat._store.list_values_for_run(rid)
    members = cat._store.list_image_set_members(val.id)
    assert len(members) == 2
    assert [m.index for m in members] == [0, 1]
    assert all(m.label is None for m in members)


def test_record_image_set_labelled(cat):
    sweep = _make_sweep(cat)
    a = np.zeros((4, 4), dtype=np.uint8)
    b = np.full((4, 4), 128, dtype=np.uint8)
    c = np.full((4, 4), 255, dtype=np.uint8)
    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.slices", [(a, "z=0"), (b, "z=0.5"), (c, "z=1")])
        rid = run.id

    [val] = cat._store.list_values_for_run(rid)
    members = cat._store.list_image_set_members(val.id)
    assert [m.label for m in members] == ["z=0", "z=0.5", "z=1"]


def test_record_image_set_mixed_input_types(cat, tmp_path):
    sweep = _make_sweep(cat)
    pil_frame = Image.new("L", (4, 4), color=64)
    np_frame = np.full((4, 4), 200, dtype=np.uint8)
    png_file = tmp_path / "frame.png"
    Image.new("L", (4, 4), color=33).save(png_file, format="PNG")

    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.slices", [pil_frame, np_frame, png_file])
        rid = run.id

    [val] = cat._store.list_values_for_run(rid)
    assert len(cat._store.list_image_set_members(val.id)) == 3


def test_image_set_creates_one_resource_per_frame(cat):
    sweep = _make_sweep(cat)
    frames = [np.full((4, 4), v, dtype=np.uint8) for v in (0, 64, 128, 200)]
    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.slices", frames)
        rid = run.id

    resources = cat._store.list_resources_for_run(rid)
    # 4 frames → 4 resources, all of type _observable_image_set
    image_set_res = [r for r in resources if r.resource_type == "_observable_image_set"]
    assert len(image_set_res) == 4


def test_image_set_non_list_raises(cat):
    sweep = _make_sweep(cat)
    with sweep.run(allow_dirty=True, x=1) as run:
        with pytest.raises(TypeError, match="expects a list"):
            run.record("result.slices", np.zeros((4, 4)))


def test_image_set_dedup_across_runs(cat):
    """Identical frames recorded by different runs share a single resource file."""
    sweep = _make_sweep(cat)
    shared = np.full((4, 4), 50, dtype=np.uint8)

    with sweep.run(allow_dirty=True, x=1) as run:
        run.record("result.slices", [shared, shared])
        rid1 = run.id
    # Another run with the same frame
    sweep2 = cat.create_sweep(
        "s2", parameters={"y": [1]},
        observables=[Observable("result.slices", dtype="image_set")],
    )
    with sweep2.run(allow_dirty=True, y=1) as run:
        run.record("result.slices", [shared])
        rid2 = run.id

    [v1] = cat._store.list_values_for_run(rid1)
    [v2] = cat._store.list_values_for_run(rid2)
    members1 = cat._store.list_image_set_members(v1.id)
    members2 = cat._store.list_image_set_members(v2.id)
    # All frames share the same file_hash (resource_store dedup)
    res_for = lambda mid: cat._store.get_resource(mid).file_hash
    hashes = {res_for(m.resource_id) for m in members1 + members2}
    assert len(hashes) == 1
