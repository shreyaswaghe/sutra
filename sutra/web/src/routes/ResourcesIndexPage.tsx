import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type ResourceListRow } from "@/lib/api";
import { useCatalogueSummary } from "@/lib/queries";
import { cn } from "@/lib/utils";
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

/** Catalogue-wide resource browser. Filter chips for sweep / study / type;
 *  text query matches name or type substring. State lives in the URL so
 *  filtered views are bookmarkable + shareable. */
export function ResourcesIndexPage() {
  const search = useSearch({ from: "/resources" });
  const navigate = useNavigate({ from: "/resources" });
  const summary = useCatalogueSummary();

  const filter = {
    sweepUuid: search.sweep ?? null,
    studyUuid: search.study ?? null,
    resourceType: search.type ?? null,
    q: search.q ?? null,
  };

  const { data, isLoading, error } = useQuery({
    queryKey: [
      "resources",
      filter.sweepUuid,
      filter.studyUuid,
      filter.resourceType,
      filter.q,
    ] as const,
    queryFn: () => api.resources(filter),
  });

  const update = (patch: Partial<typeof search>) => {
    navigate({ search: (prev) => ({ ...prev, ...patch }), replace: true, resetScroll: false });
  };

  // Sweep / study are bidirectionally constrained. Picking a sweep that the
  // current study doesn't contain (or vice versa) clears the other slot so
  // the resulting URL is consistent rather than silently empty.
  const onChangeSweep = (next: string | null) => {
    const studyIncludesIt =
      filter.studyUuid && next
        ? (studyToSweeps[filter.studyUuid] ?? []).includes(next)
        : true;
    update({
      sweep: next ?? undefined,
      study: studyIncludesIt ? filter.studyUuid ?? undefined : undefined,
    });
  };
  const onChangeStudy = (next: string | null) => {
    const sweepIsInIt =
      filter.sweepUuid && next
        ? (sweepToStudies[filter.sweepUuid] ?? []).includes(next)
        : true;
    update({
      study: next ?? undefined,
      sweep: sweepIsInIt ? filter.sweepUuid ?? undefined : undefined,
    });
  };

  // Build the chip lists once we have data — every type / sweep that's
  // actually represented shows up, sorted by count.
  const typeBuckets = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of data ?? []) {
      m.set(r.resource.resource_type, (m.get(r.resource.resource_type) ?? 0) + 1);
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [data]);

  // Sweep ↔ study membership maps. Both directions are useful so the two
  // selects constrain each other — picking one filters the other's option
  // list, and an inconsistent prior pick is cleared rather than producing
  // an empty result silently.
  const allSweeps = summary.data?.sweeps ?? [];
  const allStudies = summary.data?.studies ?? [];
  const sweepStudiesById = summary.data?.sweep_studies ?? {};
  const { sweepToStudies, studyToSweeps } = useMemo(() => {
    const s2st: Record<string, string[]> = {}; // sweep uuid → study uuids
    const st2s: Record<string, string[]> = {}; // study uuid → sweep uuids
    for (const sweep of allSweeps) {
      const studyUuids = sweepStudiesById[sweep.id] ?? [];
      s2st[sweep.uuid] = studyUuids;
      for (const su of studyUuids) {
        (st2s[su] ??= []).push(sweep.uuid);
      }
    }
    return { sweepToStudies: s2st, studyToSweeps: st2s };
  }, [allSweeps, sweepStudiesById]);

  const sweepOptions = filter.studyUuid
    ? allSweeps.filter((s) =>
        (studyToSweeps[filter.studyUuid as string] ?? []).includes(s.uuid),
      )
    : allSweeps;
  const studyOptions = filter.sweepUuid
    ? allStudies.filter((s) =>
        (sweepToStudies[filter.sweepUuid as string] ?? []).includes(s.uuid),
      )
    : allStudies;

  // Table controls: density + column visibility, both URL-driven.
  const density = (search.density ?? "compact") as TableDensity;
  const hidden = useMemo(() => new Set(search.hide ?? []), [search.hide]);
  const setDensity = (d: TableDensity) =>
    update({ density: d === "compact" ? undefined : d });
  const toggleCol = (key: string) => {
    const next = new Set(hidden);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    update({ hide: next.size ? Array.from(next) : undefined });
  };
  const showAll = () => update({ hide: undefined });
  const hideAll = (keys: string[]) => {
    const next = new Set([...hidden, ...keys]);
    update({ hide: next.size ? Array.from(next) : undefined });
  };
  const colDefs = [
    { key: "type", label: "type" },
    { key: "size", label: "size" },
    { key: "sweep", label: "sweep" },
    { key: "run", label: "producing run" },
    { key: "created", label: "created" },
    { key: "download", label: "download link" },
  ];

  return (
    <div className="space-y-6">
      <Masthead nResources={data?.length ?? null} />
      <FilterBar
        sweepUuid={filter.sweepUuid}
        studyUuid={filter.studyUuid}
        resourceType={filter.resourceType}
        q={filter.q ?? ""}
        sweeps={sweepOptions}
        studies={studyOptions}
        typeBuckets={typeBuckets}
        onChangeSweep={onChangeSweep}
        onChangeStudy={onChangeStudy}
        onChangeType={(v) => update({ type: v ?? undefined })}
        onChangeQ={(v) => update({ q: v ? v : undefined })}
      />
      <TableControls
        density={density}
        onChangeDensity={setDensity}
        cols={colDefs}
        hidden={hidden}
        onToggleColumn={toggleCol}
        onShowAll={showAll}
        onHideAll={hideAll}
      />
      {isLoading && (
        <div className="eyebrow text-ink-fade py-12">loading resources…</div>
      )}
      {error && (
        <div className="border border-rule p-6 mono text-sm text-ink">
          Could not load /api/resources.
        </div>
      )}
      {data && data.length === 0 && (
        <div className="border border-rule p-6 text-[13px] text-ink-fade italic">
          No resources match these filters.
        </div>
      )}
      {data && data.length > 0 && (
        <ResourceTable rows={data} density={density} hidden={hidden} />
      )}
    </div>
  );
}

