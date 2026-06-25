import { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  createRoute,
  Outlet,
} from "@tanstack/react-router";
import { lazy, Suspense } from "react";

import { AppShell } from "@/components/AppShell";
import { api } from "@/lib/api";

// Routes are code-split — each page lands in its own chunk and is fetched
// on first navigation. The initial bundle stays small enough that the
// home page paints fast even on a cold cache.
const HomePage           = lazy(() => import("@/routes/HomePage").then(m => ({ default: m.HomePage })));
const SweepDetailPage    = lazy(() => import("@/routes/SweepDetailPage").then(m => ({ default: m.SweepDetailPage })));
const RunDetailPage      = lazy(() => import("@/routes/RunDetailPage").then(m => ({ default: m.RunDetailPage })));
const PlotsIndexPage     = lazy(() => import("@/routes/PlotsIndexPage").then(m => ({ default: m.PlotsIndexPage })));
const PlotDetailPage     = lazy(() => import("@/routes/PlotDetailPage").then(m => ({ default: m.PlotDetailPage })));
const PlotEditPage       = lazy(() => import("@/routes/PlotEditPage").then(m => ({ default: m.PlotEditPage })));
const ResourceDetailPage = lazy(() => import("@/routes/ResourceDetailPage").then(m => ({ default: m.ResourceDetailPage })));
const ResourcesIndexPage = lazy(() => import("@/routes/ResourcesIndexPage").then(m => ({ default: m.ResourcesIndexPage })));

const RouteFallback = (
  <div className="eyebrow text-ink-fade py-12">loading…</div>
);

interface RouterContext {
  queryClient: QueryClient;
}

// ─── URL search schemas ──────────────────────────────────────────────────────
// Page-level view state lives in the URL so reloads, deep links, and shared
// URLs all reopen to the same configuration. Each schema is hand-validated
// (no Zod dependency) and tolerant of missing / mistyped values — anything
// unparseable falls back to a sensible default rather than throwing.

export type HomeFilter = "all" | "stale" | "running" | "failed" | "completed";
export type HomeView = "flat" | "grouped";
export type HomeSortCol = "name" | "params" | "runs" | "stale";
export type HomeSortDir = "asc" | "desc";

// Every field is optional so <Link to="..."> without `search` keeps working
// and the URL stays clean of default-valued keys. Centralize defaults in
// HOME_DEFAULTS / SWEEP_DEFAULTS below; consumers should call
// useHomeSearch / useSweepSearch which fill them in.
export interface HomeSearch {
  q?: string;
  filter?: HomeFilter;
  view?: HomeView;
  sortCol?: HomeSortCol;
  sortDir?: HomeSortDir;
  /** UUID of the study to scope the catalogue view to. null = all sweeps. */
  study?: string | null;
  /** Sweeps-table row density. */
  density?: "compact" | "dense";
  /** Column keys hidden in the sweeps table. */
  hide?: string[];
}

export const HOME_DEFAULTS: Required<HomeSearch> = {
  q: "",
  filter: "all",
  view: "flat",
  sortCol: "name",
  sortDir: "asc",
  study: null,
  density: "compact",
  hide: [],
};

const HOME_FILTERS: HomeFilter[] = [
  "all", "stale", "running", "failed", "completed",
];
const HOME_VIEWS: HomeView[] = ["flat", "grouped"];
const HOME_SORT_COLS: HomeSortCol[] = ["name", "params", "runs", "stale"];

