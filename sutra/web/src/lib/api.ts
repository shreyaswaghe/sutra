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
  /** {param_name: free-text} — hover-tooltip source for runs-table headers. */
  parameter_descriptions: Record<string, string>;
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
  n_stale: number;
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
  /** Artifact UUID for link targets; null when the artifact was deleted but
   *  edges still reference it. */
  uuid: string | null;
  relation: string;
  depth: number;
  edge_id: number;
  /** Raw edge metadata. Prefer `display_name` for rendering. */
  name: string | null;
  /** Pre-resolved label: artifact's own name when available, else edge.name. */
  display_name: string | null;
  role: string | null;
  /** Resource-only: absolute filesystem path. Lets ResourceLink offer
   *  'Copy filesystem path' from lineage rows. */
  path?: string | null;
}

export interface LineageWalk {
  kind: string;
  id: number;
  uuid: string;
  direction: "up" | "down";
  edges: LineageEdge[];
}

export interface ChatSession {
  uuid: string;
  name: string;
  messages: unknown[];          // the panel knows the shape
  pinned: boolean;
  created_at: string | null;
  updated_at: string | null;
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

export interface NamedPlotSource {
  sweep_id: number;
  label: string | null;
}

export interface NamedPlot {
  id: number;
  uuid: string;
  name: string;
  config: Record<string, unknown>;
  bookmarked: boolean;
  is_stale: boolean;
  created_at: string | null;
  updated_at: string | null;
  sources: NamedPlotSource[];
  /** null = auto mode (all catalogue sweeps in the pool); list = curated. */
  sweep_uuids: string[] | null;
}

export interface NamedPlotDetail extends NamedPlot {
  /** Active sources — sweeps that are both in the pool AND have every
   *  configured column visible. These contribute runs to the plot. */
  sources_detail: Array<{
    sweep: Sweep;
    parameter_schema: Record<string, unknown[]>;
  }>;
  /** Every sweep in the catalogue, with per-sweep status (in_pool means
   *  it's part of config.sweep_uuids — or auto-included when sweep_uuids
   *  is null; columns_match means the configured x/y/c live in its schema).
   *  Used by the Sources section to render checkbox toggles. */
  candidate_sweeps: Array<{
    sweep: Sweep;
    parameter_schema: Record<string, unknown[]>;
    observable_names: string[];
    in_pool: boolean;
    columns_match: boolean;
  }>;
  runs: Array<RunRow & { sweep_uuid: string }>;
  observables: Observable[];
}

export interface ObservableCoverage {
  name: string;
  unit: string | null;
  n_sweeps: number;
  sweep_ids: number[];
  /** Parameter that's recorded by the most of this observable's sweeps,
   *  plus that count. Drives the "+ new plot" smart-default seed. */
  top_param: { name: string; n_sweeps: number } | null;
}

export interface ArrayPayload {
  dtype: "array_1d" | "array_2d" | "array_3d";
  shape: number[];
  unit: string | null;
  /** Nested list mirroring `shape`. Numeric leaves only. */
  data: number[] | number[][] | number[][][];
}

export interface SweepArrayBatch {
  observable: { name: string; dtype: string; unit: string | null };
  runs: Array<{
    run_id: number;
    run_uuid: string;
    parameters: Record<string, number | string | boolean | null>;
    /** array_1d-flat list; array_2d would be number[][] but the UI only
     *  points this endpoint at array_1d observables today. */
    data: number[];
  }>;
}

export interface VisualCell {
  run_id: number;
  run_uuid: string;
  parameters: Record<string, number | string | boolean | null>;
  obs_value_id: number;
  dtype: "image" | "image_set" | "video";
  resource_id: number | null;
  resource_uuid: string | null;
  /** Non-null only when dtype === "image_set". Ordered by index. */
  frames:
    | {
        index: number;
        resource_id: number;
        resource_uuid: string | null;
        label: string | null;
      }[]
    | null;
}

export interface ResourceDetail {
  resource: Resource;
  /** The run that produced / owns this resource (resource.run_id). */
  producing_run: Run | null;
  lineage_up: ArtifactEdgeRow[];
  lineage_down: ArtifactEdgeRow[];
}

export interface ResourceListRow {
  resource: Resource;
  /** The producing run, minimal projection. */
  run: { uuid: string; parameters: Record<string, unknown> } | null;
  /** The sweep that the producing run belongs to. */
  sweep: { uuid: string; name: string } | null;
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
  resource_uuid: string | null;
  image_set_members:
    | {
        index: number;
        resource_id: number;
        resource_uuid: string | null;
        label: string | null;
      }[]
    | null;
  is_stale: boolean;
  recorded_at: string;
  value_uuid: string;
}

export type ArtifactKind = "run" | "resource" | "observable_value" | "named_plot";

export interface ArtifactEdgeRow {
  id: number;
  uuid: string;
  parent_kind: ArtifactKind;
  parent_id: number;
  child_kind: ArtifactKind;
  child_id: number;
  relation: string;
  role: string | null;
  name: string | null;
  created_at: string;
  /** The "other side" of the edge from the focal artifact's perspective —
   *  pre-resolved by the backend so the UI doesn't have to lookup. */
  other_kind: ArtifactKind;
  other_uuid: string | null;
  other_name: string | null;
  /** Resource-only: absolute filesystem path of the other side. Enables
   *  'Copy filesystem path' on lineage-edge ResourceLink right-clicks. */
  other_path?: string | null;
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
    // Read the body once as text; try JSON-decoding it so callers see
    // structured errors when the server sent them, but never re-read the
    // stream (the previous version called r.json() then r.text() on error,
    // which threw "body stream already read").
    const text = await r.text();
    let body: unknown = text;
    try { body = JSON.parse(text); } catch { /* keep as text */ }
    const detail =
      typeof body === "object" && body && "detail" in body
        ? ` — ${String((body as { detail: unknown }).detail)}`
        : text
          ? ` — ${text.slice(0, 200)}`
          : "";
    throw new ApiError(
      `${r.status} ${r.statusText}${detail}`,
      r.status,
      body,
    );
  }
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

export const api = {
  summary:   () => jsonFetch<CatalogueSummary>("/api/catalogue/summary"),

  sweepObservables: (uuid: string) =>
    jsonFetch<Observable[]>(`/api/sweeps/${uuid}/observables`),
  sweepDetail: (uuid: string) =>
    jsonFetch<SweepDetail>(`/api/sweeps/${uuid}/detail`),
  sweepVisuals: (uuid: string, observableName: string) =>
    jsonFetch<VisualCell[]>(
      `/api/sweeps/${uuid}/visuals/${encodeURIComponent(observableName)}`,
    ),
  runArray: (uuid: string, observableName: string) =>
    jsonFetch<ArrayPayload>(
      `/api/runs/${uuid}/arrays/${encodeURIComponent(observableName)}`,
    ),
  sweepArrays: (uuid: string, observableName: string) =>
    jsonFetch<SweepArrayBatch>(
      `/api/sweeps/${uuid}/arrays/${encodeURIComponent(observableName)}`,
    ),
  sweepNamedPlots: (uuid: string) =>
    jsonFetch<NamedPlot[]>(`/api/sweeps/${uuid}/named-plots`),

  runDetail: (
    uuid: string,
    opts?: { sortBy?: string | null; sortDesc?: boolean; filter?: string | null },
  ) => {
    const qs = new URLSearchParams();
    if (opts?.sortBy)   qs.set("sort_by", opts.sortBy);
    if (opts?.sortDesc) qs.set("sort_desc", "1");
    if (opts?.filter)   qs.set("filter", opts.filter);
    const q = qs.toString();
    return jsonFetch<RunDetail>(
      `/api/runs/${uuid}/detail${q ? `?${q}` : ""}`,
    );
  },
  resourceDetail: (uuid: string) =>
    jsonFetch<ResourceDetail>(`/api/resources/${uuid}/detail`),
  resources: (filter?: {
    sweepUuid?: string | null;
    studyUuid?: string | null;
    resourceType?: string | null;
    q?: string | null;
  }) => {
    const params = new URLSearchParams();
    if (filter?.sweepUuid) params.set("sweep_uuid", filter.sweepUuid);
    if (filter?.studyUuid) params.set("study_uuid", filter.studyUuid);
    if (filter?.resourceType) params.set("resource_type", filter.resourceType);
    if (filter?.q) params.set("q", filter.q);
    const qs = params.toString();
    return jsonFetch<ResourceListRow[]>(
      `/api/resources${qs ? `?${qs}` : ""}`,
    );
  },

  lineage: (uuid: string, direction: "up" | "down" = "down", maxDepth = 10) =>
    jsonFetch<LineageWalk>(
      `/api/lineage?uuid=${encodeURIComponent(uuid)}` +
      `&direction=${direction}&max_depth=${maxDepth}`,
    ),

  observableCoverage: (catalogueId: number) =>
    jsonFetch<ObservableCoverage[]>(
      `/api/catalogues/${catalogueId}/observable-coverage`,
    ),

  namedPlots: () => jsonFetch<NamedPlot[]>("/api/named-plots"),
  namedPlot:  (uuid: string) => jsonFetch<NamedPlotDetail>(`/api/named-plots/${uuid}`),
  createNamedPlot: (body: { name: string; config: Record<string, unknown>; sweep_id?: number | null }) =>
    jsonFetch<NamedPlot>("/api/named-plots", { method: "POST", body: JSON.stringify(body) }),
  updateNamedPlot: (uuid: string, patch: { name?: string; config?: Record<string, unknown>; sweep_ids?: number[] }) =>
    jsonFetch<NamedPlot>(`/api/named-plots/${uuid}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteNamedPlot: (uuid: string) =>
    jsonFetch<{ ok: boolean }>(`/api/named-plots/${uuid}`, { method: "DELETE" }),

  /** Mention typeahead: returns up to `limit` artifacts whose label or uuid
   * matches the query, ranked by exact-prefix → contains → uuid-prefix. */
  mentions: (q: string, opts?: { kinds?: string[]; limit?: number }) => {
    const params = new URLSearchParams({ q });
    if (opts?.kinds?.length) params.set("kinds", opts.kinds.join(","));
    if (opts?.limit)         params.set("limit", String(opts.limit));
    return jsonFetch<{
      kind:     "sweep" | "study" | "plot" | "observable" | "run" | "resource";
      uuid:     string;
      label:    string;
      sublabel: string;
    }[]>(`/api/mentions?${params.toString()}`);
  },

  // ── Chat sessions ────────────────────────────────────────────────────
  listChatSessions: () =>
    jsonFetch<ChatSession[]>("/api/chat-sessions"),
  createChatSession: (body: { name: string; messages: unknown[] }) =>
    jsonFetch<ChatSession>("/api/chat-sessions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getChatSession: (uuid: string) =>
    jsonFetch<ChatSession>(`/api/chat-sessions/${uuid}`),
  updateChatSession: (uuid: string,
    patch: { name?: string; messages?: unknown[]; pinned?: boolean }) =>
    jsonFetch<ChatSession>(`/api/chat-sessions/${uuid}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  deleteChatSession: (uuid: string) =>
    jsonFetch<{ ok: boolean }>(`/api/chat-sessions/${uuid}`, {
      method: "DELETE",
    }),

  codePlotComplete: (body: {
    source: string;
    line:   number;    // 1-indexed
    column: number;    // 0-indexed
    df_columns?:        string[];
    array_observables?: string[];
  }, signal?: AbortSignal) =>
    jsonFetch<{
      completions: { label: string; type: string; detail: string | null }[];
      error?: string;
    }>("/api/codeplot/complete", {
      method: "POST",
      body:   JSON.stringify(body),
      signal,
    }),

  codePlotSchema: (uuid: string) =>
    jsonFetch<{
      df_columns:        string[];
      array_observables: string[];
      n_runs:            number;
      runs:              {
        uuid:       string;
        sweep_uuid: string;
        params:     Record<string, unknown>;
      }[];
    }>(`/api/named-plots/${uuid}/schema`),

  promoteCodePlot: (uuid: string,
    body: { sweep_uuid: string; observable_name: string; description?: string }) =>
    jsonFetch<{
      observable_uuid: string;
      observable_name: string;
      rendered:        number;
      failed:          number;
      failures:        { run_uuid: string; message: string }[];
    }>(`/api/named-plots/${uuid}/promote-to-observable`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /** Preview render for a code_plot. Returns {blob, stdout} so the caller
   * can show both the PNG and any print() output. Throws a CodePlotError-
   * shaped object (now includes .stdout from the failing script) on 422.  */
  renderCodePlotPreview: async (
    uuid: string,
    body: {
      source: string;
      sweep_uuids?: string[] | null;
      figsize?: [number, number];
      dpi?: number;
      run_uuid?: string | null;
    },
  ): Promise<{ blob: Blob; stdout: string }> => {
    const r = await fetch(`/api/named-plots/${uuid}/render-preview`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    if (r.status === 422) {
      const err = (await r.json()) as {
        detail: {
          message: string;
          traceback: string;
          line_no: number | null;
          stdout?: string;
        };
      };
      throw err.detail;
    }
    if (!r.ok) throw new Error(`render failed: ${r.status} ${r.statusText}`);
    const blob = await r.blob();
    const encoded = r.headers.get("X-Code-Plot-Stdout") ?? "";
    let stdout = "";
    try {
      if (encoded) {
        // atob returns a binary string (one byte per char). UTF-8 decode
        // through Uint8Array so the worker's `…` etc. survive the trip.
        const bytes = Uint8Array.from(atob(encoded), (c) => c.charCodeAt(0));
        stdout = new TextDecoder().decode(bytes);
      }
    } catch {
      stdout = "";
    }
    return { blob, stdout };
  },
};