// ─── Masthead ────────────────────────────────────────────────────────────────

function Masthead({ nResources }: { nResources: number | null }) {
  return (
    <section className="flex items-baseline gap-x-6 gap-y-2 flex-wrap pb-3 border-b border-rule">
      <div className="flex items-baseline gap-3 mr-auto">
        <span className="eyebrow">catalogue</span>
        <h1 className="serif text-[1.4rem] tracking-tight font-semibold text-ink leading-none">
          Resources
        </h1>
        <span className="text-[13px] text-ink-soft italic">
          · meshes, solver outputs, captured stdout, image observable backings
        </span>
      </div>
      <span className="mono text-[12px] text-ink-fade tabular leading-none">
        <span className="uppercase tracking-wider mr-1.5">total</span>
        <span className="text-ink font-medium">{nResources ?? "…"}</span>
      </span>
    </section>
  );
}

// ─── Filter bar ──────────────────────────────────────────────────────────────

function FilterBar({
  sweepUuid,
  studyUuid,
  resourceType,
  q,
  sweeps,
  studies,
  typeBuckets,
  onChangeSweep,
  onChangeStudy,
  onChangeType,
  onChangeQ,
}: {
  sweepUuid: string | null;
  studyUuid: string | null;
  resourceType: string | null;
  q: string;
  sweeps: { uuid: string; name: string }[];
  studies: { uuid: string; name: string }[];
  typeBuckets: [string, number][];
  onChangeSweep: (v: string | null) => void;
  onChangeStudy: (v: string | null) => void;
  onChangeType: (v: string | null) => void;
  onChangeQ: (v: string) => void;
}) {
  return (
    <section className="flex flex-col gap-2.5">
      {/* Row 1: scope selects (sweep / study) + search */}
      <div className="flex items-center gap-3 flex-wrap">
        <ScopeSelect
          label="sweep"
          value={sweepUuid}
          options={sweeps.map((s) => ({ value: s.uuid, label: s.name }))}
          onChange={onChangeSweep}
        />
        <ScopeSelect
          label="study"
          value={studyUuid}
          options={studies.map((s) => ({ value: s.uuid, label: s.name }))}
          onChange={onChangeStudy}
        />
        <div className="flex-1 min-w-[180px] max-w-md">
          <label className="flex items-center border border-rule h-7 px-2 mono text-[11px] focus-within:border-accent transition-colors">
            <span className="text-ink-fade mr-2">/</span>
            <input
              value={q}
              onChange={(e) => onChangeQ(e.target.value)}
              placeholder="search by name or type"
              spellCheck={false}
              className="bg-transparent outline-none flex-1 placeholder:text-ink-fade text-ink"
            />
            {q && (
              <button
                type="button"
                onClick={() => onChangeQ("")}
                className="ml-2 text-ink-fade hover:text-ink"
                aria-label="clear search"
              >
                ×
              </button>
            )}
          </label>
        </div>
      </div>
      {/* Row 2: type chips */}
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="mono text-[10px] uppercase tracking-wider text-ink-fade mr-1">
          type
        </span>
        <TypeChip
          active={resourceType === null}
          label="all"
          count={null}
          onClick={() => onChangeType(null)}
        />
        {typeBuckets.map(([t, n]) => (
          <TypeChip
            key={t}
            active={resourceType === t}
            label={t}
            count={n}
            onClick={() => onChangeType(t)}
          />
        ))}
      </div>
    </section>
  );
}

function ScopeSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string | null;
  options: { value: string; label: string }[];
  onChange: (v: string | null) => void;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 mono text-[11px]">
      <span className="text-ink-fade uppercase tracking-wider">{label}</span>
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
        className="bg-paper border border-rule px-1.5 py-0.5 text-ink hover:border-ink-soft focus:border-accent outline-none tabular leading-none"
      >
        <option value="">all</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function TypeChip({
  active,
  label,
  count,
  onClick,
}: {
  active: boolean;
  label: string;
  count: number | null;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "mono text-[10.5px] tabular px-1.5 py-0.5 border leading-none transition-colors",
        active
          ? "bg-paper-2 text-ink border-ink-soft"
          : "border-rule text-ink-fade hover:text-ink hover:border-ink-soft",
      )}
    >
      {label}
      {count !== null && (
        <span className="ml-1 text-ink-fade">·{count}</span>
      )}
    </button>
  );
}

// ─── Table ───────────────────────────────────────────────────────────────────

function ResourceTable({
  rows,
  density,
  hidden,
}: {
  rows: ResourceListRow[];
  density: TableDensity;
  hidden: Set<string>;
}) {
  return (
    <div className="border border-rule overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-rule bg-paper-2/50">
            <Th>name</Th>
            {!hidden.has("type") && <Th>type</Th>}
            {!hidden.has("size") && <Th align="right">size</Th>}
            {!hidden.has("sweep") && <Th>sweep</Th>}
            {!hidden.has("run") && <Th>producing run</Th>}
            {!hidden.has("created") && <Th align="right">created</Th>}
            {!hidden.has("download") && <Th />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <ResourceRow
              key={row.resource.uuid}
              row={row}
              density={density}
              hidden={hidden}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ResourceRow({
  row,
  density,
  hidden,
}: {
  row: ResourceListRow;
  density: TableDensity;
  hidden: Set<string>;
}) {
  const { resource, run, sweep } = row;
  const py = TABLE_DENSITY_PY[density];
  const ctx = useContextMenu([
    {
      label: "Open resource",
      icon: "↵",
      onSelect: () => window.location.assign(`/resources/${resource.uuid}`),
    },
    {
      label: "Open in new tab",
      icon: "↗",
      onSelect: () => openInNewTab(`/resources/${resource.uuid}`),
    },
    { type: "separator" },
    {
      label: "Download bytes",
      icon: "⤓",
      onSelect: () =>
        openInNewTab(`/api/resources/${resource.uuid}/download`),
    },
    {
      label: "Open inline",
      icon: "↗",
      onSelect: () =>
        openInNewTab(`/api/resources/${resource.uuid}/download?inline=true`),
    },
    ...(run
      ? ([
          { type: "separator" } as const,
          {
            label: "Open producing run",
            icon: "↵",
            onSelect: () => window.location.assign(`/runs/${run.uuid}`),
          },
        ])
      : []),
    ...(sweep
      ? ([
          {
            label: "Open sweep",
            icon: "↵",
            onSelect: () => window.location.assign(`/sweeps/${sweep.uuid}`),
          },
        ])
      : []),
    { type: "separator" },
    {
      label: "Copy UUID",
      icon: "⎘",
      onSelect: () => copyToClipboard(resource.uuid),
    },
    ...((resource as { path?: string | null }).path
      ? ([
          {
            label: "Copy filesystem path",
            icon: "⎘",
            onSelect: () =>
              copyToClipboard((resource as { path?: string }).path!),
          },
        ])
      : []),
  ]);

  return (
    <>
      <tr
        {...ctx.triggerProps}
        className="border-b border-rule last:border-b-0 hover:bg-paper-2/60"
      >
        <Td py={py}>
          <Link
            to="/resources/$resourceUuid"
            params={{ resourceUuid: resource.uuid }}
            className="text-ink hover:text-accent transition-colors mono text-[12px]"
            title={resource.uuid}
          >
            {resource.name}
          </Link>
        </Td>
        {!hidden.has("type") && (
          <Td py={py}>
            <span className="mono text-[11.5px] text-ink-soft">
              {resource.resource_type}
            </span>
          </Td>
        )}
        {!hidden.has("size") && (
          <Td align="right" mono py={py}>
            {fmtBytes(resource.file_size)}
          </Td>
        )}
        {!hidden.has("sweep") && (
          <Td py={py}>
            {sweep ? (
              <Link
                to="/sweeps/$sweepUuid"
                params={{ sweepUuid: sweep.uuid }}
                className="text-ink hover:text-accent transition-colors text-[12px]"
              >
                {sweep.name}
              </Link>
            ) : (
              <span className="text-ink-fade italic">—</span>
            )}
          </Td>
        )}
        {!hidden.has("run") && (
          <Td py={py}>
            {run ? (
              <Link
                to="/runs/$runUuid"
                params={{ runUuid: run.uuid }}
                className="mono text-[11.5px] text-ink hover:text-accent transition-colors"
                title={run.uuid}
              >
                {fmtRunParams(run.parameters)}
              </Link>
            ) : (
              <span className="text-ink-fade italic">—</span>
            )}
          </Td>
        )}
        {!hidden.has("created") && (
          <Td align="right" mono py={py}>
            {fmtRelativeDate(resource.created_at)}
          </Td>
        )}
        {!hidden.has("download") && (
          <Td py={py}>
            <a
              href={`/api/resources/${resource.uuid}/download`}
              className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
              download
            >
              download
            </a>
          </Td>
        )}
      </tr>
      {ctx.menu}
    </>
  );
}

function Th({
  children,
  align,
}: {
  children?: React.ReactNode;
  align?: "right";
}) {
  return (
    <th
      className={cn(
        "px-3 py-1.5 eyebrow text-ink-soft",
        align === "right" ? "text-right" : "text-left",
      )}
    >
      {children}
    </th>
  );
}

function Td({
  children,
  align,
  mono,
  py = "py-1.5",
}: {
  children: React.ReactNode;
  align?: "right";
  mono?: boolean;
  py?: string;
}) {
  return (
    <td
      className={cn(
        "px-3",
        py,
        align === "right" ? "text-right" : "text-left",
        mono && "mono text-[11.5px] tabular text-ink-soft",
      )}
    >
      {children}
    </td>
  );
}

// ─── Formatting ─────────────────────────────────────────────────────────────

function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function fmtRunParams(p: Record<string, unknown>): string {
  const entries = Object.entries(p ?? {}).slice(0, 3);
  if (entries.length === 0) return "(no params)";
  return entries.map(([k, v]) => `${k}=${v}`).join(" · ");
}

function fmtRelativeDate(iso: string): string {
  // Compact date-only — research catalogue users care about provenance, not
  // sub-day granularity, when scanning a table this wide.
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "2-digit",
  });
}
