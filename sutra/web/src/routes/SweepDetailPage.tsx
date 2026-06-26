import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { isTypingTarget } from "@/lib/keyboard";
import { useQueryClient } from "@tanstack/react-query";
import { useSweepDetail } from "@/lib/queries";
import { StatusBar } from "@/components/StatusBar";
import { StatusDot } from "@/components/StatusDot";
import { CopyButton } from "@/components/CopyButton";
import { SweepBacklinks } from "@/components/SweepBacklinks";
import { VisualComparisonGrid } from "@/components/VisualComparisonGrid";
import {
  copyToClipboard,
  openInNewTab,
  useContextMenu,
} from "@/components/ContextMenu";
import {
  TABLE_DENSITY_PY,
  TableControls,
  type TableDensity,
} from "@/components/TableControls";

// Plotly is heavy — only fetch the array-overlay chunk on sweep pages that
// actually have array_1d observables.
const ArrayOverlayPlot = lazy(() =>
  import("@/components/ArrayOverlayPlot").then((m) => ({
    default: m.ArrayOverlayPlot,
  })),
);
import type { Observable, RunRow } from "@/lib/api";
import { cn } from "@/lib/utils";
import { fmtNumber } from "@/lib/notation";
import { useDblCopy } from "@/lib/useDblCopy";

export function SweepDetailPage() {
  const { sweepUuid } = useParams({ from: "/sweeps/$sweepUuid" });
  const { data, isLoading, error } = useSweepDetail(sweepUuid);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading sweep…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load sweep {sweepUuid}.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { sweep, observables, runs, studies } = data;

  const paramKeys = Object.keys(sweep.parameter_schema || {});
  const scalarObs = observables.filter((o) => o.dtype === "scalar");
  const nonScalarObs = observables.filter((o) => o.dtype !== "scalar");

  const statusCounts = runs.reduce<Record<string, number>>((acc, r) => {
    acc[r.status] = (acc[r.status] ?? 0) + 1;
    return acc;
  }, {});
  const staleCount = runs.filter((r) => r.is_stale).length;

  return (
    <div className="space-y-10">
      <Header
        sweepName={sweep.name}
        description={sweep.description}
        sweepUuid={sweep.uuid}
        studyChips={studies.map((s) => ({ uuid: s.uuid, name: s.name }))}
        paramKeys={paramKeys}
        observables={observables}
        runCount={runs.length}
        statusCounts={statusCounts}
        staleCount={staleCount}
      />
      <RunsTable
        runs={runs}
        paramKeys={paramKeys}
        scalarObs={scalarObs}
        nonScalarObs={nonScalarObs}
        paramDescriptions={sweep.parameter_descriptions ?? {}}
      />
      {observables.some((o) => o.dtype === "array_1d") && (
        <Suspense
          fallback={
            <div className="border border-rule h-[120px] flex items-center justify-center text-[12px] text-ink-fade italic">
              loading array plot…
            </div>
          }
        >
          <ArrayOverlayPlot sweepUuid={sweep.uuid} observables={observables} />
        </Suspense>
      )}
      <VisualComparisonGrid sweepUuid={sweep.uuid} observables={observables} />
      <SweepBacklinks sweepUuid={sweep.uuid} />
    </div>
  );
}

// ─── Header ──────────────────────────────────────────────────────────────────

