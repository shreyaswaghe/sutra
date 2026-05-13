"""Dump the FastAPI OpenAPI schema to JSON without starting a server.

Run from the repo root:
    uv run python sutra/web/scripts/dump-openapi.py > sutra/web/openapi.json
"""
from __future__ import annotations

import json
import sys
import tempfile

from sutra.api.app import create_app


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        app = create_app(d)
        schema = app.openapi()
    json.dump(schema, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