export interface SweepSearch {
  /** Runs-table row density. */
  density?: "compact" | "dense";
  /** Column keys hidden in the runs table. Param keys are prefixed `p:`,
   *  scalars `o:`, fixed columns by their internal key (e.g. "status"). */
  hide?: string[];
  /** Names of array_1d observables to hide in the array overlay grid. */
  arrHide?: string[];
  /** Per-observable color-by override, keyed by observable name. */
  arrColor?: Record<string, string>;
  /** Per-observable explicit log-y override (else heuristic decides). */
  arrLog?: Record<string, boolean>;
  /** Visual-comparison observable. */
  vizObs?: string;
  /** Row axis parameter for the visual-comparison grid. */
  vizRow?: string;
  /** Column axis parameter for the visual-comparison grid. */
  vizCol?: string;
  /** Per-parameter slice value. Each entry is the chosen value; null = "all".
   *  Only meaningful for params not currently on a grid axis. */
  vizSlices?: Record<string, string | null>;
  /** Frame index for image_set visual observables. */
  vizFrame?: number;
}

export const SWEEP_DEFAULTS = {
  vizFrame: 0,
} as const;

function parseSlices(value: unknown): Record<string, string | null> {
  // Accept the same JSON-ish shape we emit; ignore anything else.
  if (!value || typeof value !== "object") return {};
  const out: Record<string, string | null> = {};
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (typeof v === "string") out[k] = v;
    else if (v === null) out[k] = null;
  }
  return out;
}

const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: () => (
    <AppShell>
      <Suspense fallback={RouteFallback}>
        <Outlet />
      </Suspense>
    </AppShell>
  ),
});

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: HomePage,
  validateSearch: (raw: Record<string, unknown>): HomeSearch => {
    const out: HomeSearch = {};
    if (typeof raw.q === "string" && raw.q) out.q = raw.q;
    if (typeof raw.filter === "string" && HOME_FILTERS.includes(raw.filter as HomeFilter)) {
      out.filter = raw.filter as HomeFilter;
    }
    if (typeof raw.view === "string" && HOME_VIEWS.includes(raw.view as HomeView)) {
      out.view = raw.view as HomeView;
    }
    if (typeof raw.sortCol === "string" && HOME_SORT_COLS.includes(raw.sortCol as HomeSortCol)) {
      out.sortCol = raw.sortCol as HomeSortCol;
    }
    if (raw.sortDir === "asc" || raw.sortDir === "desc") {
      out.sortDir = raw.sortDir;
    }
    if (typeof raw.study === "string" && raw.study) out.study = raw.study;
    if (raw.density === "compact" || raw.density === "dense") out.density = raw.density;
    if (Array.isArray(raw.hide)) {
      const list = (raw.hide as unknown[]).filter((v): v is string => typeof v === "string");
      if (list.length) out.hide = list;
    }
    return out;
  },
});

const sweepDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sweeps/$sweepUuid",
  component: SweepDetailPage,
  // Hovering a sweep link triggers this loader (defaultPreload: "intent").
  // ensureQueryData hits cache if fresh, otherwise fetches + populates so
  // the navigation paints with no waterfall. queryKey MUST match the
  // component's useSweepDetail key for the cache hit to land.
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData({
      queryKey: ["sweep", params.sweepUuid, "detail"],
      queryFn: () => api.sweepDetail(params.sweepUuid),
    }),
  validateSearch: (raw: Record<string, unknown>): SweepSearch => {
    const out: SweepSearch = {};
    if (raw.density === "compact" || raw.density === "dense") out.density = raw.density;
    if (Array.isArray(raw.hide)) {
      const list = (raw.hide as unknown[]).filter((v): v is string => typeof v === "string");
      if (list.length) out.hide = list;
    }
    if (Array.isArray(raw.arrHide)) {
      const list = (raw.arrHide as unknown[]).filter((v): v is string => typeof v === "string");
      if (list.length) out.arrHide = list;
    }
    if (raw.arrColor && typeof raw.arrColor === "object") {
      const m: Record<string, string> = {};
      for (const [k, v] of Object.entries(raw.arrColor)) if (typeof v === "string") m[k] = v;
      if (Object.keys(m).length) out.arrColor = m;
    }
    if (raw.arrLog && typeof raw.arrLog === "object") {
      const m: Record<string, boolean> = {};
      for (const [k, v] of Object.entries(raw.arrLog)) if (typeof v === "boolean") m[k] = v;
      if (Object.keys(m).length) out.arrLog = m;
    }
    if (typeof raw.vizObs === "string" && raw.vizObs) out.vizObs = raw.vizObs;
    if (typeof raw.vizRow === "string" && raw.vizRow) out.vizRow = raw.vizRow;
    if (typeof raw.vizCol === "string" && raw.vizCol) out.vizCol = raw.vizCol;
    const slices = parseSlices(raw.vizSlices);
    if (Object.keys(slices).length > 0) out.vizSlices = slices;
    if (typeof raw.vizFrame === "number" && raw.vizFrame > 0) {
      out.vizFrame = Math.max(0, Math.floor(raw.vizFrame));
    }
    return out;
  },
});

