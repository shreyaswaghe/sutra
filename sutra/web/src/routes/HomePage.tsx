import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useMemo } from "react";
import { useCatalogueSummary } from "@/lib/queries";
import { useContextMenu } from "@/components/ContextMenu";
import { sweepMenuItems } from "@/components/ArtifactLink";
import {
  TABLE_DENSITY_PY,
  TableControls,
  type TableDensity,
} from "@/components/TableControls";
import { StatusBar } from "@/components/StatusBar";
import { ActivitySpark } from "@/components/ActivitySpark";
import type { CatalogueSummary } from "@/lib/api";
import { cn } from "@/lib/utils";
import {
  HOME_DEFAULTS,
  type HomeFilter as FilterKind,
  type HomeSortCol as SortCol,
  type HomeSortDir,
  type HomeView as ViewMode,
} from "@/router";

type SweepInfo = CatalogueSummary["sweeps"][number];
type StudyInfo  = CatalogueSummary["studies"][number];

// Local SortDir keeps the null option that means "unsorted" — the URL
// schema can't represent null without bloating the type, so internally
// we map null→default and default→omit-from-URL.
type SortDir = HomeSortDir | null;

/** All home-page view state, lifted from useSticky into the URL. Sweep
 *  filter / study scope / view mode / sort are now shareable. */
function useHomeSearchState() {
  const search = useSearch({ from: "/" });
  const navigate = useNavigate({ from: "/" });
  // Reading: URL → component value, with defaults applied centrally.
  const view = (search.view ?? HOME_DEFAULTS.view) as ViewMode;
  const filter = (search.filter ?? HOME_DEFAULTS.filter) as FilterKind;
  const studyFilter = search.study ?? null;
  const q = search.q ?? "";
  const sortCol = (search.sortCol ?? HOME_DEFAULTS.sortCol) as SortCol;
  const sortDir = (search.sortDir ?? HOME_DEFAULTS.sortDir) as HomeSortDir;
  // Writing: omit keys that equal the default so the URL stays clean.
  const setUrl = (patch: Partial<{
    q: string | undefined;
    filter: FilterKind | undefined;
    view: ViewMode | undefined;
    sortCol: SortCol | undefined;
    sortDir: HomeSortDir | undefined;
    study: string | null | undefined;
    density: "compact" | "dense" | undefined;
    hide: string[] | undefined;
  }>) => {
    navigate({ search: (prev) => ({ ...prev, ...patch }), replace: true, resetScroll: false });
  };
  const density = (search.density ?? "compact") as "compact" | "dense";
  const hidden = new Set(search.hide ?? []);
  return {
    search: q,
    filter,
    studyFilter,
    view,
    sort: { col: sortCol, dir: sortDir as SortDir },
    density,
    hidden,
    setDensity: (d: "compact" | "dense") =>
      setUrl({ density: d === "compact" ? undefined : d }),
    toggleCol: (key: string) => {
      const next = new Set(hidden);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      setUrl({ hide: next.size ? Array.from(next) : undefined });
    },
    showAll: () => setUrl({ hide: undefined }),
    hideAll: (keys: string[]) => {
      const next = new Set([...hidden, ...keys]);
      setUrl({ hide: next.size ? Array.from(next) : undefined });
    },
    setSearch: (v: string) => setUrl({ q: v ? v : undefined }),
    setFilter: (v: FilterKind) =>
      setUrl({ filter: v === HOME_DEFAULTS.filter ? undefined : v }),
    setStudyFilter: (v: string | null) => setUrl({ study: v ?? undefined }),
    setView: (v: ViewMode) =>
      setUrl({ view: v === HOME_DEFAULTS.view ? undefined : v }),
    setSort: (nextOrFn:
      | { col: SortCol; dir: SortDir }
      | ((cur: { col: SortCol; dir: SortDir }) => { col: SortCol; dir: SortDir })) => {
      const cur = { col: sortCol, dir: sortDir as SortDir };
      const next = typeof nextOrFn === "function" ? nextOrFn(cur) : nextOrFn;
      // Treat null sortDir (= unsorted) as the URL default.
      const dirForUrl: HomeSortDir | undefined =
        next.dir === null
          ? undefined
          : next.dir === HOME_DEFAULTS.sortDir
            ? undefined
            : next.dir;
      const colForUrl: SortCol | undefined =
        next.col === HOME_DEFAULTS.sortCol ? undefined : next.col;
      setUrl({ sortCol: colForUrl, sortDir: dirForUrl });
    },
  };
}