function Header({
  sweepName,
  description,
  sweepUuid,
  studyChips,
  paramKeys,
  observables,
  runCount,
  statusCounts,
  staleCount,
}: {
  sweepName: string;
  description: string | null;
  sweepUuid: string;
  studyChips: { uuid: string; name: string }[];
  paramKeys: string[];
  observables: Observable[];
  runCount: number;
  statusCounts: Record<string, number>;
  staleCount: number;
}) {
  return (
    <section className="space-y-2.5 pb-4 border-b border-rule">
      <div className="flex items-baseline gap-2 eyebrow">
        <Link to="/" className="hover:text-accent transition-colors">
          sweeps
        </Link>
        <span className="text-ink-fade">/</span>
        <span className="text-ink">{sweepName}</span>
      </div>

      {/* Title row: name + uuid + study chips on the left, stats + status bar
          on the right. Single-line, wraps at narrow widths. */}
      <div className="flex items-baseline gap-x-6 gap-y-2 flex-wrap">
        <div className="flex items-baseline gap-3 min-w-0">
          <h1 className="serif text-[1.7rem] leading-none tracking-tight font-semibold text-ink">
            {sweepName}
          </h1>
          <CopyButton
            text={sweepUuid}
            label="sweep UUID"
            className="mono text-[11px] text-ink-fade tabular hover:text-accent truncate leading-none"
          >
            <span>{sweepUuid}</span>
          </CopyButton>
        </div>
        {studyChips.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {studyChips.map((s) => (
              <span
                key={s.uuid}
                className="mono text-[10px] uppercase tracking-wider border border-rule px-1.5 py-0.5 text-ink-soft leading-tight"
                title={s.uuid}
              >
                {s.name}
              </span>
            ))}
          </div>
        )}
        <div className="ml-auto flex items-center gap-5">
          <div className="flex items-baseline gap-x-4 gap-y-1 mono text-[12px] tabular leading-none">
            <InlineStat label="runs" value={runCount} />
            <InlineStat label="p" value={paramKeys.length} />
            <InlineStat label="obs" value={observables.length} />
            <InlineStat label="stale" value={staleCount} accent={staleCount > 0} />
          </div>
          <StatusBar counts={statusCounts} className="min-w-[160px]" />
        </div>
      </div>

      {description && (
        <p className="text-ink-soft text-[13.5px] leading-snug max-w-3xl">
          {description}
        </p>
      )}

      <SpecStrip paramKeys={paramKeys} observables={observables} />
    </section>
  );
}

function InlineStat({
  label,
  value,
  accent = false,
}: {
  label: string;
  value: number;
  accent?: boolean;
}) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="text-ink-fade text-[10.5px] uppercase tracking-wider">
        {label}
      </span>
      <span className={"font-medium tabular " + (accent ? "text-accent" : "text-ink")}>
        {value}
      </span>
    </span>
  );
}

function SpecStrip({
  paramKeys,
  observables,
}: {
  paramKeys: string[];
  observables: Observable[];
}) {
  const { copy, lastCopied } = useDblCopy();
  // Group observables by stage so they're chunked rather than a wall of text.
  const byStage = observables.reduce<Record<string, Observable[]>>((acc, o) => {
    (acc[o.stage] ||= []).push(o);
    return acc;
  }, {});
  const stageOrder = ["setup", "result", "diagnostic"];
  const stages = [
    ...stageOrder.filter((s) => byStage[s]),
    ...Object.keys(byStage).filter((s) => !stageOrder.includes(s)),
  ];

  return (
    <div className="space-y-1 pt-1">
      <SpecRow label="params">
        {paramKeys.length === 0 ? (
          <span className="text-ink-fade italic">(none)</span>
        ) : (
          <span className="mono text-[12px] tabular">
            {paramKeys.map((p, i) => (
              <span key={p}>
                <span
                  className={cn(
                    "text-ink cursor-pointer select-none transition-colors",
                    "hover:underline decoration-dotted underline-offset-[3px] decoration-ink-fade",
                    lastCopied === p && "text-positive",
                  )}
                  title={`double-click to copy parameter name: ${p}`}
                  onDoubleClick={(e) => {
                    e.stopPropagation();
                    copy(p);
                  }}
                >
                  {p}
                </span>
                {i < paramKeys.length - 1 && (
                  <span className="text-ink-fade"> × </span>
                )}
              </span>
            ))}
          </span>
        )}
      </SpecRow>
      <SpecRow label="obs">
        {observables.length === 0 ? (
          <span className="text-ink-fade italic">(none declared)</span>
        ) : (
          <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1 mono text-[12px]">
            {stages.map((stage, si) => (
              <span key={stage} className="inline-flex items-baseline gap-x-2">
                {stages.length > 1 && (
                  <span className="text-ink-fade text-[10px] uppercase tracking-wider">
                    {stage}
                  </span>
                )}
                {byStage[stage].map((o, i) => (
                  <span key={o.id} title={`${o.dtype} · ${o.uuid} (double-click to copy uuid)`}>
                    <span
                      className={cn(
                        "text-ink cursor-pointer select-none transition-colors",
                        "hover:underline decoration-dotted underline-offset-[3px] decoration-ink-fade",
                        lastCopied === o.uuid && "text-positive",
                      )}
                      onDoubleClick={(e) => {
                        e.stopPropagation();
                        copy(o.uuid);
                      }}
                    >
                      {o.name}
                    </span>
                    <span className="text-ink-fade"> ({dtypeShort(o.dtype)})</span>
                    {i < byStage[stage].length - 1 && (
                      <span className="text-ink-fade">,</span>
                    )}
                  </span>
                ))}
                {si < stages.length - 1 && (
                  <span className="text-rule-strong mx-1">|</span>
                )}
              </span>
            ))}
          </span>
        )}
      </SpecRow>
    </div>
  );
}

function SpecRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline gap-3">
      <span className="text-ink-fade text-[10.5px] uppercase tracking-wider w-14 shrink-0 leading-snug">
        {label}
      </span>
      <div className="text-ink-soft min-w-0 leading-relaxed">{children}</div>
    </div>
  );
}

/** Tooltip for an observable column header: name, unit (if any), and
 *  the human description (if any), joined with em-dashes. */
function obsTooltip(o: Observable): string {
  const head = o.unit ? `${o.name} (${o.unit})` : o.name;
  return o.description ? `${head} — ${o.description}` : head;
}

function dtypeShort(dtype: Observable["dtype"]) {
  switch (dtype) {
    case "scalar":     return "f";
    case "array_1d":   return "1d";
    case "array_2d":   return "2d";
    case "array_3d":   return "3d";
    case "image":      return "img";
    case "image_set":  return "img+";
    case "video":      return "vid";
  }
}

// ─── Runs table ──────────────────────────────────────────────────────────────

type SortDir = "asc" | "desc" | null;
interface SortState {
  col: string;
  dir: SortDir;
}

type RunFilterKind = "all" | "stale" | "running" | "failed" | "completed" | "bookmarked";

function RunsTable({
  runs,
  paramKeys,
  scalarObs,
  nonScalarObs,
  paramDescriptions,
}: {
  runs: RunRow[];
  paramKeys: string[];
  scalarObs: Observable[];
  nonScalarObs: Observable[];
  paramDescriptions: Record<string, string>;
}) {
  const [sort, setSort] = useState<SortState>({ col: "id", dir: "asc" });
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<RunFilterKind>("all");
  const [selectedRunUuids, setSelectedRunUuids] = useState<Set<string>>(new Set());
  const searchInputRef = useRef<HTMLInputElement>(null);

  // LLM action tools dispatch these custom events. set_filter writes the
  // search box; select_runs highlights matching rows.
  useEffect(() => {
    const onFilter = (e: Event) =>
      setSearch((e as CustomEvent<{ filter: string }>).detail.filter);
    const onSelect = (e: Event) =>
      setSelectedRunUuids(
        new Set((e as CustomEvent<{ run_uuids: string[] }>).detail.run_uuids),
      );
    window.addEventListener("sutra:set-filter", onFilter);
    window.addEventListener("sutra:select-runs", onSelect);
    return () => {
      window.removeEventListener("sutra:set-filter", onFilter);
      window.removeEventListener("sutra:select-runs", onSelect);
    };
  }, []);

  // Density + per-column visibility persist via URL so reloads + shared links
  // restore the same column set + row height.
  const urlSearch = useSearch({ from: "/sweeps/$sweepUuid" });
  const navUrl = useNavigate({ from: "/sweeps/$sweepUuid" });
  const density: TableDensity = urlSearch.density ?? "compact";
  const hidden = useMemo(() => new Set(urlSearch.hide ?? []), [urlSearch.hide]);
  const setDensity = (d: TableDensity) =>
    navUrl({
      search: (prev) => ({ ...prev, density: d === "compact" ? undefined : d }),
      replace: true,
      resetScroll: false,
    });
  const toggleCol = (key: string) => {
    const next = new Set(hidden);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    navUrl({
      search: (prev) => ({ ...prev, hide: next.size ? Array.from(next) : undefined }),
      replace: true,
      resetScroll: false,
    });
  };
  const showAll = () =>
    navUrl({
      search: (prev) => ({ ...prev, hide: undefined }),
      replace: true,
      resetScroll: false,
    });
  const hideAll = (keys: string[]) => {
    const next = new Set([...hidden, ...keys]);
    navUrl({
      search: (prev) => ({ ...prev, hide: next.size ? Array.from(next) : undefined }),
      replace: true,
      resetScroll: false,
    });
  };
  const colDefs = useMemo(
    () => [
      ...paramKeys.map((p) => ({ key: `p:${p}`, label: p, group: "params" })),
      ...scalarObs.map((o) => ({ key: `o:${o.name}`, label: o.name, group: "scalars" })),
    ],
    [paramKeys, scalarObs],
  );
  const visibleParams = paramKeys.filter((p) => !hidden.has(`p:${p}`));
  const visibleScalars = scalarObs.filter((o) => !hidden.has(`o:${o.name}`));
  const py = TABLE_DENSITY_PY[density];

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return runs.filter((r) => {
      if (filter !== "all") {
        if (filter === "stale" && !r.is_stale) return false;
        if (filter === "bookmarked" && !r.bookmarked) return false;
        if (
          filter === "running" ||
          filter === "failed" ||
          filter === "completed"
        ) {
          if (r.status !== filter) return false;
        }
      }
      if (q) {
        const paramText = Object.entries(r.parameters)
          .map(([k, v]) => `${k}=${v}`)
          .join(" ");
        const scalarText = Object.entries(r.scalars)
          .map(([k, v]) => `${k}=${v}`)
          .join(" ");
        const hay = [
          r.uuid,
          r.status,
          paramText,
          scalarText,
          r.notes ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [runs, search, filter]);

  const sorted = useMemo(() => {
    const rows = [...filtered];
    if (sort.dir === null) return rows;
    rows.sort((a, b) => {
      const av = colValue(a, sort.col);
      const bv = colValue(b, sort.col);
      if (av === bv) return 0;
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      const cmp =
        typeof av === "number" && typeof bv === "number"
          ? av - bv
          : String(av).localeCompare(String(bv));
      return sort.dir === "asc" ? cmp : -cmp;
    });
    return rows;
  }, [filtered, sort]);

  // Per-column [min, max] for the inline value bars. Computed over the
  // *filtered* set so bars track the visible distribution.
  const ranges = useMemo(() => {
    const out: Record<string, { min: number; max: number }> = {};
    const add = (key: string, val: unknown) => {
      if (typeof val !== "number" || !Number.isFinite(val)) return;
      const cur = out[key];
      if (!cur) out[key] = { min: val, max: val };
      else {
        if (val < cur.min) cur.min = val;
        if (val > cur.max) cur.max = val;
      }
    };
    for (const r of filtered) {
      for (const p of paramKeys) add(`p:${p}`, r.parameters[p]);
      for (const o of scalarObs) add(`o:${o.name}`, r.scalars[o.name]);
    }
    return out;
  }, [filtered, paramKeys, scalarObs]);

  function clickHeader(col: string) {
    setSort((cur) => {
      if (cur.col !== col) return { col, dir: "asc" };
      if (cur.dir === "asc") return { col, dir: "desc" };
      return { col: "id", dir: "asc" };
    });
  }

  // The search payload carried into /runs/$uuid so the run-page prev/next
  // honours the same order + filter the user just left on this table. Default
  // values (id-asc, no filter) are dropped so the URL stays clean.
  const runNavSearch = useMemo(() => {
    const out: Record<string, unknown> = {};
    if (sort.dir && (sort.col !== "id" || sort.dir !== "asc")) {
      out.sortBy = sort.col;
      if (sort.dir === "desc") out.sortDesc = true;
    }
    if (search.trim()) out.filter = search.trim();
    return out;
  }, [sort, search]);

  const headerCopy = useDblCopy();

  const filterOptions: { value: RunFilterKind; label: string }[] = [
    { value: "all",         label: "all" },
    { value: "running",     label: "running" },
    { value: "completed",   label: "completed" },
    { value: "failed",      label: "failed" },
    { value: "stale",       label: "stale" },
    { value: "bookmarked",  label: "★" },
  ];

  return (
    <section>
      <div className="flex items-center gap-3 mb-3 flex-wrap">
        <h2 className="serif text-[1.2rem] font-semibold text-ink leading-none">
          Runs
        </h2>
        <span className="mono text-[11px] text-ink-fade tabular">
          {sorted.length === runs.length
            ? `[${runs.length}]`
            : `[${sorted.length} / ${runs.length}]`}
        </span>

        <div className="flex items-center border border-rule h-7 px-2 mono text-[12px] w-72 ml-2 focus-within:border-accent transition-colors">
          <span className="text-ink-fade mr-2">/</span>
          <input
            ref={searchInputRef}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="search runs by param, value, uuid…  (press / to focus)"
            className="bg-transparent outline-none flex-1 placeholder:text-ink-fade text-ink"
          />
          {search && (
            <button
              onClick={() => setSearch("")}
              className="text-ink-fade hover:text-ink ml-2"
              aria-label="clear search"
            >
              ×
            </button>
          )}
        </div>

        <div className="flex items-stretch border border-rule h-7 mono text-[11px]">
          {filterOptions.map((o, i) => (
            <button
              key={o.value}
              onClick={() => setFilter(o.value)}
              className={cn(
                "px-2.5 transition-colors",
                i > 0 && "border-l border-rule",
                filter === o.value
                  ? "bg-paper-2 text-ink"
                  : "text-ink-fade hover:text-ink",
              )}
              title={o.value === "bookmarked" ? "Bookmarked only" : `Filter: ${o.label}`}
            >
              {o.label}
            </button>
          ))}
        </div>

        {nonScalarObs.length > 0 && (
          <span className="eyebrow text-ink-fade">
            {nonScalarObs.length} non-scalar observable
            {nonScalarObs.length === 1 ? "" : "s"} — open a run to view
          </span>
        )}
        <div className="ml-auto">
          <TableControls
            density={density}
            onChangeDensity={setDensity}
            cols={colDefs}
            hidden={hidden}
            onToggleColumn={toggleCol}
            onShowAll={showAll}
            onHideAll={hideAll}
          />
        </div>
      </div>

      <VirtualizedRunsTable
        sorted={sorted}
        sort={sort}
        clickHeader={clickHeader}
        visibleParams={visibleParams}
        visibleScalars={visibleScalars}
        headerCopy={headerCopy}
        ranges={ranges}
        py={py}
        density={density}
        runNavSearch={runNavSearch}
        selectedRunUuids={selectedRunUuids}
        searchInputRef={searchInputRef}
        paramDescriptions={paramDescriptions}
      />
    </section>
  );
}


// ─── Virtualized table ─────────────────────────────────────────────────
//
// The runs table can hit 1000+ rows on real sweeps. Without virtualization,
// React renders every <tr> + its per-row useContextMenu hook, paying for a
// huge layout pass on each filter/sort/density flip. The virtualizer
// renders only the slice currently in view (plus a small overscan buffer)
// and uses padding rows to preserve total scroll height — table semantics
// stay intact for screen readers.

const ROW_HEIGHT_PX: Record<TableDensity, number> = {
  compact: 28,
  dense:   20,
};

function VirtualizedRunsTable({
  sorted, sort, clickHeader,
  visibleParams, visibleScalars, headerCopy,
  ranges, py, density, runNavSearch, selectedRunUuids,
  searchInputRef, paramDescriptions,
}: {
  sorted: RunRow[];
  sort: SortState;
  clickHeader: (col: string) => void;
  visibleParams: string[];
  visibleScalars: Observable[];
  headerCopy: ReturnType<typeof useDblCopy>;
  ranges: Record<string, { min: number; max: number }>;
  py: string;
  density: TableDensity;
  runNavSearch: Record<string, unknown>;
  selectedRunUuids: Set<string>;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
  paramDescriptions: Record<string, string>;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const colCount = 3 + visibleParams.length + visibleScalars.length;
  const estimateSize = ROW_HEIGHT_PX[density];
  const navigate = useNavigate();
  const qc       = useQueryClient();

  const [focusedIdx, setFocusedIdx] = useState<number | null>(null);

  const virtualizer = useVirtualizer({
    count: sorted.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => estimateSize,
    overscan: 8,
  });
  const items = virtualizer.getVirtualItems();
  const total = virtualizer.getTotalSize();
  const padTop    = items.length ? items[0].start : 0;
  const padBottom = items.length ? total - items[items.length - 1].end : 0;

  // Keep the focused index in-bounds when the sorted list changes
  // (sort, filter, density flip, etc.).
  useEffect(() => {
    if (focusedIdx !== null && focusedIdx >= sorted.length) {
      setFocusedIdx(sorted.length ? sorted.length - 1 : null);
    }
  }, [sorted.length, focusedIdx]);

  // Scroll the focused row into view. `align: "auto"` only scrolls when
  // the row is fully out of viewport — leaves selection drifting off the
  // edge as you hold j/k. We compute the viewport ourselves: when the
  // focused index lands in the top or bottom row of the visible window,
  // scroll one row in that direction.
  useEffect(() => {
    if (focusedIdx === null) return;
    const el = scrollRef.current;
    if (!el) return;
    const rowH = estimateSize;
    const firstFullyVisible = Math.ceil(el.scrollTop / rowH);
    const visibleRows       = Math.floor(el.clientHeight / rowH);
    const lastFullyVisible  = firstFullyVisible + visibleRows - 1;
    if (focusedIdx <= firstFullyVisible) {
      virtualizer.scrollToIndex(focusedIdx, { align: "start" });
    } else if (focusedIdx >= lastFullyVisible) {
      virtualizer.scrollToIndex(focusedIdx, { align: "end" });
    }
  }, [focusedIdx, virtualizer, estimateSize]);

  // Keyboard navigation — j/k row movement, Enter to open, G to bottom,
  // / to focus the search box, b to toggle bookmark on the focused row.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key !== "Enter") return;       // leave global mod-shortcuts alone

      if (e.key === "j" || e.key === "ArrowDown") {
        if (!sorted.length) return;
        e.preventDefault();
        setFocusedIdx((i) => Math.min(sorted.length - 1, (i ?? -1) + 1));
        return;
      }
      if (e.key === "k" || e.key === "ArrowUp") {
        if (!sorted.length) return;
        e.preventDefault();
        setFocusedIdx((i) => Math.max(0, (i ?? 1) - 1));
        return;
      }
      if (e.key === "G" && !mod) {
        if (!sorted.length) return;
        e.preventDefault();
        setFocusedIdx(sorted.length - 1);
        return;
      }
      if (e.key === "Enter" && focusedIdx !== null) {
        const r = sorted[focusedIdx];
        if (!r) return;
        e.preventDefault();
        if (mod) {
          openInNewTab(`/runs/${r.uuid}`);
        } else {
          navigate({
            to: "/runs/$runUuid",
            params: { runUuid: r.uuid },
            search: runNavSearch as never,
          });
        }
        return;
      }
      if (e.key === "/" && !mod) {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if (e.key === "b" && focusedIdx !== null && !mod) {
        const r = sorted[focusedIdx];
        if (!r) return;
        e.preventDefault();
        // Reuse the LLM tool dispatch endpoint — it's the one canonical
        // surface for bookmark_run, and it handles the toggle + emits
        // the right invalidate keys server-side.
        fetch("/api/llm/tool", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ name: "bookmark_run",
                                 args: { run_uuid: r.uuid } }),
        }).then(() => qc.invalidateQueries({ queryKey: ["sweep"] }));
        return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sorted, focusedIdx, navigate, runNavSearch, searchInputRef, qc]);

  const focusedUuid = focusedIdx !== null ? sorted[focusedIdx]?.uuid : null;

  return (
    <div
      ref={scrollRef}
      // Cap visible table height at 70vh so the rest of the page (visual
      // grids, plots) stays reachable without scrolling past 1000 rows.
      className="overflow-auto border-y border-rule"
      style={{ maxHeight: "70vh" }}
    >
      <table className="w-full border-collapse">
        <thead className="sticky top-0 bg-paper z-10">
          <tr className="border-b border-rule bg-paper-2/50">
            <Th col="bookmarked" sort={sort} onClick={clickHeader} className="w-8 px-3">
              <span aria-label="bookmark">★</span>
            </Th>
            <Th col="uuid" sort={sort} onClick={clickHeader} className="text-left pl-3 pr-6 w-[160px]">
              run
            </Th>
            <Th col="status" sort={sort} onClick={clickHeader} className="text-left px-3 w-[110px]">
              status
            </Th>
            {visibleParams.map((p) => (
              <Th
                key={p}
                col={`p:${p}`}
                sort={sort}
                onClick={clickHeader}
                onCopy={() => headerCopy.copy(p)}
                copyText={p}
                copyHint="copy name"
                copied={headerCopy.lastCopied === p}
                className="text-right px-3 mono text-[11px] uppercase tracking-wider"
                title={paramDescriptions[p] ? `${p} — ${paramDescriptions[p]}` : p}
              >
                {p}
              </Th>
            ))}
            {visibleScalars.map((o) => (
              <Th
                key={o.id}
                col={`o:${o.name}`}
                sort={sort}
                onClick={clickHeader}
                onCopy={() => headerCopy.copy(o.uuid)}
                copyText={o.uuid}
                copyHint="copy uuid"
                copied={headerCopy.lastCopied === o.uuid}
                className="text-right px-3 mono text-[11px] uppercase tracking-wider"
                title={obsTooltip(o)}
              >
                {o.name}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody className={cn("mono text-[12.5px] tabular", py)}>
          {sorted.length === 0 ? (
            <tr>
              <td colSpan={colCount} className="text-center py-12 text-ink-fade italic">
                no runs yet — invoke{" "}
                <span className="not-italic">sweep.run()</span> to populate
              </td>
            </tr>
          ) : (
            <>
              {padTop > 0 && (
                <tr style={{ height: padTop }}>
                  <td colSpan={colCount} aria-hidden />
                </tr>
              )}
              {items.map((vi) => {
                const r = sorted[vi.index];
                return (
                  <RunRow
                    key={r.id}
                    run={r}
                    paramKeys={visibleParams}
                    scalarObs={visibleScalars}
                    ranges={ranges}
                    py={py}
                    navSearch={runNavSearch}
                    selected={selectedRunUuids.has(r.uuid)}
                    focused={r.uuid === focusedUuid}
                  />
                );
              })}
              {padBottom > 0 && (
                <tr style={{ height: padBottom }}>
                  <td colSpan={colCount} aria-hidden />
                </tr>
              )}
            </>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** One row of the runs table. Owns its own click + right-click affordances:
 *  primary click navigates to /runs/$uuid (cmd / ctrl opens in new tab); the
 *  context menu offers the same plus copy-uuid + a direct lineage link. */
function RunRow({
  run,
  paramKeys,
  scalarObs,
  ranges,
  py,
  navSearch,
  selected,
  focused,
}: {
  run: RunRow;
  paramKeys: string[];
  scalarObs: Observable[];
  ranges: Record<string, { min: number; max: number }>;
  py: string;
  navSearch: Record<string, unknown>;
  selected?: boolean;
  focused?: boolean;
}) {
  const navigate = useNavigate();
  // Same nav params as in-app clicks, but rendered as a query string for the
  // raw new-tab URL (openInNewTab takes a plain string, not a Link object).
  const navQs = (() => {
    const p = new URLSearchParams();
    if (navSearch.sortBy)   p.set("sortBy", String(navSearch.sortBy));
    if (navSearch.sortDesc) p.set("sortDesc", "1");
    if (navSearch.filter)   p.set("filter", String(navSearch.filter));
    const s = p.toString();
    return s ? `?${s}` : "";
  })();
  const ctx = useContextMenu([
    {
      label: "Open run",
      icon: "↵",
      onSelect: () =>
        navigate({
          to: "/runs/$runUuid",
          params: { runUuid: run.uuid },
          search: navSearch as never,
        }),
    },
    {
      label: "Open in new tab",
      icon: "↗",
      onSelect: () => openInNewTab(`/runs/${run.uuid}${navQs}`),
      shortcut: "⌘-click",
    },
    { type: "separator" },
    {
      label: "Copy UUID",
      icon: "⎘",
      onSelect: () => copyToClipboard(run.uuid),
    },
  ]);

  const onRowClick = (e: React.MouseEvent) => {
    const target = e.target as HTMLElement;
    if (target.closest("a, button")) return;
    if (e.metaKey || e.ctrlKey) {
      openInNewTab(`/runs/${run.uuid}${navQs}`);
    } else {
      navigate({
        to: "/runs/$runUuid",
        params: { runUuid: run.uuid },
        search: navSearch as never,
      });
    }
  };

  return (
    <>
      <tr
        onClick={onRowClick}
        {...ctx.triggerProps}
        className={cn(
          "border-b border-rule cursor-pointer",
          "hover:bg-paper-2/60 transition-colors",
          run.is_stale && "bg-accent-tint/30",
          selected && "ring-1 ring-accent ring-inset bg-accent-tint/50",
          // Keyboard-focused row gets a stronger tint than hover — distinct
          // from selected (multi-select, which adds the accent ring).
          focused && "bg-paper-2",
        )}
      >
        <td className="px-3 text-center text-ink-fade">
          {run.bookmarked ? (
            <span className="text-accent">★</span>
          ) : (
            <span className="opacity-40">·</span>
          )}
        </td>
        <td className={cn("pl-3 pr-6", py)}>
          <Link
            to="/runs/$runUuid"
            params={{ runUuid: run.uuid }}
            search={navSearch as never}
            className={cn(
              "text-ink hover:text-accent transition-colors break-all",
              py === "py-px" ? "line-clamp-1" : "line-clamp-2",
            )}
            title={run.uuid}
          >
            {run.uuid}
          </Link>
        </td>
        <td className={cn("px-3", py)}>
          <StatusDot status={run.status} />
        </td>
        {paramKeys.map((p) => (
          <ValueCell
            key={p}
            value={run.parameters[p]}
            range={ranges[`p:${p}`]}
            py={py}
          />
        ))}
        {scalarObs.map((o) => (
          <ValueCell
            key={o.id}
            value={run.scalars[o.name]}
            range={ranges[`o:${o.name}`]}
            py={py}
          />
        ))}
      </tr>
      {ctx.menu}
    </>
  );
}

/** Numeric cell with a very faint neutral background bar showing where the
 *  value sits in the column's [min, max]. Anchored at the right edge to match
 *  right-aligned numbers. Color uses the ink token at low opacity rather than
 *  the rust accent — bars are data overlay, not a status signal. */
function ValueCell({
  value,
  range,
  py = "py-1.5",
}: {
  value: unknown;
  range: { min: number; max: number } | undefined;
  py?: string;
}) {
  const missing = value === undefined || value === null || value === "";
  const numeric = typeof value === "number" && Number.isFinite(value);
  const showBar = numeric && range && range.max > range.min;
  let pct = 0;
  if (showBar) {
    pct = (value - range.min) / (range.max - range.min);
  }
  return (
    <td
      className={cn(
        "relative px-3 text-right",
        py,
        missing ? "text-ink-fade/50" : "text-ink",
      )}
    >
      {showBar && pct > 0 && (
        // Outer span is the bar's playfield — inset from the cell edges on
        // both axes so adjacent columns don't bleed into one another. Inner
        // span is the actual fill, right-anchored with dynamic width.
        <span
          aria-hidden
          className="absolute inset-y-[3px] left-[3px] right-[3px] pointer-events-none"
        >
          <span
            className="absolute inset-y-0 right-0 block"
            style={{
              width: `${pct * 100}%`,
              background: "hsl(var(--ink) / 0.06)",
            }}
          />
        </span>
      )}
      <span className="relative">
        {missing ? "—" : fmtNumber(value)}
      </span>
    </td>
  );
}

function Th({
  col,
  sort,
  onClick,
  onCopy,
  copyText,
  copyHint,
  copied,
  className,
  title,
  children,
}: {
  col: string;
  sort: SortState;
  onClick: (col: string) => void;
  onCopy?: () => void;
  copyText?: string;
  copyHint?: string;
  copied?: boolean;
  className?: string;
  title?: string;
  children: React.ReactNode;
}) {
  const active = sort.col === col && sort.dir !== null;
  const indicator =
    sort.col === col
      ? sort.dir === "asc"
        ? "↑"
        : sort.dir === "desc"
          ? "↓"
          : ""
      : "";
  return (
    <th
      onClick={() => onClick(col)}
      title={title}
      className={cn(
        "py-2 font-medium text-[10.5px] text-ink-soft cursor-pointer select-none group/th",
        "hover:text-ink transition-colors",
        active && "text-ink",
        className,
      )}
    >
      <span className="inline-flex items-center gap-1">
        {children}
        {indicator && <span className="text-accent">{indicator}</span>}
        {onCopy && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onCopy();
            }}
            title={copyHint ? `${copyHint}${copyText ? `: ${copyText}` : ""}` : "copy"}
            aria-label={copyHint ?? "copy"}
            className={cn(
              "ml-0.5 leading-none transition-opacity",
              // The button reserves its space when copied so the column doesn't
              // shift when the feedback flashes; otherwise it's hover-only.
              copied
                ? "text-positive opacity-100"
                : "text-ink-fade opacity-0 group-hover/th:opacity-100 hover:text-accent",
            )}
          >
            {copied ? (
              <span className="text-[11px]">✓</span>
            ) : (
              <svg
                width="11"
                height="11"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.4"
                aria-hidden
                style={{ verticalAlign: "middle" }}
              >
                <rect x="5" y="2.5" width="6" height="2" rx="0.5" />
                <path d="M5 3.5H3.75A1.25 1.25 0 0 0 2.5 4.75V13a1.5 1.5 0 0 0 1.5 1.5h8A1.5 1.5 0 0 0 13.5 13V4.75a1.25 1.25 0 0 0-1.25-1.25H11" />
              </svg>
            )}
          </button>
        )}
      </span>
    </th>
  );
}

function colValue(r: RunRow, col: string): number | string | null | undefined {
  if (col === "id") return r.id;
  if (col === "uuid") return r.uuid;
  if (col === "status") return r.status;
  if (col === "bookmarked") return r.bookmarked ? 1 : 0;
  if (col.startsWith("p:")) return r.parameters[col.slice(2)] as number | string | null;
  if (col.startsWith("o:")) return r.scalars[col.slice(2)] ?? null;
  return null;
}
