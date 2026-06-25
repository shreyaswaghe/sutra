"""Plot SDK helpers — body extraction, signature validation, compile-time
syntax check, scope check. End-to-end (Sweep.add_plot → DB row → schema
endpoint) is covered by tutorial/08_sdk_plots.py."""
from __future__ import annotations

import pytest

from sutra.sdk import _build_plot_config, _extract_plot_body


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
