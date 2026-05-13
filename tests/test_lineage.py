from __future__ import annotations

from pathlib import Path

import pytest

from sutra import Catalogue, Observable
from sutra.core.models import (
    EDGE_CONSUMED,
    EDGE_CONTINUED_FROM,
    EDGE_DERIVED_FROM,
    EDGE_EXTRACTED_FROM,
    EDGE_PRODUCED,
    ArtifactKind,
)


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


@pytest.fixture
def file_a(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("hello a\n")
    return p


@pytest.fixture
def file_b(tmp_path):
    p = tmp_path / "b.txt"
    p.write_text("hello b\n")
    return p


# ── Edge CRUD ─────────────────────────────────────────────────────────────────

def test_add_edge_idempotent(cat):
    store = cat._store
    e1 = store.add_edge(
        ArtifactKind.run, 1, ArtifactKind.resource, 2, EDGE_PRODUCED,
    )
    e2 = store.add_edge(
        ArtifactKind.run, 1, ArtifactKind.resource, 2, EDGE_PRODUCED,
    )
    assert e1.id == e2.id


def test_add_edge_different_relations_are_distinct(cat):
    store = cat._store
    e1 = store.add_edge(
        ArtifactKind.run, 1, ArtifactKind.resource, 2, EDGE_PRODUCED,
    )
    e2 = store.add_edge(
        ArtifactKind.run, 1, ArtifactKind.resource, 2, EDGE_CONSUMED,
    )
    assert e1.id != e2.id


def test_list_outgoing_and_incoming(cat):
    store = cat._store
    store.add_edge(ArtifactKind.run, 1, ArtifactKind.resource, 10, EDGE_PRODUCED)
    store.add_edge(ArtifactKind.run, 1, ArtifactKind.resource, 11, EDGE_PRODUCED)
    store.add_edge(ArtifactKind.run, 2, ArtifactKind.resource, 10, EDGE_PRODUCED)

    out = store.list_outgoing_edges(ArtifactKind.run, 1)
    assert {e.child_id for e in out} == {10, 11}

    incoming = store.list_incoming_edges(ArtifactKind.resource, 10)
    assert {e.parent_id for e in incoming} == {1, 2}


def test_relation_filter(cat):
    store = cat._store
    store.add_edge(ArtifactKind.resource, 1, ArtifactKind.run, 2, EDGE_CONSUMED)
    store.add_edge(ArtifactKind.resource, 1, ArtifactKind.resource, 3, EDGE_DERIVED_FROM)
    out = store.list_outgoing_edges(
        ArtifactKind.resource, 1, relations=[EDGE_CONSUMED],
    )
    assert len(out) == 1
    assert out[0].relation == EDGE_CONSUMED


# ── Auto-edge creation via SDK ────────────────────────────────────────────────

def test_attach_resource_records_produced_edge(cat, file_a):
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.attach_resource("out", file_a, resource_type="output")
        run_id = run.id

    edges = cat._store.list_outgoing_edges(ArtifactKind.run, run_id)
    produced = [e for e in edges if e.relation == EDGE_PRODUCED]
    assert len(produced) == 1
    assert produced[0].child_kind == ArtifactKind.resource


def test_image_observable_records_both_edges(cat):
    import numpy as np
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.img", dtype="image")],
    )
    with sweep.run(x=1) as run:
        run.record("result.img", np.zeros((4, 4), dtype=np.uint8))
        run_id = run.id

    # Image recording creates a resource (auto-named, run produced it) and
    # then an observable_value extracted from it.
    produced = cat._store.list_outgoing_edges(
        ArtifactKind.run, run_id, relations=[EDGE_PRODUCED],
    )
    assert len(produced) == 1
    res_id = produced[0].child_id

    extracted = cat._store.list_outgoing_edges(
        ArtifactKind.resource, res_id, relations=[EDGE_EXTRACTED_FROM],
    )
    assert len(extracted) == 1
    assert extracted[0].child_kind == ArtifactKind.observable_value


# ── Library resources ─────────────────────────────────────────────────────────

