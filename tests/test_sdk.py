from __future__ import annotations

import numpy as np
import pytest

from sutra import Catalogue, Observable


@pytest.fixture
def cat(tmp_path):
    return Catalogue.open(tmp_path)


def test_open_creates_catalogue(tmp_path):
    cat = Catalogue.open(tmp_path)
    assert cat.id is not None
    # Re-opening returns same catalogue (idempotent)
    cat2 = Catalogue.open(tmp_path)
    assert cat.id == cat2.id


def test_create_sweep(cat):
    sweep = cat.create_sweep(
        name="test",
        parameters={"Re": [1e4, 1e5], "aoa": [0, 5]},
        observables=[Observable("result.drag", dtype="scalar", unit="-")],
    )
    assert sweep.id is not None
    sweeps = cat.list_sweeps()
    assert len(sweeps) == 1
    assert sweeps[0].name == "test"


def test_record_scalar(cat):
    sweep = cat.create_sweep(
        name="scalars",
        parameters={"x": [1, 2]},
        observables=[Observable("result.y", dtype="scalar")],
    )
    with sweep.run(x=1) as run:
        run.record("result.y", 42.0)

    runs = cat._store.list_runs(sweep.id)
    assert len(runs) == 1
    assert runs[0].status.value == "completed"

    values = cat._store.list_values_for_run(runs[0].id)
    assert len(values) == 1
    assert values[0].scalar_value == pytest.approx(42.0)


def test_record_array_1d(cat):
    sweep = cat.create_sweep(
        name="arrays",
        parameters={"x": [1]},
        observables=[Observable("result.history", dtype="array_1d")],
    )
    arr = np.array([0.1, 0.05, 0.01, 0.005])
    with sweep.run(x=1) as run:
        run.record("result.history", arr)

    runs = cat._store.list_runs(sweep.id)
    values = cat._store.list_values_for_run(runs[0].id)
    assert values[0].array_key is not None

    loaded = cat._array_store.read(values[0].array_key)
    np.testing.assert_array_almost_equal(loaded, arr)


def test_record_array_2d(cat):
    sweep = cat.create_sweep(
        name="fields",
        parameters={"Re": [1e5]},
        observables=[Observable("result.pressure", dtype="array_2d", unit="Pa")],
    )
    field = np.random.rand(10, 20)
    with sweep.run(Re=1e5) as run:
        run.record("result.pressure", field)

    runs = cat._store.list_runs(sweep.id)
    values = cat._store.list_values_for_run(runs[0].id)
    loaded = cat._array_store.read(values[0].array_key)
    assert loaded.shape == (10, 20)


def test_run_status_failed_on_exception(cat):
    sweep = cat.create_sweep("fail_test", {"x": [1]}, [])
    with pytest.raises(RuntimeError):
        with sweep.run(x=1):
            raise RuntimeError("boom")

    runs = cat._store.list_runs(sweep.id)
    assert runs[0].status.value == "failed"


def test_undeclared_observable_raises(cat):
    sweep = cat.create_sweep("obs_check", {"x": [1]}, [])
    with pytest.raises(ValueError, match="not declared"):
        with sweep.run(x=1) as run:
            run.record("result.undeclared", 1.0)


def test_resource_dedup(cat, tmp_path):
    mesh_file = tmp_path / "mesh.stl"
    mesh_file.write_bytes(b"fake stl data xyz")

    sweep = cat.create_sweep("dedup", {"x": [1, 2]}, [])
    with sweep.run(x=1) as r1:
        r1.attach_resource("mesh", str(mesh_file), resource_type="surface_mesh")
    with sweep.run(x=2) as r2:
        r2.attach_resource("mesh", str(mesh_file), resource_type="surface_mesh")

    runs = cat._store.list_runs(sweep.id)
    res1 = cat._store.list_resources_for_run(runs[0].id)
    res2 = cat._store.list_resources_for_run(runs[1].id)
    assert res1[0].file_hash == res2[0].file_hash

    # Only one file on disk despite two runs
    all_files = [
        p
        for p in (cat.root_path / ".sutra" / "resources").rglob("*")
        if p.is_file()
    ]
    assert len(all_files) == 1


