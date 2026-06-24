"""Tutorial 03 — resources and stdout capture.

Sutra has a content-addressed resource store for arbitrary files attached
to runs (meshes, configs, raw outputs). Two things this script shows:

  1. `run.attach_resource(name, path, ...)` copies a file in once. Attach the
     same bytes from a second run — the store doesn't make a second copy
     (deduplication via SHA-256 file hash).
  2. `with sweep.run(capture_output=True, ...)` redirects stdout and stderr
     into the run; both end up as 'stdout' / 'stderr' resources you can
     read from the run detail page.

Run:  python tutorial/03_resources_and_capture.py
"""
from pathlib import Path
import shutil
import tempfile

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/03_resources_and_capture")


def main() -> None:
    if CAT_PATH.exists():
        shutil.rmtree(CAT_PATH)

    cat = Catalogue.open(CAT_PATH, name="Tutorial 03")
    cat.declare_observables([Observable("result.size", dtype="scalar", unit="bytes")])

    sw = cat.create_sweep(
        name="attach_demo",
        parameters={"replica": [1, 2, 3]},
        observables=["result.size"],
    )

    # Write one file to disk that all three runs will attach.
    tmp = Path(tempfile.mkdtemp())
    shared_file = tmp / "config.yaml"
    shared_file.write_text("solver: euler\nstep: 0.01\nseed: 42\n")

    for replica in [1, 2, 3]:
        with sw.run(allow_dirty=True, capture_output=True, replica=replica) as run:
            print(f"replica {replica}: attaching {shared_file.name}")
            run.attach_resource("config", shared_file,
                                resource_type="config",
                                mime_type="text/yaml")
            run.record("result.size", float(shared_file.stat().st_size))

    # Look at the resource store on disk: only ONE blob exists for the
    # shared file even though three runs each "have" it.
    store_dir = CAT_PATH / ".sutra" / "resources"
    n_blobs = sum(1 for _ in store_dir.rglob("*") if _.is_file())
    print(f"\nOn disk: {n_blobs} unique file blob(s) for 3 runs × 1 attachment each.")
    print(f"Stdout captured automatically (capture_output=True). Open any run to read it.")

    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
