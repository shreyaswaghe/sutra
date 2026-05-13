from __future__ import annotations

import hashlib
import shutil
from pathlib import Path


class ResourceStore:
    def __init__(self, resources_dir: Path) -> None:
        self.resources_dir = resources_dir
        resources_dir.mkdir(parents=True, exist_ok=True)

    def store(self, source_path: Path) -> tuple[str, str, int]:
        """Copy a file into the store. Returns (sha256, rel_path, size)."""
        sha256 = hashlib.sha256()
        size = 0
        with open(source_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha256.update(chunk)
                size += len(chunk)
        file_hash = sha256.hexdigest()
        dest = self._dest(file_hash)
        if not dest.exists():
            dest.parent.mkdir(exist_ok=True)
            shutil.copy2(source_path, dest)
        return file_hash, self._rel(file_hash), size

    def store_bytes(self, data: bytes) -> tuple[str, str, int]:
        """Store raw bytes. Returns (sha256, rel_path, size)."""
        file_hash = hashlib.sha256(data).hexdigest()
        dest = self._dest(file_hash)
        if not dest.exists():
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        return file_hash, self._rel(file_hash), len(data)

    def register(self, source_path: Path) -> tuple[str, str, int]:
        """Record a file by reference without copying it.
        Returns (sha256, abs_path_str, size). The file stays at its original location."""
        sha256 = hashlib.sha256()
        size = 0
        with open(source_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha256.update(chunk)
                size += len(chunk)
        return sha256.hexdigest(), str(source_path.resolve()), size

    def delete_file(self, file_hash: str) -> None:
        """Delete a stored file. No-op if already absent."""
        dest = self._dest(file_hash)
        dest.unlink(missing_ok=True)
        try:
            dest.parent.rmdir()  # remove the 2-char subdir if now empty
        except OSError:
            pass

    def get_path(self, file_hash: str) -> Path:
        return self._dest(file_hash)

    def exists(self, file_hash: str) -> bool:
        return self._dest(file_hash).exists()

    def _dest(self, file_hash: str) -> Path:
        return self.resources_dir / file_hash[:2] / file_hash

    def _rel(self, file_hash: str) -> str:
        return f"resources/{file_hash[:2]}/{file_hash}"
