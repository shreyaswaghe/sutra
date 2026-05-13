# Sutra Web

React + TypeScript frontend for Sutra. Replacement for the Dash UI in `sutra/ui/`
(kept at `/legacy/` during the Phase 3 port — see `plans/master_roadmap.md`).

## Stack

- Vite + React 18 + TypeScript (SWC compiler)
- TanStack Router (type-safe code-based routing)
- TanStack Query (server state + caching)
- TanStack Table (will be wired into the runs grid in Phase 3)
- Tailwind CSS + shadcn/ui primitives
- Plotly.js (via `react-plotly.js`) — consumes the same figure JSON the Python code already produces

## Dev

```bash
# 1. Start the FastAPI backend (serves /api and /legacy/ Dash)
uv run sutra serve <catalogue-path>           # binds 127.0.0.1:8000

# 2. In a separate terminal, start the Vite dev server with HMR
cd sutra/web && bun dev                       # binds 127.0.0.1:5173
# Vite proxies /api/* and /openapi.json to FastAPI automatically.
```

Open `http://127.0.0.1:5173` for the live React app.
Open `http://127.0.0.1:8000/legacy/` for the legacy Dash UI.

## Production build

```bash
cd sutra/web && bun install && bun run build
# Output: sutra/web/dist/
```

FastAPI mounts `sutra/web/dist/` at `/` with SPA-fallback routing. After building,
`uv run sutra serve <catalogue>` serves the React app at `http://127.0.0.1:8000/`.

## Regenerating API types

The TypeScript types in `src/lib/api-types.ts` are generated from FastAPI's
OpenAPI schema. Regenerate whenever backend routes change:

```bash
cd sutra/web && bun run gen:api-types
```

This dumps the schema via a Python helper (`scripts/dump-openapi.py`) — no
running server required. The intermediate `openapi.json` is gitignored;
`api-types.ts` is committed.
