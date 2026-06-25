"""Cache + cache-key + status-signature invariants for plot_exec.

Worker rendering is exercised by test_plot_exec_audit (slow); this file
hits only the in-memory cache helpers — fast, deterministic, no
matplotlib import."""
from __future__ import annotations

from sutra.api import plot_exec


# ── status_signature: order-independent ─────────────────────────────────


def test_status_signature_order_independent():
    a = plot_exec.status_signature([(1, "completed"), (2, "pending")])
    b = plot_exec.status_signature([(2, "pending"), (1, "completed")])
    assert a == b


def test_status_signature_changes_with_status():
    a = plot_exec.status_signature([(1, "pending")])
    b = plot_exec.status_signature([(1, "completed")])
    assert a != b


def test_status_signature_changes_with_membership():
    """Adding / removing a run busts the signature."""
    a = plot_exec.status_signature([(1, "completed"), (2, "completed")])
    b = plot_exec.status_signature([(1, "completed")])
    assert a != b


# ── cache_key: deterministic on (script, sweeps, sigs) ──────────────────


def test_cache_key_deterministic():
    k1 = plot_exec.cache_key(script="ax.plot([0,1])", sweep_uuids=["s1"],
                             status_signature="sig")
    k2 = plot_exec.cache_key(script="ax.plot([0,1])", sweep_uuids=["s1"],
                             status_signature="sig")
    assert k1 == k2


def test_cache_key_differs_on_script_change():
    k1 = plot_exec.cache_key(script="A", sweep_uuids=["s1"], status_signature="sig")
    k2 = plot_exec.cache_key(script="B", sweep_uuids=["s1"], status_signature="sig")
    assert k1 != k2


def test_cache_key_differs_on_status_change():
    k1 = plot_exec.cache_key(script="A", sweep_uuids=["s1"], status_signature="x")
    k2 = plot_exec.cache_key(script="A", sweep_uuids=["s1"], status_signature="y")
    assert k1 != k2


def test_cache_key_differs_on_sweep_uuids_change():
    k1 = plot_exec.cache_key(script="A", sweep_uuids=["s1"], status_signature="x")
    k2 = plot_exec.cache_key(script="A", sweep_uuids=["s1", "s2"], status_signature="x")
    assert k1 != k2


def test_cache_key_sweep_uuids_none_distinct_from_empty_list():
    """A 'null' scope (all sweeps auto-included) and an empty curated list
    have different render semantics — keys must not collide."""
    k_null  = plot_exec.cache_key(script="A", sweep_uuids=None,  status_signature="x")
    k_empty = plot_exec.cache_key(script="A", sweep_uuids=[],    status_signature="x")
    assert k_null != k_empty


# ── cache get/put + LRU eviction ────────────────────────────────────────


def test_cache_put_get_roundtrip():
    # Reach in and reset, then probe.
    plot_exec._CACHE.clear()
    plot_exec.cache_put("k1", b"PNG", 'W/"e"', stdout="hello\n")
    hit = plot_exec.cache_get("k1")
    assert hit is not None
    png, etag, stdout = hit
    assert png == b"PNG"
    assert etag == 'W/"e"'
    assert stdout == "hello\n"


def test_cache_miss_returns_none():
    plot_exec._CACHE.clear()
    assert plot_exec.cache_get("never-stored") is None


def test_cache_lru_evicts_oldest():
    plot_exec._CACHE.clear()
    original_max = plot_exec._CACHE_MAX
    plot_exec._CACHE_MAX = 3
    try:
        for i in range(5):
            plot_exec.cache_put(f"k{i}", b"x", "e")
        # 3-slot LRU after 5 inserts: keeps the last 3 inserted.
        assert plot_exec.cache_get("k0") is None
        assert plot_exec.cache_get("k1") is None
        assert plot_exec.cache_get("k2") is not None
        assert plot_exec.cache_get("k3") is not None
        assert plot_exec.cache_get("k4") is not None
    finally:
        plot_exec._CACHE_MAX = original_max
        plot_exec._CACHE.clear()


def test_cache_lru_bumps_recency_on_get():
    plot_exec._CACHE.clear()
    original_max = plot_exec._CACHE_MAX
    plot_exec._CACHE_MAX = 2
    try:
        plot_exec.cache_put("old", b"x", "e")
        plot_exec.cache_put("mid", b"x", "e")
        # Touch 'old' so it moves to the end of LRU
        plot_exec.cache_get("old")
        plot_exec.cache_put("new", b"x", "e")    # evicts 'mid', not 'old'
        assert plot_exec.cache_get("old") is not None
        assert plot_exec.cache_get("mid") is None
        assert plot_exec.cache_get("new") is not None
    finally:
        plot_exec._CACHE_MAX = original_max
        plot_exec._CACHE.clear()


# ── audit_log: best-effort writer ───────────────────────────────────────


def test_audit_log_creates_parent_dir(tmp_path):
    log_path = tmp_path / "deep" / "nested" / "code_plots.log"
    plot_exec.audit_log(
        log_path=log_path, plot_uuid="nplot-x", script="pass",
        success=True, ms=12.3,
    )
    assert log_path.exists()
    line = log_path.read_text().strip()
    import json
    rec = json.loads(line)
    assert rec["plot_uuid"] == "nplot-x"
    assert rec["success"] is True
    assert rec["render_ms"] == 12.3
    assert len(rec["script_sha"]) == 16


def test_audit_log_append_ordering(tmp_path):
    log_path = tmp_path / "code_plots.log"
    plot_exec.audit_log(log_path=log_path, plot_uuid="a", script="x",
                        success=True, ms=1.0)
    plot_exec.audit_log(log_path=log_path, plot_uuid="b", script="y",
                        success=False, ms=2.0, error="boom")
    lines = log_path.read_text().splitlines()
    assert len(lines) == 2
    import json
    a, b = json.loads(lines[0]), json.loads(lines[1])
    assert a["plot_uuid"] == "a" and a["success"] is True
    assert b["plot_uuid"] == "b" and b["success"] is False
    assert b["error"] == "boom"


def test_audit_log_failure_is_silent(tmp_path):
    """Audit log MUST NOT raise even if the path is unwritable — a failed
    log line cannot break a successful render."""
    # An unwritable target: a directory that's actually a file.
    fake_dir = tmp_path / "bad"
    fake_dir.write_text("not a dir")
    log_path = fake_dir / "code_plots.log"
    # Should not raise.
    plot_exec.audit_log(
        log_path=log_path, plot_uuid="x", script="x",
        success=True, ms=0.0,
    )
