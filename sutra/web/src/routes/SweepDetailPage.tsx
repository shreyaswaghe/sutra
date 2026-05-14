import { Link, useParams } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { useSweepDetail } from "@/lib/queries";
import { StatusBar } from "@/components/StatusBar";
import { StatusDot } from "@/components/StatusDot";
import type { Observable, RunRow } from "@/lib/api";
import { cn } from "@/lib/utils";
import { fmtNumber } from "@/lib/notation";

export function SweepDetailPage() {
  const { sweepId } = useParams({ from: "/sweeps/$sweepId" });
  const id = Number(sweepId);
  const { data, isLoading, error } = useSweepDetail(id);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading sweep…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load sweep {sweepId}.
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
      />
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
          <span className="mono text-[11px] text-ink-fade tabular truncate" title={sweepUuid}>
            {sweepUuid}
          </span>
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
                <span className="text-ink">{p}</span>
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
                  <span key={o.id} title={o.dtype}>
                    <span className="text-ink">{o.name}</span>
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

function RunsTable({
  runs,
  paramKeys,
  scalarObs,
  nonScalarObs,
}: {
  runs: RunRow[];
  paramKeys: string[];
  scalarObs: Observable[];
  nonScalarObs: Observable[];
}) {
  const [sort, setSort] = useState<SortState>({ col: "id", dir: "asc" });

  const sorted = useMemo(() => {
    const rows = [...runs];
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
  }, [runs, sort]);

  function clickHeader(col: string) {
    setSort((cur) => {
      if (cur.col !== col) return { col, dir: "asc" };
      if (cur.dir === "asc") return { col, dir: "desc" };
      return { col: "id", dir: "asc" };
    });
  }

  return (
    <section>
      <div className="flex items-baseline gap-3 mb-3">
        <h2 className="serif text-[1.2rem] font-semibold text-ink">Runs</h2>
        <span className="mono text-[11px] text-ink-fade tabular">[{runs.length}]</span>
        {nonScalarObs.length > 0 && (
          <span className="ml-auto eyebrow text-ink-fade">
            {nonScalarObs.length} non-scalar observable
            {nonScalarObs.length === 1 ? "" : "s"} — open a run to view
          </span>
        )}
      </div>

      <div className="overflow-x-auto border-y border-rule">
        <table className="w-full border-collapse">
          <thead>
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
              {paramKeys.map((p) => (
                <Th
                  key={p}
                  col={`p:${p}`}
                  sort={sort}
                  onClick={clickHeader}
                  className="text-right px-3 mono text-[11px] uppercase tracking-wider"
                >
                  {p}
                </Th>
              ))}
              {scalarObs.map((o) => (
                <Th
                  key={o.id}
                  col={`o:${o.name}`}
                  sort={sort}
                  onClick={clickHeader}
                  className="text-right px-3 mono text-[11px] uppercase tracking-wider"
                  title={o.unit ? `${o.name} (${o.unit})` : o.name}
                >
                  {o.name}
                </Th>
              ))}
            </tr>
          </thead>
          <tbody className="mono text-[12.5px] tabular">
            {sorted.length === 0 && (
              <tr>
                <td
                  colSpan={3 + paramKeys.length + scalarObs.length}
                  className="text-center py-12 text-ink-fade italic"
                >
                  no runs yet — invoke{" "}
                  <span className="not-italic">sweep.run()</span> to populate
                </td>
              </tr>
            )}
            {sorted.map((r) => (
              <tr
                key={r.id}
                className={cn(
                  "border-b border-rule",
                  "hover:bg-paper-2/60 transition-colors",
                  r.is_stale && "bg-accent-tint/30",
                )}
              >
                <td className="px-3 text-center text-ink-fade">
                  {r.bookmarked ? (
                    <span className="text-accent">★</span>
                  ) : (
                    <span className="opacity-40">·</span>
                  )}
                </td>
                <td className="pl-3 pr-6 py-1.5">
                  <Link
                    to="/runs/$runId"
                    params={{ runId: String(r.id) }}
                    className="text-ink hover:text-accent transition-colors"
                    title={r.uuid}
                  >
                    {r.uuid.slice(0, 16)}…
                  </Link>
                </td>
                <td className="px-3 py-1.5">
                  <StatusDot status={r.status} />
                </td>
                {paramKeys.map((p) => (
                  <td key={p} className="px-3 text-right text-ink">
                    {fmtNumber(r.parameters[p])}
                  </td>
                ))}
                {scalarObs.map((o) => (
                  <td
                    key={o.id}
                    className={cn(
                      "px-3 text-right",
                      r.scalars[o.name] === undefined
                        ? "text-ink-fade/50"
                        : "text-ink",
                    )}
                  >
                    {fmtNumber(r.scalars[o.name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Th({
  col,
  sort,
  onClick,
  className,
  title,
  children,
}: {
  col: string;
  sort: SortState;
  onClick: (col: string) => void;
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
        "py-2 font-medium text-[10.5px] text-ink-soft cursor-pointer select-none",
        "hover:text-ink transition-colors",
        active && "text-ink",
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

function colValue(r: RunRow, col: string): number | string | null | undefined {
  if (col === "id") return r.id;
  if (col === "uuid") return r.uuid;
  if (col === "status") return r.status;
  if (col === "bookmarked") return r.bookmarked ? 1 : 0;
  if (col.startsWith("p:")) return r.parameters[col.slice(2)] as number | string | null;
  if (col.startsWith("o:")) return r.scalars[col.slice(2)] ?? null;
  return null;
}
