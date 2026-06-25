"""Session-wide pytest config.

Sutra refuses to record runs on a dirty git tree by default (the working
tree's git SHA goes into provenance). For the test suite this guard is
unhelpful: tests will always run with uncommitted edits — to the tests
themselves or to the code under test — and we don't want every single
sweep.run() in a test to need its own ``allow_dirty=True`` opt-in.

Setting SUTRA_ALLOW_DIRTY=1 once at session start propagates to every
child worker / fork the tests spawn (matplotlib render pool, slurm
adapter, etc.) and matches what test_api.py was doing per-test.
"""
from __future__ import annotations

import os


def pytest_configure(config):
    os.environ.setdefault("SUTRA_ALLOW_DIRTY", "1")