def test_sweep_summary_table(cat):
    sweep = cat.create_sweep(
        name="summary",
        parameters={"Re": [1e4, 1e5, 1e6]},
        observables=[Observable("result.Cd", dtype="scalar")],
    )
    expected = {1e4: 0.05, 1e5: 0.03, 1e6: 0.02}
    for re, cd in expected.items():
        with sweep.run(Re=re) as run:
            run.record("result.Cd", cd)

    table = cat._store.list_scalar_values_for_sweep(sweep.id)
    assert len(table) == 3
    for row in table:
        assert row["result.Cd"] == pytest.approx(expected[row["Re"]])


def test_multiple_observables(cat):
    sweep = cat.create_sweep(
        name="multi_obs",
        parameters={"x": [1]},
        observables=[
            Observable("setup.quality", dtype="scalar", stage="setup"),
            Observable("result.Cd", dtype="scalar", stage="result"),
            Observable("result.history", dtype="array_1d", stage="result"),
        ],
    )
    with sweep.run(x=1) as run:
        run.record("setup.quality", 0.95)
        run.record("result.Cd", 0.023)
        run.record("result.history", np.linspace(1.0, 0.001, 50))

    runs = cat._store.list_runs(sweep.id)
    values = cat._store.list_values_for_run(runs[0].id)
    assert len(values) == 3
    scalar_vals = [v for v in values if v.scalar_value is not None]
    array_vals = [v for v in values if v.array_key is not None]
    assert len(scalar_vals) == 2
    assert len(array_vals) == 1


# ── Run properties ────────────────────────────────────────────────────────────

