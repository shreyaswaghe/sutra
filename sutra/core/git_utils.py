from __future__ import annotations

import subprocess
from pathlib import Path


class DirtyRepositoryError(RuntimeError):
    pass


def get_git_info(cwd: Path | None = None) -> dict:
    """Return git provenance dict for the repo containing `cwd`.

    Returns {} if git is unavailable or `cwd` is not inside a repository.
    """
    cwd = (cwd or Path.cwd()).resolve()
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd, stderr=subprocess.DEVNULL,
        ).decode().strip()

        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd, stderr=subprocess.DEVNULL,
        ).decode().strip()

        # Any output from --porcelain means the tree is dirty
        status_out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=cwd, stderr=subprocess.DEVNULL,
        ).decode().strip()
        dirty = bool(status_out)
        dirty_files = status_out.splitlines() if dirty else []

        try:
            remote = subprocess.check_output(
                ["git", "remote", "get-url", "origin"],
                cwd=cwd, stderr=subprocess.DEVNULL,
            ).decode().strip()
        except subprocess.CalledProcessError:
            remote = None

        return {
            "commit": commit,
            "branch": branch,
            "dirty": dirty,
            "dirty_files": dirty_files,
            "remote": remote,
        }
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {}


def check_clean(cwd: Path | None = None, allow_dirty: bool = False) -> dict:
    """Get git info and raise DirtyRepositoryError if the working tree is dirty.

    Returns the git info dict (empty if not in a git repo).
    Skips the check entirely when not in a git repo.

    Set the environment variable SUTRA_ALLOW_DIRTY=1 to globally bypass the
    check — useful for tutorials, tests, and CI.
    """
    import os
    if os.environ.get("SUTRA_ALLOW_DIRTY") in ("1", "true", "yes"):
        allow_dirty = True
    info = get_git_info(cwd)
    if info and not allow_dirty and info.get("dirty"):
        files = "\n  ".join(info.get("dirty_files", [])[:10])
        raise DirtyRepositoryError(
            "Working tree has uncommitted changes — commit or stash before running.\n"
            f"  {files}\n"
            "Pass allow_dirty=True to record the run anyway."
        )
    return info
