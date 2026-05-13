from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np


class ArrayStore:
    def __init__(self, h5_path: Path) -> None:
        self.h5_path = h5_path

    def write(self, run_id: int, observable_name: str, array: np.ndarray) -> str:
        safe_name = observable_name.replace("/", "_")
        key = f"runs/{run_id}/{safe_name}"
        with h5py.File(self.h5_path, "a") as f:
            if key in f:
                del f[key]
            f.create_dataset(key, data=array, compression="gzip", compression_opts=4)
        return key

    def read(self, array_key: str) -> np.ndarray:
        with h5py.File(self.h5_path, "r") as f:
            return f[array_key][()]

    def delete_run(self, run_id: int) -> None:
        """Delete all datasets for a run from the HDF5 file."""
        if not self.h5_path.exists():
            return
        key = f"runs/{run_id}"
        with h5py.File(self.h5_path, "a") as f:
            if key in f:
                del f[key]

    def read_batch(self, keys: list[str]) -> dict[str, np.ndarray]:
        """Read multiple arrays in a single file open."""
        if not self.h5_path.exists():
            return {}
        result = {}
        with h5py.File(self.h5_path, "r") as f:
            for key in keys:
                if key in f:
                    result[key] = f[key][()]
        return result

    def exists(self, array_key: str) -> bool:
        try:
            with h5py.File(self.h5_path, "r") as f:
                return array_key in f
        except OSError:
            return False