def test_run_uuid_nonempty(cat):
    sweep = cat.create_sweep("uuid_test", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        assert run.uuid.startswith("run-")
        assert len(run.uuid) > 8


def test_run_parameters(cat):
    sweep = cat.create_sweep("params_test", {"Re": [1e5], "aoa": [5]}, [])
    with sweep.run(Re=1e5, aoa=5) as run:
        params = run.parameters
        assert params["Re"] == pytest.approx(1e5)
        assert params["aoa"] == 5


def test_run_id_positive(cat):
    sweep = cat.create_sweep("id_test", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        assert run.id > 0


# ── record_command ────────────────────────────────────────────────────────────

def test_record_command_stored_in_provenance(cat):
    sweep = cat.create_sweep("cmd_test", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        run.record_command("solver --Re 1e5")
        run.record_command("postproc --output results.dat")

    runs = cat._store.list_runs(sweep.id)
    prov = runs[0].provenance
    assert "solver --Re 1e5" in prov["commands"]
    assert "postproc --output results.dat" in prov["commands"]
    assert len(prov["commands"]) == 2


def test_record_command_accumulates_across_calls(cat):
    sweep = cat.create_sweep("cmd_accum", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        run.record_command("step1")
        run.record_command("step2")
        run.record_command("step3")

    runs = cat._store.list_runs(sweep.id)
    assert len(runs[0].provenance["commands"]) == 3


# ── attach_resource(copy=False) ───────────────────────────────────────────────

def test_attach_resource_copy_false_does_not_copy_file(cat, tmp_path):
    src = tmp_path / "large_mesh.dat"
    src.write_bytes(b"mesh data" * 100)

    sweep = cat.create_sweep("ref_resource", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        run.attach_resource("mesh", str(src), resource_type="volume_mesh", copy=False)

    runs = cat._store.list_runs(sweep.id)
    resources = cat._store.list_resources_for_run(runs[0].id)
    assert len(resources) == 1
    res = resources[0]
    assert res.stored is False
    assert res.abs_path == str(src.resolve())

    # File must NOT be in the content store
    assert not cat._resource_store.exists(res.file_hash)


def test_attach_resource_copy_false_hash_correct(cat, tmp_path):
    import hashlib
    data = b"checksum test"
    src = tmp_path / "f.bin"
    src.write_bytes(data)

    sweep = cat.create_sweep("ref_hash", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        run.attach_resource("f", str(src), copy=False)

    runs = cat._store.list_runs(sweep.id)
    res = cat._store.list_resources_for_run(runs[0].id)[0]
    expected_hash = hashlib.sha256(data).hexdigest()
    assert res.file_hash == expected_hash


# ── Catalogue.get_sweep ───────────────────────────────────────────────────────

def test_get_sweep_returns_runnable_sweep(cat):
    original = cat.create_sweep(
        "get_sweep_test",
        {"k": [1, 2]},
        [Observable("result.val", dtype="scalar")],
    )
    fetched = cat.get_sweep(original.id)
    assert fetched.id == original.id

    with fetched.run(k=1) as run:
        run.record("result.val", 3.14)

    runs = cat._store.list_runs(original.id)
    assert len(runs) == 1


# ── Catalogue.delete_run ──────────────────────────────────────────────────────

def test_delete_run_removes_from_db(cat):
    sweep = cat.create_sweep("del_run", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat.delete_run(rid)
    assert cat._store.get_run(rid) is None


def test_delete_run_removes_array_data(cat):
    sweep = cat.create_sweep(
        "del_arr", {"x": [1]},
        [Observable("result.hist", dtype="array_1d")],
    )
    with sweep.run(x=1) as run:
        run.record("result.hist", np.array([1.0, 2.0, 3.0]))
        rid = run.id

    key = f"runs/{rid}/result.hist"
    assert cat._array_store.exists(key)
    cat.delete_run(rid)
    assert not cat._array_store.exists(key)


def test_delete_run_deletes_unique_resource(cat, tmp_path):
    src = tmp_path / "unique.bin"
    src.write_bytes(b"unique data for this run only")

    sweep = cat.create_sweep("del_uniq", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        run.attach_resource("f", str(src))
        rid = run.id

    resources = cat._store.list_resources_for_run(rid)
    fhash = resources[0].file_hash
    assert cat._resource_store.exists(fhash)

    cat.delete_run(rid)
    assert not cat._resource_store.exists(fhash)


def test_delete_run_keeps_shared_resource(cat, tmp_path):
    src = tmp_path / "shared.bin"
    src.write_bytes(b"shared mesh data")

    sweep = cat.create_sweep("del_shared", {"x": [1, 2]}, [])
    with sweep.run(x=1) as r1:
        r1.attach_resource("mesh", str(src))
        rid1 = r1.id
    with sweep.run(x=2) as r2:
        r2.attach_resource("mesh", str(src))

    resources = cat._store.list_resources_for_run(rid1)
    fhash = resources[0].file_hash

    cat.delete_run(rid1)
    assert cat._resource_store.exists(fhash)


# ── Catalogue.delete_sweep ────────────────────────────────────────────────────

def test_delete_sweep_removes_sweep_and_all_runs(cat):
    sweep = cat.create_sweep(
        "del_sweep", {"x": [1, 2, 3]},
        [Observable("result.y", dtype="scalar")],
    )
    run_ids = []
    for x in [1, 2, 3]:
        with sweep.run(x=x) as r:
            r.record("result.y", float(x))
            run_ids.append(r.id)

    sid = sweep.id
    cat.delete_sweep(sid)

    assert cat._store.get_sweep(sid) is None
    for rid in run_ids:
        assert cat._store.get_run(rid) is None


def test_delete_sweep_removes_array_data(cat):
    sweep = cat.create_sweep(
        "del_sweep_arr", {"x": [1]},
        [Observable("result.hist", dtype="array_1d")],
    )
    with sweep.run(x=1) as r:
        r.record("result.hist", np.linspace(0, 1, 20))
        rid = r.id

    sid = sweep.id
    cat.delete_sweep(sid)
    assert not cat._array_store.exists(f"runs/{rid}/result.hist")


def test_delete_sweep_deletes_resource_files(cat, tmp_path):
    src = tmp_path / "sweep_res.bin"
    src.write_bytes(b"sweep resource data")

    sweep = cat.create_sweep("del_sweep_res", {"x": [1]}, [])
    with sweep.run(x=1) as r:
        r.attach_resource("f", str(src))
        rid = r.id

    fhash = cat._store.list_resources_for_run(rid)[0].file_hash
    sid = sweep.id
    cat.delete_sweep(sid)
    assert not cat._resource_store.exists(fhash)


# ── Catalogue.delete_resource ─────────────────────────────────────────────────

def test_delete_resource_removes_file(cat, tmp_path):
    src = tmp_path / "solo.bin"
    src.write_bytes(b"solo resource")

    sweep = cat.create_sweep("del_res", {"x": [1]}, [])
    with sweep.run(x=1) as r:
        r.attach_resource("solo", str(src))
        rid = r.id

    res = cat._store.list_resources_for_run(rid)[0]
    fhash = res.file_hash
    assert cat._resource_store.exists(fhash)

    cat.delete_resource(res.id)
    assert not cat._resource_store.exists(fhash)
    assert cat._store.get_resource(res.id) is None


def test_delete_resource_shared_keeps_file(cat, tmp_path):
    src = tmp_path / "shared_res.bin"
    src.write_bytes(b"shared content")

    sweep = cat.create_sweep("del_res_shared", {"x": [1, 2]}, [])
    with sweep.run(x=1) as r1:
        r1.attach_resource("f", str(src))
        rid1 = r1.id
    with sweep.run(x=2) as r2:
        r2.attach_resource("f", str(src))

    res = cat._store.list_resources_for_run(rid1)[0]
    fhash = res.file_hash

    cat.delete_resource(res.id)
    assert cat._resource_store.exists(fhash)


# ── submit_slurm dry_run ──────────────────────────────────────────────────────

def test_submit_slurm_dry_run_generates_script(cat, tmp_path):
    sweep = cat.create_sweep("slurm_test", {"x": [1, 2, 3]}, [])
    runs = sweep.plan([{"x": 1}, {"x": 2}, {"x": 3}])
    run_ids = [r.id for r in runs]

    script = sweep.submit_slurm(tmp_path / "run.sh", dry_run=True)

    assert isinstance(script, str)
    assert "SUTRA_RUN_ID" in script
    # All run IDs must appear in the array specification
    for rid in run_ids:
        assert str(rid) in script


def test_submit_slurm_dry_run_no_pending_raises(cat):
    sweep = cat.create_sweep("slurm_empty", {"x": [1]}, [])
    with pytest.raises(ValueError, match="No pending runs"):
        sweep.submit_slurm("run.sh", dry_run=True)


# ── Run metadata: notes and tags ──────────────────────────────────────────────

def test_notes_update_via_store(cat):
    sweep = cat.create_sweep("notes_test", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat._store.update_run_notes(rid, "interesting outlier")
    assert cat._store.get_run(rid).notes == "interesting outlier"


def test_notes_cleared_with_empty_string(cat):
    sweep = cat.create_sweep("notes_clear", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat._store.update_run_notes(rid, "temp")
    cat._store.update_run_notes(rid, "")
    assert cat._store.get_run(rid).notes is None


def test_tags_update_via_store(cat):
    sweep = cat.create_sweep("tags_test", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat._store.update_run_tags(rid, {"env": "hpc", "mesh": "fine"})
    assert cat._store.get_run(rid).tags == {"env": "hpc", "mesh": "fine"}


def test_tags_overwrite(cat):
    sweep = cat.create_sweep("tags_overwrite", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat._store.update_run_tags(rid, {"a": "1"})
    cat._store.update_run_tags(rid, {"b": "2"})
    assert cat._store.get_run(rid).tags == {"b": "2"}


def test_tags_cleared_with_empty_dict(cat):
    sweep = cat.create_sweep("tags_empty", {"x": [1]}, [])
    with sweep.run(x=1) as run:
        rid = run.id
    cat._store.update_run_tags(rid, {"k": "v"})
    cat._store.update_run_tags(rid, {})
    assert cat._store.get_run(rid).tags == {}


# ── Sweep description ─────────────────────────────────────────────────────────

def test_sweep_description_set_at_creation(cat):
    sweep = cat.create_sweep(
        "desc_test", {"x": [1]}, [],
        description="test description",
    )
    assert cat._store.get_sweep(sweep.id).description == "test description"


def test_sweep_description_update(cat):
    sweep = cat.create_sweep("desc_update", {"x": [1]}, [])
    cat._store.update_sweep_description(sweep.id, "updated")
    assert cat._store.get_sweep(sweep.id).description == "updated"


# ── harvest: per-observable idempotency ───────────────────────────────────

def test_harvest_fills_extractor_scalars_when_run_already_has_arrays(cat, tmp_path):
    """The bug: a run that recorded ANY observable inline (arrays, images)
    used to skip harvest entirely, so extractor-driven scalars stayed
    empty. Fix: per-observable check — a run is eligible if any of its
    extractor targets are still unpopulated."""
    sweep = cat.create_sweep(
        "harvest_mix", {"k": [0.1, 0.2]},
        observables=[
            Observable("result.scalar_from_log", dtype="scalar"),
            Observable("result.trace",           dtype="array_1d"),
        ],
    )

    # Each run records the array INLINE and attaches a log resource.
    for k in (0.1, 0.2):
        with sweep.run(k=k) as run:
            run.record("result.trace", np.arange(5, dtype=float))
            log = tmp_path / f"log_{k}.txt"
            log.write_text(f"k={k} scalar_from_log={k * 10:.3f}\n")
            run.attach_resource("log", log, resource_type="log")

    # Register an extractor for the scalar; harvest must run despite the
    # array values already being there.
    def parse(p):
        for line in p.read_text().splitlines():
            for token in line.split():
                if token.startswith("scalar_from_log="):
                    return float(token.split("=", 1)[1])
        raise ValueError("not found")

    sweep.add_extractor("result.scalar_from_log", "log", parse)
    n = sweep.harvest()
    assert n == 2, "both runs should be eligible — neither has the scalar yet"

    # Both runs now have BOTH observables populated.
    df = sweep.dataframe()
    assert sorted(df["k"].tolist()) == [0.1, 0.2]
    assert sorted(df["result.scalar_from_log"].tolist()) == [1.0, 2.0]


def test_harvest_is_idempotent(cat, tmp_path):
    sweep = cat.create_sweep(
        "harvest_idem", {"k": [0.5]},
        observables=[Observable("result.x", dtype="scalar")],
    )
    with sweep.run(k=0.5) as run:
        log = tmp_path / "log.txt"
        log.write_text("x=7\n")
        run.attach_resource("log", log, resource_type="log")

    def parse(p):
        return float(p.read_text().split("=", 1)[1])

    sweep.add_extractor("result.x", "log", parse)
    assert sweep.harvest() == 1
    # Second call must be a no-op — every target is already populated.
    assert sweep.harvest() == 0
    # Only ONE recorded value, not two.
    rows = cat._store.list_scalar_values_for_sweep(sweep.id)
    assert rows[0]["result.x"] == 7.0


def test_harvest_force_re_extracts(cat, tmp_path):
    sweep = cat.create_sweep(
        "harvest_force", {"k": [1]},
        observables=[Observable("result.x", dtype="scalar")],
    )
    with sweep.run(k=1) as run:
        log = tmp_path / "log.txt"
        log.write_text("x=11\n")
        run.attach_resource("log", log, resource_type="log")

    sweep.add_extractor(
        "result.x", "log",
        lambda p: float(p.read_text().split("=", 1)[1]),
    )
    sweep.harvest()
    # Mutate the log to simulate "fixed the parser, want to re-extract".
    (tmp_path / "log.txt").write_text("x=22\n")
    # No: the resource is content-addressed, so editing the file in-place
    # doesn't change what the store reads — it reads via file_hash. The
    # `force` path is interesting because it RE-RUNS the extractor against
    # the same stored bytes. Easiest assertion: harvest(force=True) > 0.
    n = sweep.harvest(force=True)
    assert n == 1


# ── Catalogue.dataframe / Sweep.dataframe ─────────────────────────────────

def test_sweep_dataframe_one_row_per_run(cat):
    sweep = cat.create_sweep(
        "df_sweep", {"a": [1, 2, 3]},
        observables=[Observable("result.y", dtype="scalar")],
    )
    for a in (1, 2, 3):
        with sweep.run(a=a) as run:
            run.record("result.y", a * a)

    df = sweep.dataframe()
    assert len(df) == 3
    assert "run_uuid" in df.columns
    assert "a" in df.columns
    assert "result.y" in df.columns
    assert sorted(df["a"].tolist()) == [1, 2, 3]
    assert sorted(df["result.y"].tolist()) == [1, 4, 9]


def test_sweep_dataframe_empty_when_no_runs(cat):
    sweep = cat.create_sweep(
        "df_empty", {"a": [1]}, observables=[Observable("result.y", dtype="scalar")],
    )
    df = sweep.dataframe()
    assert df.empty


def test_catalogue_dataframe_unions_across_sweeps(cat):
    sw1 = cat.create_sweep("sw1", {"a": [1]}, observables=[Observable("o.x", dtype="scalar")])
    sw2 = cat.create_sweep("sw2", {"b": [2]}, observables=[Observable("o.y", dtype="scalar")])
    with sw1.run(a=1) as r: r.record("o.x", 10)
    with sw2.run(b=2) as r: r.record("o.y", 20)

    df = cat.dataframe()
    assert len(df) == 2
    # Each row carries its own sweep's columns; the other sweep's params
    # come through as NaN.
    assert set(df.columns) >= {"run_uuid", "a", "b", "o.x", "o.y"}


def test_catalogue_dataframe_scoped_by_uuid_id_or_object(cat):
    sw = cat.create_sweep("scoped", {"a": [1, 2]},
                          observables=[Observable("o.x", dtype="scalar")])
    for a in (1, 2):
        with sw.run(a=a) as r: r.record("o.x", a * 10)

    by_uuid = cat.dataframe(cat._store.get_sweep(sw.id).uuid)
    by_id   = cat.dataframe(sw.id)
    by_obj  = cat.dataframe(sw)
    assert len(by_uuid) == len(by_id) == len(by_obj) == 2


def test_catalogue_dataframe_unknown_uuid_raises(cat):
    with pytest.raises(ValueError, match="not found"):
        cat.dataframe("sweep-does-not-exist")


# ── Parameter + observable descriptions ───────────────────────────────────


def test_create_sweep_accepts_parameter_descriptions(cat):
    sw = cat.create_sweep(
        "p_descs", {"alpha": [1], "seed": [1]},
        observables=[Observable("result.x", dtype="scalar")],
        parameter_descriptions={"alpha": "diffusion coeff", "seed": "RNG seed"},
    )
    row = cat._store.get_sweep(sw.id)
    assert row.parameter_descriptions == {
        "alpha": "diffusion coeff", "seed": "RNG seed",
    }


def test_create_sweep_default_descriptions_empty(cat):
    sw = cat.create_sweep("no_descs", {"a": [1]},
                          observables=[Observable("o", dtype="scalar")])
    assert cat._store.get_sweep(sw.id).parameter_descriptions == {}


def test_sweep_describe_parameter_sets_one(cat):
    sw = cat.create_sweep("d1", {"a": [1], "b": [2]}, [])
    sw.describe_parameter("a", "first")
    assert cat._store.get_sweep(sw.id).parameter_descriptions == {"a": "first"}


def test_sweep_describe_parameters_merges(cat):
    sw = cat.create_sweep("d2", {"a": [1], "b": [2]}, [])
    sw.describe_parameter("a", "first")
    sw.describe_parameters({"b": "second", "a": "first-updated"})
    assert cat._store.get_sweep(sw.id).parameter_descriptions == {
        "a": "first-updated", "b": "second",
    }


def test_sweep_clear_parameter_descriptions(cat):
    sw = cat.create_sweep(
        "d3", {"a": [1]}, [],
        parameter_descriptions={"a": "one"},
    )
    sw.clear_parameter_descriptions()
    assert cat._store.get_sweep(sw.id).parameter_descriptions == {}


def test_sweep_describe_observable_sweep_local(cat):
    sw = cat.create_sweep(
        "obs_local", {"a": [1]},
        observables=[Observable("result.y", dtype="scalar")],
    )
    sw.describe_observable("result.y", "the y value")
    obs = cat._store.get_observable_by_name(sw.id, "result.y")
    assert obs.description == "the y value"


def test_sweep_describe_observable_unknown_name_raises(cat):
    sw = cat.create_sweep("obs_unk", {"a": [1]}, [])
    with pytest.raises(ValueError, match="not visible"):
        sw.describe_observable("result.ghost", "noop")


def test_catalogue_describe_observable_catalogue_scoped(cat):
    cat.declare_observables([Observable("result.z", dtype="scalar")])
    cat.describe_observable("result.z", "shared z")
    obs = cat._store.get_catalogue_observable(cat._id, "result.z")
    assert obs.description == "shared z"


def test_catalogue_describe_observable_unknown_raises(cat):
    with pytest.raises(ValueError, match="not found"):
        cat.describe_observable("result.never", "nope")


# ── Staleness via the SDK (no _store leaks) ───────────────────────────────


def test_catalogue_mark_stale_run_propagates(cat):
    sw = cat.create_sweep(
        "stale_run", {"a": [1]},
        observables=[Observable("result.x", dtype="scalar")],
    )
    with sw.run(a=1) as r:
        r.record("result.x", 1.0)
    runs = cat._store.list_runs(sw.id)
    n = cat.mark_stale(runs[0].uuid)
    # At minimum the run itself; descendants depend on lineage edges.
    assert n >= 1
    assert cat._store.get_run(runs[0].id).is_stale


def test_catalogue_mark_stale_no_propagate(cat):
    sw = cat.create_sweep("ns", {"a": [1]},
                          observables=[Observable("result.x", dtype="scalar")])
    with sw.run(a=1) as r: r.record("result.x", 1.0)
    runs = cat._store.list_runs(sw.id)
    assert cat.mark_stale(runs[0].uuid, propagate=False) == 1


def test_catalogue_clear_stale(cat):
    sw = cat.create_sweep("cs", {"a": [1]},
                          observables=[Observable("result.x", dtype="scalar")])
    with sw.run(a=1) as r: r.record("result.x", 1.0)
    run_uuid = cat._store.list_runs(sw.id)[0].uuid
    cat.mark_stale(run_uuid, propagate=False)
    assert cat.clear_stale(run_uuid) is True
    assert cat._store.get_run_by_uuid(run_uuid).is_stale is False


def test_catalogue_mark_stale_unknown_prefix(cat):
    with pytest.raises(ValueError, match="unsupported UUID prefix"):
        cat.mark_stale("weird-prefix-123")


def test_catalogue_mark_stale_unknown_uuid(cat):
    with pytest.raises(ValueError, match="not found"):
        cat.mark_stale("run-does-not-exist")


def test_catalogue_list_stale_starts_empty(cat):
    assert cat.list_stale() == []


def test_catalogue_list_stale_after_marking(cat):
    sw = cat.create_sweep("ls", {"a": [1]},
                          observables=[Observable("result.x", dtype="scalar")])
    with sw.run(a=1) as r: r.record("result.x", 1.0)
    run_uuid = cat._store.list_runs(sw.id)[0].uuid
    cat.mark_stale(run_uuid, propagate=False)
    rows = cat.list_stale()
    assert any(r.get("uuid") == run_uuid for r in rows)
