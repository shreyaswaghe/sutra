"""Plot SDK helpers — body extraction, signature validation, compile-time
syntax check, scope check — plus end-to-end coverage of Sweep / Study /
Catalogue add_plot + their decorator forms."""
from __future__ import annotations

import pytest

from sutra.sdk import _build_plot_config, _extract_plot_body


@pytest.fixture
def cat(tmp_path):
    """Catalogue with one sweep, one run, and a study containing the sweep."""
    from sutra import Catalogue, Observable
    c = Catalogue.open(tmp_path / "cat", reset=True)
    c.declare_observables([Observable("result.x", dtype="scalar")])
    sw = c.create_sweep(name="sw", parameters={"a": [1, 2]}, observables=["result.x"])
    with sw.run(a=1) as r:
        r.record("result.x", 0.5)
    return c


def test_extracts_function_body():
    def f(df, ax):
        sub = df.dropna(subset=["T"])
        ax.scatter(sub["T"], sub["chi"])

    body = _extract_plot_body(f)
    assert "sub = df.dropna" in body
    assert "def " not in body          # def line stripped
    assert body.startswith("sub")      # dedented to column 0


def test_unknown_param_rejected():
    def bad(df, axe):                  # noqa: F841 — `axe` is the test
        pass

    with pytest.raises(ValueError, match="axe"):
        _extract_plot_body(bad)


def test_bad_syntax_rejected_at_build():
    with pytest.raises(SyntaxError):
        _build_plot_config(
            source="ax.scatter(", sweep_uuids=None,
            scope="sweep", figsize=None, dpi=None,
        )


def test_bad_scope_rejected():
    with pytest.raises(ValueError, match="scope"):
        _build_plot_config(
            source="pass", sweep_uuids=None,
            scope="wrong", figsize=None, dpi=None,
        )


def test_extractor_decorator_registers_extractor(tmp_path):
    """@sweep.extractor / @sweep.visualizer are pure sugar over add_*: they
    must push the same ExtractorDef the imperative form does."""
    from sutra import Catalogue, Observable

    cat = Catalogue.open(tmp_path / "cat", reset=True)
    cat.declare_observables([Observable("result.x", dtype="scalar")])
    sweep = cat.create_sweep(
        name="sw", parameters={"a": [1]},
        observables=["result.x"],
    )
    assert sweep._extractors == []

    @sweep.extractor(observable="result.x", resource="trace.txt")
    def my_extractor(path):
        return float(path.read_text().strip())

    assert len(sweep._extractors) == 1
    edef = sweep._extractors[0]
    assert edef.observable == "result.x"
    assert edef.resource_name == "trace.txt"
    # Decorator returns the function unchanged so it remains callable.
    assert my_extractor is edef.fn


def test_config_shape_matches_ui_editor():
    cfg = _build_plot_config(
        source="ax.scatter([0,1],[0,1])",
        sweep_uuids=["sweep-abc"],
        scope="per_run",
        figsize=(7.0, 4.0),
        dpi=140,
    )
    assert cfg["plot_type"] == "code_plot"
    assert cfg["scope"] == "per_run"
    assert cfg["sweep_uuids"] == ["sweep-abc"]
    assert cfg["figsize"] == [7.0, 4.0]
    assert cfg["dpi"] == 140
    assert cfg["source"].endswith("\n")


# ── End-to-end: Sweep / Study / Catalogue ──────────────────────────────


def test_sweep_add_plot_creates_db_row(cat):
    sw = cat._store.list_sweeps(cat._id)[0]
    sweep = cat.create_sweep.__self__  # noqa: B018 — silences linter
    sweep = next(iter(cat._store.list_sweeps(cat._id)))  # row
    from sutra.sdk import Sweep
    sw_sdk = Sweep(sweep.id, cat._store, cat._array_store, cat._resource_store)
    plot = sw_sdk.add_plot(
        name="x vs a",
        source='ax.scatter(df["a"], df["result.x"])',
    )
    assert plot.uuid.startswith("nplot-")
    cfg = _config(plot)
    assert cfg["plot_type"] == "code_plot"
    assert cfg["sweep_uuids"] == [sw.uuid]
    assert cfg["scope"] == "sweep"


def test_sweep_plot_decorator_factory_form(cat):
    sw_sdk = _sweep_sdk(cat)

    @sw_sdk.plot(name="entropy", scope="per_run", figsize=(7, 4))
    def _(df, ax):
        ax.scatter(df["a"], df["result.x"])

    plot = _plot_named(cat, "entropy")
    cfg = _config(plot)
    assert cfg["scope"] == "per_run"
    assert cfg["figsize"] == [7.0, 4.0]
    assert 'ax.scatter(df["a"]' in cfg["source"]


def test_sweep_plot_decorator_bare_form(cat):
    """@sweep.plot used without parens uses the function name as the plot name."""
    sw_sdk = _sweep_sdk(cat)

    @sw_sdk.plot
    def chi_vs_a(df, ax):
        ax.plot(df["a"], df["result.x"])

    plot = _plot_named(cat, "chi_vs_a")
    assert "ax.plot" in _config(plot)["source"]


def test_upsert_by_name_overwrites_source(cat):
    sw_sdk = _sweep_sdk(cat)
    sw_sdk.add_plot(name="iter", source="ax.plot([0, 1], [0, 1])")
    first_uuid = _plot_named(cat, "iter").uuid

    sw_sdk.add_plot(name="iter", source="ax.bar([0, 1], [1, 2])")
    second = _plot_named(cat, "iter")
    assert second.uuid == first_uuid                    # same row, upsert
    assert "ax.bar" in _config(second)["source"]


def test_study_add_plot_snapshots_sweep_uuids(cat):
    sw_row = cat._store.list_sweeps(cat._id)[0]
    other = cat.create_sweep(name="other", parameters={"b": [1]}, observables=["result.x"])

    study = cat.create_study(name="combo", sweeps=[_sweep_sdk(cat), other])
    plot = study.add_plot(name="combined", source="ax.scatter(df['a'], df['result.x'])")

    uuids = set(_config(plot)["sweep_uuids"])
    assert sw_row.uuid in uuids
    assert other._store.get_sweep(other._id).uuid in uuids


def test_study_add_plot_requires_member_sweep(cat):
    study = cat.create_study(name="empty")
    with pytest.raises(ValueError, match="no sweeps"):
        study.add_plot(name="x", source="pass")


def test_catalogue_add_plot_sweep_uuids_none(cat):
    plot = cat.add_plot(name="global", source='ax.bar(df["sweep_name"].unique(), [1])')
    assert _config(plot)["sweep_uuids"] is None


# ── Helpers ────────────────────────────────────────────────────────────


def _sweep_sdk(cat):
    from sutra.sdk import Sweep
    sw_row = cat._store.list_sweeps(cat._id)[0]
    return Sweep(sw_row.id, cat._store, cat._array_store, cat._resource_store)


def _plot_named(cat, name: str):
    return next(p for p in cat._store.list_named_plots(cat._id) if p.name == name)


def _config(plot):
    import json
    return json.loads(plot.config_json)
