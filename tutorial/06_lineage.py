"""Tutorial 06 — lineage (the artifact graph).

Sutra records a directed graph of how artifacts relate. Two edges shown here:
  - 'produced'      : run → resource. Automatic when you attach a resource.
  - 'consumed'      : resource → run. Recorded by `run.use_resource(...)`.
  - 'continued_from': run → run. Recorded by `run.continue_from(...)`.

In this script:
  Run A   produces  →  mesh.txt
  Run B   consumes  ←  mesh.txt   (so B depends on A's output)
  Run C   continued_from  Run B   (restart of B)

Then we walk the graph from C upwards and print the chain.

Run:  python tutorial/06_lineage.py
"""
from pathlib import Path
import shutil
import tempfile

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/06_lineage")


def main() -> None:
    cat = Catalogue.open(CAT_PATH, name="Tutorial 06", reset=True)
    cat.declare_observables([Observable("result.n_elements", dtype="scalar")])

    sw = cat.create_sweep(
        name="meshing_pipeline",
        parameters={"stage": ["A", "B", "C"]},
        observables=["result.n_elements"],
    )

    tmp = Path(tempfile.mkdtemp())

    # ── Run A: produce a mesh ─────────────────────────────────────────────
    mesh_file = tmp / "mesh.txt"
    mesh_file.write_text("# 1000 tetrahedra\n")
    with sw.run(allow_dirty=True, stage="A") as run_a:
        # attach_resource returns the Resource row directly — pass it to
        # downstream runs without an explicit lookup.
        mesh_resource = run_a.attach_resource("mesh", mesh_file, resource_type="mesh")
        run_a.record("result.n_elements", 1000)
    print(f"Run A produced resource id={mesh_resource.id} ({mesh_resource.name})")

    # ── Run B: consume A's mesh ──────────────────────────────────────────
    with sw.run(allow_dirty=True, stage="B") as run_b:
        run_b.use_resource(mesh_resource, name="input_mesh", role="input")
        run_b.record("result.n_elements", 1000)

    # ── Run C: restart of B ───────────────────────────────────────────────
    with sw.run(allow_dirty=True, stage="C") as run_c:
        run_c.continue_from(run_b.id)
        run_c.use_resource(mesh_resource, name="input_mesh", role="input")
        run_c.record("result.n_elements", 1000)

    # ── Walk the graph upwards from C ─────────────────────────────────────
    print("\nUpstream lineage of Run C:")
    upstream = cat.lineage("run", run_c.id, direction="up", max_depth=10)
    for node in upstream:
        kind = node.get("kind")
        nid  = node.get("id")
        rel  = node.get("relation")
        print(f"  depth {node.get('depth')}: {kind}#{nid}  via {rel!r}")

    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
