// Typed API client wrapping the FastAPI backend.
// The schema-derived types in api-types.ts are kept for request bodies; the
// row types below are hand-mirrored because FastAPI returns SQLModel rows as
// raw dicts without explicit response_model annotations.

export type RunStatus =
  | "pending"
  | "submitted"
  | "running"
  | "completed"
  | "harvested"
  | "failed";

export interface Catalogue {
  id: number;
  uuid: string;
  name: string;
  description: string | null;
  root_path: string;
  created_at: string;
}

export interface Sweep {
  id: number;
  uuid: string;
  catalogue_id: number;
  name: string;
  description: string | null;
  parameter_schema: Record<string, unknown[]>;
  tags: Record<string, unknown>;
  user_vars: Array<{ name: string; expr: string }>;
  created_at: string;
}

export interface Run {
  id: number;
  uuid: string;
  sweep_id: number;
  parameters: Record<string, unknown>;
  status: RunStatus;
  started_at: string | null;
  completed_at: string | null;
  tags: Record<string, unknown>;
  notes: string | null;
  bookmarked: boolean;
  provenance: Record<string, unknown> | null;
  is_stale: boolean;
}

export interface Observable {
  id: number;
  uuid: string;
  catalogue_id: number;
  sweep_id: number | null;
  name: string;
  stage: string;
  dtype:
    | "scalar"
    | "array_1d"
    | "array_2d"
    | "array_3d"
    | "image"
    | "image_set"
    | "video";
  unit: string | null;
  description: string | null;
  version: number;
}

export interface Study {
  id: number;
  uuid: string;
  catalogue_id: number;
  name: string;
  description: string | null;
  tags: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

// Hand-typed: the corresponding FastAPI routes return plain dicts so OpenAPI
// can't infer the shape. Mirror them here.

export interface SweepInfo {
  id: number;
  uuid: string;
  name: string;
  description: string | null;
  tags: Record<string, unknown>;
  parameter_keys: string[];
  created_at: string;
  n_runs: number;
  status_counts: Record<string, number>;
  /** ISO timestamps of each run's started_at (or completed_at fallback). */
  run_timestamps: (string | null)[];
}

export interface StudyInfo {
  id: number;
  uuid: string;
  name: string;
  description: string | null;
  tags: Record<string, unknown>;
  created_at: string;
  n_sweeps: number;
  n_runs: number;
  sweep_uuids: string[];
}

export interface CatalogueSummary {
  catalogue: Catalogue;
  sweeps: SweepInfo[];
  studies: StudyInfo[];
  sweep_studies: Record<number, string[]>;
  stale: { total: number; by_kind: Record<string, number> };
}

export interface LineageEdge {
  kind: "run" | "resource" | "observable_value" | "named_plot";
  id: number;
  relation: string;
  depth: number;
  edge_id: number;
  name: string | null;
  role: string | null;
}

export interface LineageWalk {
  kind: string;
  id: number;
  uuid: string;
  direction: "up" | "down";
  edges: LineageEdge[];
}

export interface StaleArtifact {
  kind: "run" | "observable_value" | "named_plot";
  id: number;
  uuid: string;
}

export interface StudyDetail {
  study: Study;
  sweeps: Sweep[];
  aggregate_stats: Record<string, { n: number; min: number; max: number; mean: number }>;
}

export interface RunRow {
  id: number;
  uuid: string;
  status: RunStatus;
  parameters: Record<string, number | string | boolean | null>;
  scalars: Record<string, number>;
  tags: Record<string, unknown>;
  notes: string | null;
  bookmarked: boolean;
  is_stale: boolean;
  started_at: string | null;
  completed_at: string | null;
}

export interface SweepDetail {
  sweep: Sweep;
  observables: Observable[];
  runs: RunRow[];
  studies: Study[];
}

export interface Resource {
  id: number;
  uuid: string;
  run_id: number | null;
  name: string;
  resource_type: string;
  file_hash: string;
  rel_path: string;
  file_size: number;
  mime_type: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  stored: boolean;
  abs_path: string | null;
}

export interface RunValue {
  observable_name: string;
  observable_uuid: string;
  dtype: Observable["dtype"];
  unit: string | null;
  stage: string;
  scalar_value: number | null;
  array_key: string | null;
  resource_id: number | null;
  image_set_members:
    | { index: number; resource_id: number; label: string | null }[]
    | null;
  is_stale: boolean;
  recorded_at: string;
  value_uuid: string;
}

export interface ArtifactEdgeRow {
  id: number;
  uuid: string;
  parent_kind: "run" | "resource" | "observable_value" | "named_plot";
  parent_id: number;
  child_kind: "run" | "resource" | "observable_value" | "named_plot";
  child_id: number;
  relation: string;
  role: string | null;
  name: string | null;
  created_at: string;
}

export interface RunNav {
  prev_id: number | null;
  prev_uuid: string | null;
  next_id: number | null;
  next_uuid: string | null;
  index: number;
  total: number;
}

export interface RunDetail {
  run: Run;
  sweep: Sweep;
  studies: Study[];
  values: RunValue[];
  resources: Resource[];
  lineage_up: ArtifactEdgeRow[];
  lineage_down: ArtifactEdgeRow[];
  nav: RunNav;
}

class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!r.ok) {
    let body: unknown = null;
    try {
      body = await r.json();
    } catch {
      body = await r.text();
    }
    throw new ApiError(`${r.status} ${r.statusText} — ${url}`, r.status, body);
  }
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

export const api = {
  catalogue: () => jsonFetch<Catalogue>("/api/catalogue"),
  summary:   () => jsonFetch<CatalogueSummary>("/api/catalogue/summary"),

  sweeps:    () =>
    jsonFetch<Sweep[]>("/api/catalogues/1/sweeps"),   // current catalogue (only one per server)
  sweep:     (id: number) => jsonFetch<Sweep>(`/api/sweeps/${id}`),
  sweepRuns: (id: number) => jsonFetch<Run[]>(`/api/sweeps/${id}/runs`),
  sweepObservables: (id: number) => jsonFetch<Observable[]>(`/api/sweeps/${id}/observables`),
  sweepDetail: (id: number) => jsonFetch<SweepDetail>(`/api/sweeps/${id}/detail`),

  run:       (id: number) => jsonFetch<Run>(`/api/runs/${id}`),
  runDetail: (id: number) => jsonFetch<RunDetail>(`/api/runs/${id}/detail`),

  studies:   () => jsonFetch<Study[]>("/api/studies"),
  study:     (uuid: string) => jsonFetch<StudyDetail>(`/api/studies/${uuid}`),
  createStudy: (body: { name: string; description?: string | null; tags?: Record<string, unknown> }) =>
    jsonFetch<Study>("/api/studies", { method: "POST", body: JSON.stringify(body) }),

  stale:     (kind?: "run" | "observable_value" | "named_plot") => {
    const q = kind ? `?kind=${kind}` : "";
    return jsonFetch<StaleArtifact[]>(`/api/stale${q}`);
  },

  lineage: (uuid: string, direction: "up" | "down" = "down", maxDepth = 10) =>
    jsonFetch<LineageWalk>(
      `/api/lineage?uuid=${encodeURIComponent(uuid)}` +
      `&direction=${direction}&max_depth=${maxDepth}`,
    ),
};