export function HomePage() {
  const { data, isLoading, error } = useCatalogueSummary();
  const {
    search, setSearch,
    filter, setFilter,
    studyFilter, setStudyFilter,
    view, setView,
    sort, setSort,
    density, setDensity,
    hidden, toggleCol, showAll, hideAll,
  } = useHomeSearchState();

  // All hooks must run on every render. Pull data with defaults so the
  // useMemo-based filter/sort hooks below never see undefined.
  const sweeps = data?.sweeps ?? [];
  const studies = data?.studies ?? [];
  const sweep_studies = data?.sweep_studies ?? {};
  const studyByUuid = useMemo<Record<string, StudyInfo>>(
    () => Object.fromEntries(studies.map((s) => [s.uuid, s])),
    [studies],
  );

  const filtered = useMemoFilteredSweeps({
    sweeps,
    sweep_studies,
    studyByUuid,
    search,
    filter,
    studyFilter,
  });
  const sortedSweeps = useMemoSorted(filtered, sort);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading catalogue…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm text-ink">
        Could not load /api/catalogue/summary.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { catalogue, stale } = data;
  const totalRuns = sweeps.reduce((acc, s) => acc + s.n_runs, 0);

  function clickHeader(col: SortCol) {
    setSort((cur) => {
      if (cur.col !== col) return { col, dir: "asc" };
      if (cur.dir === "asc") return { col, dir: "desc" };
      return { col: "name", dir: "asc" };
    });
  }

  return (
    <div className="space-y-5">
      <Masthead
        title={catalogue?.name ?? "—"}
        description={catalogue?.description ?? null}
        nSweeps={sweeps.length}
        nStudies={studies.length}
        nRuns={totalRuns}
        nStale={stale.total}
      />

      <Toolbar
        search={search}
        setSearch={setSearch}
        filter={filter}
        setFilter={setFilter}
        studies={studies}
        studyFilter={studyFilter}
        setStudyFilter={setStudyFilter}
        view={view}
        setView={setView}
        nShown={sortedSweeps.length}
        nTotal={sweeps.length}
        density={density}
        setDensity={setDensity}
        hidden={hidden}
        toggleCol={toggleCol}
        showAll={showAll}
        hideAll={hideAll}
      />

      {sweeps.length === 0 ? (
        <EmptyState />
      ) : view === "flat" ? (
        <SweepTable
          sweeps={sortedSweeps}
          sweepStudies={sweep_studies}
          studyByUuid={studyByUuid}
          sort={sort}
          onSort={clickHeader}
          onStudyClick={(uuid) =>
            setStudyFilter(studyFilter === uuid ? null : uuid)
          }
          density={density}
          hidden={hidden}
        />
      ) : (
        <GroupedSweepTable
          sweeps={sortedSweeps}
          studies={studies}
          sweepStudies={sweep_studies}
          studyByUuid={studyByUuid}
          sort={sort}
          onSort={clickHeader}
          onStudyClick={(uuid) =>
            setStudyFilter(studyFilter === uuid ? null : uuid)
          }
          density={density}
          hidden={hidden}
        />
      )}
    </div>
  );
}

// ─── Masthead (compact info bar) ─────────────────────────────────────────────