def test_library_resource_has_no_producing_run(cat, file_a):
    res = cat.add_resource("config", file_a, resource_type="config")
    assert res.run_id is None
    # No produced edge — only library, no producer
    edges = cat._store.list_incoming_edges(
        ArtifactKind.resource, res.id, relations=[EDGE_PRODUCED],
    )
    assert edges == []


def test_use_resource_records_consumed_edge(cat, file_a):
    cfg = cat.add_resource("config", file_a)
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.use_resource(cfg.id, role="input")
        run_id = run.id

    edges = cat._store.list_outgoing_edges(
        ArtifactKind.resource, cfg.id, relations=[EDGE_CONSUMED],
    )
    assert len(edges) == 1
    assert edges[0].child_kind == ArtifactKind.run
    assert edges[0].child_id == run_id
    assert edges[0].role == "input"


def test_derived_from_chain(cat, file_a, file_b):
    parent = cat.add_resource("geom", file_a, resource_type="geometry")
    child = cat.add_resource(
        "mesh", file_b, resource_type="mesh", derived_from=[parent.id],
    )
    edges = cat._store.list_outgoing_edges(
        ArtifactKind.resource, parent.id, relations=[EDGE_DERIVED_FROM],
    )
    assert len(edges) == 1
    assert edges[0].child_id == child.id


