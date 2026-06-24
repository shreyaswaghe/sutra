"""Tutorial 02 — non-scalar observable dtypes.

Sutra observables aren't just scalars. This script records, in a single run:
  - array_1d:  a 1-D float vector  (e.g. a time-series)
  - array_2d:  a 2-D float matrix  (e.g. a spatial field)
  - image:     a single PNG        (rendered with matplotlib)
  - image_set: multiple labelled PNGs (a filmstrip — appears as a scrubber in the UI)

Open the run detail page after running and you'll see them inline.

Run:  python tutorial/02_rich_observables.py
"""
from pathlib import Path
import io
import shutil

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from sutra import Catalogue, Observable


CAT_PATH = Path("./tutorial_catalogues/02_rich_observables")


def render_png(arr: np.ndarray, title: str) -> bytes:
    fig, ax = plt.subplots(figsize=(2.4, 2.4), dpi=110)
    ax.imshow(arr, cmap="viridis"); ax.set_title(title, fontsize=8)
    ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    buf = io.BytesIO(); fig.savefig(buf, format="png"); plt.close(fig)
    return buf.getvalue()


def main() -> None:
    if CAT_PATH.exists():
        shutil.rmtree(CAT_PATH)

    cat = Catalogue.open(CAT_PATH, name="Tutorial 02")
    cat.declare_observables([
        Observable("series",    dtype="array_1d"),
        Observable("field",     dtype="array_2d"),
        Observable("snapshot",  dtype="image"),
        Observable("filmstrip", dtype="image_set"),
    ])

    sw = cat.create_sweep(
        name="rich_dtypes",
        parameters={"phase": [0.0, 0.5, 1.0]},
        observables=["series", "field", "snapshot", "filmstrip"],
    )

    x = np.linspace(0, 2 * np.pi, 200)
    for phase in [0.0, 0.5, 1.0]:
        with sw.run(allow_dirty=True, phase=phase) as run:
            series = np.sin(x + phase)
            field  = np.outer(np.cos(x), np.sin(x + phase))

            run.record("series",   series)
            run.record("field",    field)
            run.record("snapshot", render_png(field, f"phase={phase}"))

            # image_set: a list of (png_bytes, label) tuples — each becomes a
            # labelled frame in the filmstrip scrubber.
            frames = [
                (render_png(np.outer(np.cos(x), np.sin(x + phase + t * 0.3)),
                            f"t={t:.1f}"),
                 f"t={t:.1f}")
                for t in [0.0, 0.5, 1.0, 1.5]
            ]
            run.record("filmstrip", frames)

    print(f"Created {CAT_PATH}. Open a run to see array/image/image_set rendering.")


if __name__ == "__main__":
    main()