function Masthead({
  title,
  description,
  nSweeps,
  nStudies,
  nRuns,
  nStale,
}: {
  title: string;
  description: string | null;
  nSweeps: number;
  nStudies: number;
  nRuns: number;
  nStale: number;
}) {
  return (
    <section className="flex items-baseline gap-x-6 gap-y-2 flex-wrap pb-3 border-b border-rule">
      <div className="flex items-baseline gap-3 mr-auto min-w-0">
        <span className="eyebrow">catalogue</span>
        <h1 className="serif text-[1.4rem] tracking-tight font-semibold text-ink leading-none">
          {title}
        </h1>
        {description && (
          <span className="text-[13px] text-ink-soft leading-snug truncate max-w-[44ch]">
            · {description}
          </span>
        )}
      </div>
      <div className="flex items-baseline gap-x-5 gap-y-1 mono text-[12px] tabular leading-none">
        <InlineStat label="sweeps" value={nSweeps} />
        <InlineStat label="studies" value={nStudies} />
        <InlineStat label="runs" value={nRuns} />
        <InlineStat label="stale" value={nStale} accent={nStale > 0} />
      </div>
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
      <span
        className={"font-medium tabular " + (accent ? "text-accent" : "text-ink")}
      >
        {value}
      </span>
    </span>
  );
}

// ─── Toolbar (search + filter chips) ─────────────────────────────────────────

function Toolbar({
  search,
  setSearch,
  filter,
  setFilter,
  studies,
  studyFilter,
  setStudyFilter,
  view,
  setView,
  nShown,
  nTotal,
  density,
  setDensity,
  hidden,
  toggleCol,
  showAll,
  hideAll,
}: {
  search: string;
  setSearch: (s: string) => void;
  filter: FilterKind;
  setFilter: (f: FilterKind) => void;
  studies: StudyInfo[];
  studyFilter: string | null;
  setStudyFilter: (uuid: string | null) => void;
  view: ViewMode;
  setView: (v: ViewMode) => void;
  nShown: number;
  nTotal: number;
  density: "compact" | "dense";
  setDensity: (d: "compact" | "dense") => void;
  hidden: Set<string>;
  toggleCol: (k: string) => void;
  showAll: () => void;
  hideAll: (keys: string[]) => void;
}) {
  // Fixed column list for the sweeps table — hideable subset only (name
  // stays mandatory; spark is grouped with status).
  const colDefs = [
    { key: "studies", label: "studies" },
    { key: "params", label: "params" },
    { key: "runs", label: "runs" },
    { key: "status", label: "status" },
    { key: "spark", label: "activity sparkline" },
    { key: "stale", label: "stale count" },
  ];
  const activeStudy = studies.find((s) => s.uuid === studyFilter);
  const filterOptions: { value: FilterKind; label: string }[] = [
    { value: "all",        label: "all" },
    { value: "stale",      label: "stale" },
    { value: "running",    label: "running" },
    { value: "failed",     label: "failed" },
    { value: "completed",  label: "completed" },
  ];
  return (
    <div className="flex items-center gap-3 flex-wrap">
      <div className="flex items-center border border-rule h-7 px-2 mono text-[12px] flex-1 max-w-md focus-within:border-accent transition-colors">
        <span className="text-ink-fade mr-2">/</span>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="search sweeps, studies, descriptions…"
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
          >
            {o.label}
          </button>
        ))}
      </div>

      <div className="flex items-stretch border border-rule h-7 mono text-[11px]">
        {(["flat", "grouped"] as const).map((v, i) => (
          <button
            key={v}
            onClick={() => setView(v)}
            className={cn(
              "px-2.5 transition-colors",
              i > 0 && "border-l border-rule",
              view === v
                ? "bg-paper-2 text-ink"
                : "text-ink-fade hover:text-ink",
            )}
            title={v === "grouped" ? "Group sweeps by study" : "Flat sweep list"}
          >
            {v}
          </button>
        ))}
      </div>

      {activeStudy && (
        <button
          onClick={() => setStudyFilter(null)}
          className="inline-flex items-center gap-1 mono text-[11px] uppercase tracking-wider h-7 px-2 bg-accent-tint text-accent border border-accent/40 hover:border-accent transition-colors"
          title="Clear study filter"
        >
          <span>study: {activeStudy.name}</span>
          <span className="ml-0.5">×</span>
        </button>
      )}

      <span className="ml-auto mono text-[11px] text-ink-fade tabular">
        {nShown === nTotal ? `${nTotal}` : `${nShown} / ${nTotal}`}
      </span>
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
  );
}