def test_continue_from_records_edge(cat):
    sweep = cat.create_sweep(
        "s", {"x": [1, 2]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as r1:
        r1_id = r1.id
    with sweep.run(x=2) as r2:
        r2.continue_from(r1_id)
        r2_id = r2.id

    edges = cat._store.list_outgoing_edges(
        ArtifactKind.run, r1_id, relations=[EDGE_CONTINUED_FROM],
    )
    assert len(edges) == 1
    assert edges[0].child_id == r2_id


# ── Lineage traversal ─────────────────────────────────────────────────────────

def test_lineage_down_walks_breadth_first(cat, file_a):
    cfg = cat.add_resource("config", file_a)
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.use_resource(cfg.id)
        run.record("result.y", 1.0)

    result = cat.lineage("resource", cfg.id, direction="down", max_depth=5)
    kinds = [r["kind"] for r in result]
    # config → run (depth 1) ; scalar observable_value has no edge (no resource source)
    assert ("run" in kinds)
    run_entry = next(r for r in result if r["kind"] == "run")
    assert run_entry["depth"] == 1
    assert run_entry["relation"] == EDGE_CONSUMED


def test_lineage_up(cat, file_a):
    """Walking up from an output should find its producing run."""
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.attach_resource("out", file_a, resource_type="output")
        run_id = run.id

    # Find the produced resource
    resources = cat._store.list_resources_for_run(run_id)
    out_res_id = resources[0].id

    up = cat.lineage("resource", out_res_id, direction="up", max_depth=5)
    kinds = [r["kind"] for r in up]
    assert "run" in kinds


def test_lineage_depth_cap(cat, file_a):
    # Build a chain: r0 → r1 → r2 → r3 via derived_from
    chain = [cat.add_resource("r0", file_a)]
    for i in range(1, 4):
        f = file_a.parent / f"r{i}.txt"
        f.write_text(f"r{i}\n")
        chain.append(
            cat.add_resource(f"r{i}", f, derived_from=[chain[-1].id])
        )

    capped = cat.lineage(
        "resource", chain[0].id, direction="down", max_depth=2,
    )
    depths = [r["depth"] for r in capped]
    assert max(depths) == 2  # r1 and r2, no r3
    full = cat.lineage(
        "resource", chain[0].id, direction="down", max_depth=10,
    )
    assert {r["id"] for r in full} == {chain[1].id, chain[2].id, chain[3].id}


def test_lineage_avoids_cycles(cat, file_a, file_b):
    # Create an artificial cycle via direct edge inserts: A → B → A
    a = cat.add_resource("a", file_a)
    b = cat.add_resource("b", file_b)
    store = cat._store
    store.add_edge(ArtifactKind.resource, a.id, ArtifactKind.resource, b.id, "x")
    store.add_edge(ArtifactKind.resource, b.id, ArtifactKind.resource, a.id, "x")

    result = cat.lineage("resource", a.id, direction="down", max_depth=10)
    # Should not loop forever; result reaches b but stops at the visited check
    ids = [(r["kind"], r["id"]) for r in result]
    assert ("resource", b.id) in ids
    assert ids.count(("resource", b.id)) == 1


# ── Staleness ─────────────────────────────────────────────────────────────────

def test_propagate_staleness_from_resource(cat, file_a):
    cfg = cat.add_resource("config", file_a)
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.use_resource(cfg.id)
        run.record("result.y", 1.0)
        run_id = run.id

    marked = cat.mark_resource_stale(cfg.id)
    assert marked >= 1
    stale = cat.list_stale()
    stale_kinds = {s["kind"] for s in stale}
    assert "run" in stale_kinds
    # The recorded scalar is not connected to the resource via lineage edges
    # (scalars have no resource_id), so it stays fresh. This is expected.


def test_propagate_staleness_reaches_extracted_observables(cat, file_a):
    """Image observables are file-backed → resource → observable_value chain exists."""
    import numpy as np
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.img", dtype="image")],
    )
    with sweep.run(x=1) as run:
        run.record("result.img", np.zeros((2, 2), dtype=np.uint8))

    # Find the recorded resource
    resources = list(cat._store.list_outgoing_edges(
        ArtifactKind.run, 1, relations=[EDGE_PRODUCED],
    ))
    assert resources
    res_id = resources[0].child_id

    marked = cat._store.propagate_staleness(ArtifactKind.resource, res_id)
    # Should mark the observable_value (downstream via extracted_from). The run
    # is also reachable? No — run is upstream of resource, not downstream.
    assert marked >= 1
    stale = cat.list_stale()
    stale_kinds = {s["kind"] for s in stale}
    assert "observable_value" in stale_kinds


def test_clear_staleness(cat):
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.record("result.y", 1.0)
        run_id = run.id

    cat._store.mark_stale(ArtifactKind.run, run_id, value=True)
    assert any(s["id"] == run_id for s in cat.list_stale(kinds=["run"]))
    cat._store.clear_staleness(ArtifactKind.run, run_id)
    assert not any(s["id"] == run_id for s in cat.list_stale(kinds=["run"]))


# ── replace_resource ──────────────────────────────────────────────────────────

def test_replace_resource_changes_hash_and_propagates_stale(cat, file_a, file_b):
    cfg = cat.add_resource("config", file_a, resource_type="config")
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(allow_dirty=True, x=1) as run:
        run.use_resource(cfg.id, role="input")
        run.record("result.y", 1.0)

    result = cat.replace_resource(cfg.id, file_b)

    # Hash updated to the new file's content
    assert result["old_hash"] != result["new_hash"]
    assert result["new_hash"] == cat._store.get_resource(cfg.id).file_hash

    # The downstream run flagged stale (file_b conceptually changed the inputs)
    assert result["stale_artifacts"] >= 1
    stale = cat.list_stale()
    assert any(s["kind"] == "run" for s in stale)


def test_replace_resource_preserves_identity_and_edges(cat, file_a, file_b):
    cfg = cat.add_resource("config", file_a)
    sweep = cat.create_sweep(
        "s", {"x": [1]}, [Observable("result.y", dtype="scalar")],
    )
    with sweep.run(allow_dirty=True, x=1) as run:
        run.use_resource(cfg.id)
        run_id = run.id

    edges_before = cat._store.list_outgoing_edges(ArtifactKind.resource, cfg.id)
    cat.replace_resource(cfg.id, file_b)
    edges_after = cat._store.list_outgoing_edges(ArtifactKind.resource, cfg.id)

    # Same edges, same resource id — only the file content changed
    assert {e.id for e in edges_before} == {e.id for e in edges_after}
    assert cat._store.get_resource(cfg.id).id == cfg.id


def test_replace_resource_missing_raises(cat, file_a):
    with pytest.raises(ValueError, match="not found"):
        cat.replace_resource(99999, file_a)
