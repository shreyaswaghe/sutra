# Sutra web

React + TypeScript frontend. Built bundle ends up in `sutra/web/dist/`
and is served at `/` by `sutra serve` via FastAPI's static mount.

## Dev

```bash
# Backend (in repo root)
uv run sutra serve <catalogue-path>      # 127.0.0.1:8000

# Frontend (this directory) — separate terminal
cd sutra/web && npm install && npm run dev    # 127.0.0.1:5173
```

Vite proxies `/api/*` to the FastAPI backend, so HMR Just Works against
a running Sutra server.

## Production build

```bash
npm run build      # → sutra/web/dist/
```

The built artifact is what ships in the wheel via the hatchling
`artifacts` entry in `pyproject.toml`.

## Stack

Vite + React 19, TanStack Router + Query + Virtual, Tailwind, Plotly
(legacy plot types only — `code_plot` renders server-side as PNG).
CodeMirror 6 with jedi-backed autocomplete for the code-plot editor.