// ─── Sweep table ─────────────────────────────────────────────────────────────

function SweepTable({
  sweeps,
  sweepStudies,
  studyByUuid,
  sort,
  onSort,
  onStudyClick,
  density,
  hidden,
}: {
  sweeps: SweepInfo[];
  sweepStudies: Record<number, string[]>;
  studyByUuid: Record<string, StudyInfo>;
  sort: { col: SortCol; dir: SortDir };
  onSort: (col: SortCol) => void;
  onStudyClick: (uuid: string) => void;
  density: TableDensity;
  hidden: Set<string>;
}) {
  return (
    <div className="border-y border-rule overflow-x-auto bg-paper">
      <table className="w-full border-collapse">
        <SweepTableHead sort={sort} onSort={onSort} showStudiesCol hidden={hidden} />
        <tbody>
          {sweeps.length === 0 && <EmptyMatchRow colSpan={8} />}
          {sweeps.map((sw) => (
            <SweepTableRow
              key={sw.uuid}
              sweep={sw}
              studies={(sweepStudies[sw.id] ?? [])
                .map((u) => studyByUuid[u])
                .filter(Boolean)}
              onStudyClick={onStudyClick}
              indent={false}
              density={density}
              hidden={hidden}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function GroupedSweepTable({
  sweeps,
  studies,
  sweepStudies,
  sort,
  onSort,
  onStudyClick,
  density,
  hidden,
}: {
  sweeps: SweepInfo[];
  studies: StudyInfo[];
  sweepStudies: Record<number, string[]>;
  studyByUuid: Record<string, StudyInfo>;
  sort: { col: SortCol; dir: SortDir };
  onSort: (col: SortCol) => void;
  onStudyClick: (uuid: string) => void;
  density: TableDensity;
  hidden: Set<string>;
}) {
  // Bucket the visible sweeps by study membership. A sweep in multiple studies
  // appears under each (mirrors the cross-cutting nature of studies).
  const buckets = useMemo(() => {
    const map = new Map<string | null, SweepInfo[]>();
    for (const sw of sweeps) {
      const studyUuids = sweepStudies[sw.id] ?? [];
      if (studyUuids.length === 0) {
        const bucket = map.get(null) ?? [];
        bucket.push(sw);
        map.set(null, bucket);
      } else {
        for (const u of studyUuids) {
          const bucket = map.get(u) ?? [];
          bucket.push(sw);
          map.set(u, bucket);
        }
      }
    }
    return map;
  }, [sweeps, sweepStudies]);

  // Render order: declared study order, then "(no study)" last.
  const sections: Array<{ study: StudyInfo | null; sweeps: SweepInfo[] }> = [];
  for (const st of studies) {
    const list = buckets.get(st.uuid);
    if (list && list.length) sections.push({ study: st, sweeps: list });
  }
  const noStudy = buckets.get(null);
  if (noStudy && noStudy.length) sections.push({ study: null, sweeps: noStudy });

  return (
    <div className="border-y border-rule overflow-x-auto bg-paper">
      <table className="w-full border-collapse">
        <SweepTableHead sort={sort} onSort={onSort} showStudiesCol={false} hidden={hidden} />
        <tbody>
          {sections.length === 0 && <EmptyMatchRow colSpan={7} />}
          {sections.map(({ study, sweeps: bucket }) => {
            const agg = bucket.reduce<Record<string, number>>((acc, sw) => {
              for (const [k, v] of Object.entries(sw.status_counts ?? {})) {
                acc[k] = (acc[k] ?? 0) + (v as number);
              }
              return acc;
            }, {});
            const totalRuns = bucket.reduce((acc, sw) => acc + sw.n_runs, 0);
            return (
              <StudyGroup
                key={study?.uuid ?? "(no study)"}
                study={study}
                sweeps={bucket}
                onStudyClick={onStudyClick}
                aggCounts={agg}
                totalRuns={totalRuns}
                density={density}
                hidden={hidden}
              />
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function StudyGroup({
  study,
  sweeps,
  onStudyClick,
  aggCounts,
  totalRuns,
  density,
  hidden,
}: {
  study: StudyInfo | null;
  sweeps: SweepInfo[];
  onStudyClick: (uuid: string) => void;
  aggCounts: Record<string, number>;
  totalRuns: number;
  density: TableDensity;
  hidden: Set<string>;
}) {
  return (
    <>
      <tr className="bg-paper-2/70 border-y border-rule">
        <td className="px-2 w-7 text-center text-accent">
          {study ? "§" : ""}
        </td>
        <td colSpan={2} className="pl-2 pr-4 py-1.5">
          {study ? (
            <button
              onClick={() => onStudyClick(study.uuid)}
              className="text-left group"
              title={study.description ?? study.name}
            >
              <span className="serif text-[13.5px] font-semibold text-ink group-hover:text-accent transition-colors">
                {study.name}
              </span>
              <span className="mono text-[10.5px] text-ink-fade ml-2 tabular">
                {study.uuid}
              </span>
            </button>
          ) : (
            <span className="serif italic text-[13.5px] text-ink-soft">
              (no study)
            </span>
          )}
        </td>
        <td className="px-3 py-1.5 mono text-[11px] text-ink-fade tabular">
          {sweeps.length} sweep{sweeps.length === 1 ? "" : "s"}
        </td>
        <td className="px-3 py-1.5 mono text-[12px] tabular text-right text-ink font-medium">
          {totalRuns}
        </td>
        <td className="px-3 py-1.5">
          <StatusBar counts={aggCounts} />
        </td>
        <td className="px-3 py-1.5 text-ink-fade">
          <ActivitySpark
            timestamps={sweeps.flatMap((sw) => sw.run_timestamps ?? [])}
          />
        </td>
        <td className="pr-4 pl-3 py-1.5"></td>
      </tr>
      {sweeps.map((sw) => (
        <SweepTableRow
          key={sw.uuid}
          sweep={sw}
          studies={[]}              // hide studies column in grouped mode
          onStudyClick={onStudyClick}
          indent
          showStudiesCol={false}
          density={density}
          hidden={hidden}
        />
      ))}
    </>
  );
}

function SweepTableHead({
  sort,
  onSort,
  showStudiesCol,
  hidden,
}: {
  sort: { col: SortCol; dir: SortDir };
  onSort: (col: SortCol) => void;
  showStudiesCol: boolean;
  hidden: Set<string>;
}) {
  return (
    <thead>
      <tr className="border-b border-rule bg-paper-2/50">
        <th className="w-7 px-2"></th>
        <Th col="name" sort={sort} onClick={onSort} className="text-left pl-2 pr-4">
          sweep
        </Th>
        {showStudiesCol && !hidden.has("studies") && (
          <th className="text-left px-3 py-2 font-medium text-[10.5px] text-ink-soft uppercase tracking-wider">
            studies
          </th>
        )}
        {!hidden.has("params") && (
          <Th col="params" sort={sort} onClick={onSort} className="text-left px-3">
            parameters
          </Th>
        )}
        {!hidden.has("runs") && (
          <Th col="runs" sort={sort} onClick={onSort} className="text-right px-3 w-[80px]">
            runs
          </Th>
        )}
        {!hidden.has("status") && (
          <th className="text-left px-3 py-2 font-medium text-[10.5px] text-ink-soft uppercase tracking-wider w-[200px]">
            status
          </th>
        )}
        {!hidden.has("spark") && (
          <th className="text-left px-3 py-2 font-medium text-[10.5px] text-ink-soft uppercase tracking-wider w-[80px]">
            activity
          </th>
        )}
        {!hidden.has("stale") && (
          <Th col="stale" sort={sort} onClick={onSort} className="text-right pr-4 pl-3 w-[64px]">
            stale
          </Th>
        )}
      </tr>
    </thead>
  );
}

function SweepTableRow({
  sweep,
  studies,
  onStudyClick,
  indent,
  showStudiesCol = true,
  density,
  hidden,
}: {
  sweep: SweepInfo;
  studies: StudyInfo[];
  onStudyClick: (uuid: string) => void;
  indent: boolean;
  showStudiesCol?: boolean;
  density: TableDensity;
  hidden: Set<string>;
}) {
  const staleN = sweep.n_stale ?? 0;
  const ctx = useContextMenu(sweepMenuItems(sweep.uuid));
  const py = TABLE_DENSITY_PY[density];
  return (
    <>
    <tr
      {...ctx.triggerProps}
      className="border-b border-rule hover:bg-paper-2/60 transition-colors group"
    >
      <td className="px-2 text-center text-ink-fade/50">{indent ? "↳" : "·"}</td>
      <td className={cn("pl-2 pr-4", py)}>
        <Link
          to="/sweeps/$sweepUuid"
          params={{ sweepUuid: sweep.uuid }}
          className="block group"
          title={sweep.description || sweep.name}
        >
          <div className="text-[13.5px] text-ink group-hover:text-accent transition-colors leading-tight">
            {sweep.name}
          </div>
          <div className="mono text-[10.5px] text-ink-fade tabular truncate max-w-[26ch]">
            {sweep.uuid}
          </div>
        </Link>
      </td>
      {showStudiesCol && !hidden.has("studies") && (
        <td className={cn("px-3", py)}>
          {studies.length === 0 ? (
            <span className="text-ink-fade/50 mono text-[11px]">—</span>
          ) : (
            <div className="flex flex-wrap gap-1">
              {studies.map((st) => (
                <button
                  key={st.uuid}
                  onClick={(e) => {
                    e.preventDefault();
                    onStudyClick(st.uuid);
                  }}
                  className="mono text-[10px] uppercase tracking-wider border border-rule px-1.5 py-0.5 text-ink-soft hover:border-accent hover:text-accent transition-colors leading-tight"
                  title={`Filter by study: ${st.name}`}
                >
                  {st.name}
                </button>
              ))}
            </div>
          )}
        </td>
      )}
      {!hidden.has("params") && (
        <td className={cn("px-3 mono text-[11.5px] text-ink-soft tabular truncate max-w-[28ch]", py)}>
          {sweep.parameter_keys.length === 0 ? (
            <span className="text-ink-fade italic">—</span>
          ) : (
            sweep.parameter_keys.join(" × ")
          )}
        </td>
      )}
      {!hidden.has("runs") && (
        <td className={cn("px-3 mono text-[12.5px] tabular text-right text-ink font-medium", py)}>
          {sweep.n_runs}
        </td>
      )}
      {!hidden.has("status") && (
        <td className={cn("px-3", py)}>
          <StatusBar counts={sweep.status_counts ?? {}} />
        </td>
      )}
      {!hidden.has("spark") && (
        <td className={cn("px-3 text-ink-soft", py)}>
          <ActivitySpark timestamps={sweep.run_timestamps ?? []} />
        </td>
      )}
      {!hidden.has("stale") && (
        <td className={cn("pr-4 pl-3 mono text-[12px] tabular text-right", py)}>
          {staleN > 0 ? (
            <span className="text-accent font-medium">{staleN}</span>
          ) : (
            <span className="text-ink-fade/50">—</span>
          )}
        </td>
      )}
    </tr>
    {ctx.menu}
    </>
  );
}

function EmptyMatchRow({ colSpan }: { colSpan: number }) {
  return (
    <tr>
      <td
        colSpan={colSpan}
        className="text-center py-12 text-ink-fade italic text-[13px]"
      >
        no sweeps match the current filters
      </td>
    </tr>
  );
}

function Th({
  col,
  sort,
  onClick,
  className,
  children,
}: {
  col: SortCol;
  sort: { col: SortCol; dir: SortDir };
  onClick: (col: SortCol) => void;
  className?: string;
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
      className={cn(
        "py-2 font-medium text-[10.5px] uppercase tracking-wider cursor-pointer select-none",
        "hover:text-ink transition-colors",
        active ? "text-ink" : "text-ink-soft",
        className,
      )}
    >
      <span className="inline-flex items-center gap-1">
        {children}
        {indicator && <span className="text-accent">{indicator}</span>}
      </span>
    </th>
  );
}

// ─── Filter / sort helpers ───────────────────────────────────────────────────

function useMemoFilteredSweeps({
  sweeps,
  sweep_studies,
  studyByUuid,
  search,
  filter,
  studyFilter,
}: {
  sweeps: SweepInfo[];
  sweep_studies: Record<number, string[]>;
  studyByUuid: Record<string, StudyInfo>;
  search: string;
  filter: FilterKind;
  studyFilter: string | null;
}) {
  return useMemo(() => {
    const q = search.trim().toLowerCase();
    return sweeps.filter((sw) => {
      if (q) {
        // Search matches: sweep name, uuid, description,
        // parameter keys, study names + descriptions the sweep belongs to.
        const studyText = (sweep_studies[sw.id] ?? [])
          .map((u) => studyByUuid[u])
          .filter(Boolean)
          .map((st) => `${st.name} ${st.description ?? ""}`)
          .join(" ");
        const hay = [
          sw.name,
          sw.uuid,
          sw.description ?? "",
          sw.parameter_keys.join(" "),
          studyText,
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (studyFilter) {
        const ids = sweep_studies[sw.id] ?? [];
        if (!ids.includes(studyFilter)) return false;
      }
      if (filter !== "all") {
        if (filter === "stale") {
          if ((sw.n_stale ?? 0) === 0) return false;
        } else {
          const counts = sw.status_counts ?? {};
          if ((counts[filter] ?? 0) === 0) return false;
        }
      }
      return true;
    });
  }, [sweeps, sweep_studies, studyByUuid, search, filter, studyFilter]);
}

function useMemoSorted(
  sweeps: SweepInfo[],
  sort: { col: SortCol; dir: SortDir },
) {
  return useMemo(() => {
    const rows = [...sweeps];
    if (sort.dir === null) return rows;
    rows.sort((a, b) => {
      const av = sortValue(a, sort.col);
      const bv = sortValue(b, sort.col);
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
  }, [sweeps, sort]);
}

function sortValue(sw: SweepInfo, col: SortCol): number | string | null {
  switch (col) {
    case "name":   return sw.name;
    case "params": return sw.parameter_keys.join(",");
    case "runs":   return sw.n_runs;
    case "stale":  return 0;
  }
}

// ─── Empty state ─────────────────────────────────────────────────────────────

function EmptyState() {
  return (
    <section className="py-16 text-center border border-rule">
      <div className="eyebrow text-ink-fade mb-2">no sweeps yet</div>
      <p className="text-ink-soft text-[13.5px]">
        Create a sweep via the Python SDK to populate this catalogue.
      </p>
      <pre className="mono text-[12px] text-ink-soft mt-4 inline-block text-left leading-relaxed">
        cat = Catalogue.open(".")
        <br />
        sweep = cat.create_sweep(...)
      </pre>
    </section>
  );
}