export interface RunSearch {
  /** Sweep table column to order prev/next by (e.g. "p:Re", "o:result.Cd"). */
  sortBy?: string;
  sortDesc?: boolean;
  /** Substring filter — uuid, status, params, scalars, notes. Same as sweep table. */
  filter?: string;
}

const runDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs/$runUuid",
  component: RunDetailPage,
  // Prefetch the default (no-sort, no-filter) run detail on hover. The
  // component swaps to a refined query when the user actually arrives with
  // sortBy/filter search params — fine, that's still a fast network call.
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData({
      queryKey: ["run", params.runUuid, "detail", null, 0, null],
      queryFn: () => api.runDetail(params.runUuid),
    }),
  validateSearch: (raw: Record<string, unknown>): RunSearch => {
    const out: RunSearch = {};
    if (typeof raw.sortBy === "string" && raw.sortBy) out.sortBy = raw.sortBy;
    if (raw.sortDesc === true || raw.sortDesc === "1") out.sortDesc = true;
    if (typeof raw.filter === "string" && raw.filter) out.filter = raw.filter;
    return out;
  },
});

const resourcesIndexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/resources",
  component: ResourcesIndexPage,
  validateSearch: (raw: Record<string, unknown>) => {
    const out: {
      sweep?: string;
      study?: string;
      type?: string;
      q?: string;
      density?: "compact" | "dense";
      hide?: string[];
    } = {};
    if (typeof raw.sweep === "string" && raw.sweep) out.sweep = raw.sweep;
    if (typeof raw.study === "string" && raw.study) out.study = raw.study;
    if (raw.density === "compact" || raw.density === "dense") out.density = raw.density;
    if (Array.isArray(raw.hide)) {
      const list = (raw.hide as unknown[]).filter((v): v is string => typeof v === "string");
      if (list.length) out.hide = list;
    }
    if (typeof raw.type === "string" && raw.type) out.type = raw.type;
    if (typeof raw.q === "string" && raw.q) out.q = raw.q;
    return out;
  },
});

const resourceDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/resources/$resourceUuid",
  component: ResourceDetailPage,
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData({
      queryKey: ["resource", params.resourceUuid, "detail"],
      queryFn: () => api.resourceDetail(params.resourceUuid),
    }),
});

const plotsIndexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/plots",
  component: PlotsIndexPage,
});

const plotDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/plots/$plotId",
  component: PlotDetailPage,
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData({
      queryKey: ["named-plots", params.plotId],
      queryFn: () => api.namedPlot(params.plotId),
    }),
  validateSearch: (raw: Record<string, unknown>) => {
    const out: { ghost?: string } = {};
    // The ghost is a JSON-encoded PlotConfig snapshot. Stored as a string
    // because TanStack search params don't preserve nested objects cleanly
    // through the URL, and we want it shareable.
    if (typeof raw.ghost === "string" && raw.ghost) out.ghost = raw.ghost;
    return out;
  },
});

const plotEditRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/plots/$plotId/edit",
  component: PlotEditPage,
});

export const routeTree = rootRoute.addChildren([
  homeRoute,
  sweepDetailRoute,
  runDetailRoute,
  resourcesIndexRoute,
  resourceDetailRoute,
  plotsIndexRoute,
  plotDetailRoute,
  plotEditRoute,
]);
