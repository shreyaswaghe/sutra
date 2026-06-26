import { Link, useNavigate as useRouterNavigate, useParams, useSearch } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRunDetail, useLineageWalk } from "@/lib/queries";
import { isTypingTarget } from "@/lib/keyboard";
import { copyToClipboard } from "@/components/ContextMenu";
import { useDialog } from "@/lib/dialog";
import { StatusDot } from "@/components/StatusDot";
import { CopyButton } from "@/components/CopyButton";
import type { ArtifactEdgeRow, ArtifactKind, LineageEdge, Resource, Run, RunNav, RunValue, Study, Sweep } from "@/lib/api";
import { fmtNumber } from "@/lib/notation";
import { cn } from "@/lib/utils";
import { PlotLink, ResourceLink, RunLink, SweepLink } from "@/components/ArtifactLink";
import { ImageLightbox, type LightboxFrame } from "@/components/ImageLightbox";

// Lazy — Plotly is heavy and only matters when the run actually has arrays.
const ArrayCard = lazy(() =>
  import("@/components/ArrayCard").then((m) => ({ default: m.ArrayCard })),
);

export function RunDetailPage() {
  const { runUuid } = useParams({ from: "/runs/$runUuid" });
  const search = useSearch({ from: "/runs/$runUuid" });
  const { data, isLoading, error } = useRunDetail(runUuid, {
    sortBy: search.sortBy,
    sortDesc: search.sortDesc,
    filter: search.filter,
  });
  const navigate = useRouterNavigate({ from: "/runs/$runUuid" });
  const qc       = useQueryClient();
  const dialog   = useDialog();

  // Keyboard navigation between siblings + a few per-run actions.
  // Bookmark routes through the LLM tool endpoint (same canonical surface
  // used by the chat assistant); copy goes to the clipboard.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod) return;
      if (!data) return;
      const nav = data.nav;
      if ((e.key === "j" || e.key === "ArrowRight") && nav?.next_uuid) {
        e.preventDefault();
        navigate({
          to: "/runs/$runUuid",
          params: { runUuid: nav.next_uuid },
          search: search as never,
        });
        return;
      }
      if ((e.key === "k" || e.key === "ArrowLeft") && nav?.prev_uuid) {
        e.preventDefault();
        navigate({
          to: "/runs/$runUuid",
          params: { runUuid: nav.prev_uuid },
          search: search as never,
        });
        return;
      }
      if (e.key === "c") {
        e.preventDefault();
        copyToClipboard(runUuid);
        return;
      }
      if (e.key === "b") {
        e.preventDefault();
        fetch("/api/llm/tool", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ name: "bookmark_run",
                                 args: { run_uuid: runUuid } }),
        }).then(() => qc.invalidateQueries({ queryKey: ["run", runUuid, "detail"] }));
        return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [data, navigate, search, runUuid, qc, dialog]);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading run…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load run {runUuid}.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { run, sweep, studies, values, resources, lineage_up, lineage_down, nav } = data;

  const params = run.parameters ?? {};
  const scalars  = values.filter((v) => v.dtype === "scalar");
  const arrays   = values.filter((v) => ["array_1d", "array_2d", "array_3d"].includes(v.dtype));
  const visuals  = values.filter((v) => ["image", "image_set", "video"].includes(v.dtype));
  const logRes   = resources.filter((r) => r.resource_type === "stdout" || r.resource_type === "stderr");
  const hasProvenance = run.provenance && Object.keys(run.provenance).length > 0;

  const paramRows = Object.entries(params);
  const showTopGrid = paramRows.length > 0 || scalars.length > 0;

  return (
    <div className="space-y-5">
      <Header
        run={run}
        sweep={sweep}
        studies={studies}
        nValues={values.length}
        nResources={resources.length}
        nav={nav}
        navSearch={search as Record<string, unknown>}
      />

      {showTopGrid && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {paramRows.length > 0 && (
            <Section title="Parameters" count={paramRows.length}>
              <KVTable
                rows={paramRows.map(([k, v]) => ({ k, v: fmtNumber(v) }))}
              />
            </Section>
          )}
          {scalars.length > 0 && (
            <Section title="Scalars" count={scalars.length}>
              <ScalarTable scalars={scalars} />
            </Section>
          )}
        </div>
      )}

      {arrays.length > 0 && (
        <Section title="Arrays" count={arrays.length}>
          <Suspense
            fallback={
              <div className="border border-rule h-[120px] flex items-center justify-center text-[12px] text-ink-fade italic">
                loading plot engine…
              </div>
            }
          >
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              {arrays.map((v) => (
                <ArrayCard key={v.value_uuid} runUuid={runUuid} value={v} />
              ))}
            </div>
          </Suspense>
        </Section>
      )}

      {visuals.length > 0 && (
        <Section title="Visuals" count={visuals.length}>
          <VisualsList visuals={visuals} />
        </Section>
      )}

      {resources.length > 0 && (
        <Section title="Resources" count={resources.length}>
          <ResourcesTable resources={resources} />
        </Section>
      )}

      {/* Lineage always renders — observable values produced by this run
          show up as synthetic "produced" rows even when no explicit edge
          was recorded, so the panel is never empty for a completed run. */}
      <Section
        title="Lineage"
        count={lineage_up.length + lineage_down.length + values.length}
      >
        <LineagePanel
          runUuid={runUuid}
          up={lineage_up}
          down={lineage_down}
          values={values}
        />
      </Section>

      {run.notes && (
        <Section title="Notes">
          <p className="text-[13px] text-ink-soft leading-relaxed max-w-3xl whitespace-pre-wrap">
            {run.notes}
          </p>
        </Section>
      )}

      {logRes.length > 0 && (
        <CollapsibleSection
          title="Logs"
          count={logRes.length}
          defaultOpen={false}
        >
          <LogsViewer resources={logRes} />
        </CollapsibleSection>
      )}

      {hasProvenance && (
        <CollapsibleSection
          title="Provenance"
          defaultOpen={false}
        >
          <ProvenancePanel provenance={run.provenance!} />
        </CollapsibleSection>
      )}
    </div>
  );
}

// ─── Header ──────────────────────────────────────────────────────────────────

function Header({
  run,
  sweep,
  studies,
  nValues,
  nResources,
  nav,
  navSearch,
}: {
  run: Run;
  sweep: Sweep;
  studies: Study[];
  nValues: number;
  nResources: number;
  nav: RunNav;
  navSearch: Record<string, unknown>;
}) {
  const dur = duration(run.started_at, run.completed_at);

  return (
    <section className="space-y-1.5 pb-3 border-b border-rule">
      <div className="flex items-baseline gap-2 eyebrow flex-wrap">
        <Link to="/" className="hover:text-accent transition-colors">sweeps</Link>
        <span className="text-ink-fade">/</span>
        <SweepLink
          uuid={sweep.uuid}
          className="hover:text-accent transition-colors"
        >
          {sweep.name}
        </SweepLink>
        <CopyButton
          text={sweep.uuid}
          label="sweep UUID"
          className="mono text-[10px] text-ink-fade/80 hover:text-accent uppercase tracking-wider leading-none normal-case"
        >
          <span className="font-normal normal-case lowercase">{sweep.uuid.slice(0, 12)}…</span>
        </CopyButton>
        <span className="text-ink-fade">/</span>
        <span className="text-ink">run {run.uuid.slice(4, 12)}</span>

        <span className="ml-auto inline-flex items-baseline gap-2 mono text-[10.5px] uppercase tracking-wider normal-case">
          <RunNavWidget nav={nav} navSearch={navSearch} />
        </span>
      </div>

      <div className="flex items-baseline gap-x-5 gap-y-2 flex-wrap">
        <div className="flex items-baseline gap-2.5 min-w-0">
          <h1 className="serif text-[1.5rem] leading-none tracking-tight font-semibold text-ink">
            Run
          </h1>
          <CopyButton
            text={run.uuid}
            label="run UUID"
            className="mono text-[12.5px] text-ink tabular hover:text-accent leading-none"
          >
            <span>{run.uuid}</span>
          </CopyButton>
        </div>
        <StatusDot status={run.status} size={9} />
        {run.is_stale && (
          <span className="inline-flex items-center gap-1.5 px-1.5 py-0.5 mono text-[10.5px] uppercase tracking-wider text-accent bg-accent-tint border border-accent/30 leading-tight">
            <span className="block w-1.5 h-1.5 bg-accent" />
            stale
          </span>
        )}
        {run.bookmarked && (
          <span className="text-accent text-[15px] leading-none" title="bookmarked">★</span>
        )}
        {studies.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {studies.map((s) => (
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
        <div className="ml-auto flex items-baseline gap-x-4 gap-y-1 mono text-[12px] tabular leading-none">
          {run.started_at && (
            <InlineStat label="started" value={fmtRelative(run.started_at)} />
          )}
          {dur && <InlineStat label="duration" value={dur} />}
          <InlineStat label="values" value={String(nValues)} />
          <InlineStat label="resources" value={String(nResources)} />
        </div>
      </div>
    </section>
  );
}

function RunNavWidget({
  nav,
  navSearch,
}: {
  nav: RunNav;
  navSearch: Record<string, unknown>;
}) {
  const navigate = useRouterNavigate();
  // Arrow keys are intentionally NOT co-opted for prev/next — they're needed
  // for tables, page scroll, and the image lightbox. Use the explicit ← / →
  // buttons here. The buttons preserve scroll AND the sort/filter search
  // params, so the sequence + position stay stable as you step through runs.
  const sortBy = navSearch.sortBy as string | undefined;
  const sortDesc = !!navSearch.sortDesc;
  const filter = navSearch.filter as string | undefined;
  const hasNavScope = !!(sortBy || filter);
  return (
    <span className="inline-flex items-baseline gap-3 normal-case">
      {hasNavScope && (
        <button
          type="button"
          onClick={() =>
            navigate({
              to: ".",
              search: {} as never,
              replace: true,
              resetScroll: false,
            })
          }
          className="mono text-[10.5px] tabular text-accent border border-accent/30 bg-accent-tint px-1.5 h-5 inline-flex items-center hover:bg-accent hover:text-paper transition-colors"
          title="Drop sort/filter — revert to creation-order sequence"
        >
          {sortBy ? `↕ ${sortBy}${sortDesc ? " desc" : ""}` : ""}
          {sortBy && filter ? " · " : ""}
          {filter ? `“${filter}”` : ""}
          <span className="ml-1 text-accent/60">×</span>
        </button>
      )}
      <NavArrow
        dir="prev"
        targetUuid={nav.prev_uuid}
        title={nav.prev_uuid ? `← prev run · ${nav.prev_uuid}` : "no previous run"}
        navSearch={navSearch}
      />
      <span className="mono text-[11px] tabular text-ink-soft">
        {nav.index >= 0 ? `${nav.index + 1}` : "?"}
        <span className="text-ink-fade"> / </span>
        {nav.total}
      </span>
      <NavArrow
        dir="next"
        targetUuid={nav.next_uuid}
        title={nav.next_uuid ? `next run → · ${nav.next_uuid}` : "no next run"}
        navSearch={navSearch}
      />
    </span>
  );
}

function NavArrow({
  dir,
  targetUuid,
  title,
  navSearch,
}: {
  dir: "prev" | "next";
  targetUuid: string | null;
  title: string;
  navSearch: Record<string, unknown>;
}) {
  const arrow = dir === "prev" ? "←" : "→";
  if (!targetUuid) {
    return (
      <span
        className="mono text-[14px] text-ink-fade/40 cursor-not-allowed leading-none"
        title={title}
        aria-disabled
      >
        {arrow}
      </span>
    );
  }
  return (
    <RunLink
      uuid={targetUuid}
      className="mono text-[14px] text-ink hover:text-accent transition-colors leading-none"
      title={title}
      resetScroll={false}
      search={navSearch}
    >
      {arrow}
    </RunLink>
  );
}

function InlineStat({ label, value }: { label: string; value: string }) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="text-ink-fade text-[10.5px] uppercase tracking-wider">{label}</span>
      <span className="font-medium tabular text-ink">{value}</span>
    </span>
  );
}

// ─── Section wrapper ─────────────────────────────────────────────────────────

function Section({
  title,
  count,
  note,
  children,
}: {
  title: string;
  count?: number;
  note?: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <header className="flex items-baseline gap-2.5 mb-1.5 pb-1 border-b border-rule">
        <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
          {title}
        </h2>
        {count !== undefined && (
          <span className="mono text-[10.5px] text-ink-fade tabular">
            [{count}]
          </span>
        )}
        {note && (
          <span className="ml-auto text-[11.5px] text-ink-fade italic">
            {note}
          </span>
        )}
      </header>
      {children}
    </section>
  );
}

// ─── Parameters / scalars ────────────────────────────────────────────────────

function KVTable({ rows }: { rows: { k: string; v: string }[] }) {
  return (
    <div className="border border-rule">
      <table className="w-full border-collapse">
        <tbody>
          {rows.map(({ k, v }) => (
            <tr key={k} className="border-b border-rule last:border-b-0">
              <td className="px-3 py-1.5 mono text-[11.5px] text-ink-soft w-1/3 align-top">
                {k}
              </td>
              <td className="px-3 py-1.5 mono text-[12.5px] tabular text-ink">{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScalarTable({ scalars }: { scalars: RunValue[] }) {
  // Group by stage so setup vs result are visually separated
  const byStage = scalars.reduce<Record<string, RunValue[]>>((acc, v) => {
    (acc[v.stage] ||= []).push(v);
    return acc;
  }, {});
  const stageOrder = ["setup", "result", "diagnostic"];
  const stages = [
    ...stageOrder.filter((s) => byStage[s]),
    ...Object.keys(byStage).filter((s) => !stageOrder.includes(s)),
  ];

  return (
    <div className="border border-rule">
      <table className="w-full border-collapse">
        <tbody>
          {stages.map((stage) => (
            <StageGroup key={stage} stage={stage} showLabel={stages.length > 1}>
              {byStage[stage].map((v) => (
                <tr
                  key={v.value_uuid}
                  className={cn(
                    "border-b border-rule",
                    v.is_stale && "bg-accent-tint/30",
                  )}
                >
                  <td className="px-3 py-1.5 mono text-[12px] text-ink w-1/2 align-top">
                    <CopyButton
                      text={v.observable_uuid}
                      label="observable UUID"
                      hint="copy uuid"
                      underline
                      className="text-ink hover:text-accent"
                    >
                      <span>{v.observable_name}</span>
                    </CopyButton>
                    {v.unit && (
                      <span className="text-ink-fade text-[10.5px] ml-2">
                        [{v.unit}]
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-1.5 mono text-[12.5px] tabular text-ink text-right">
                    {fmtNumber(v.scalar_value)}
                  </td>
                </tr>
              ))}
            </StageGroup>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StageGroup({
  stage,
  showLabel,
  children,
}: {
  stage: string;
  showLabel: boolean;
  children: React.ReactNode;
}) {
  return (
    <>
      {showLabel && (
        <tr className="bg-paper-2 border-b border-rule-strong">
          <td
            colSpan={3}
            className="px-3 py-1 mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink-soft"
          >
            {stage}
          </td>
        </tr>
      )}
      {children}
    </>
  );
}

// ─── Visuals ─────────────────────────────────────────────────────────────────

function VisualsList({ visuals }: { visuals: RunValue[] }) {
  // Lightbox owns its open frame across all visuals (one lightbox at a time).
  const [open, setOpen] = useState<{
    frames: LightboxFrame[];
    idx: number;
    title: string;
  } | null>(null);

  const openSingle = (v: RunValue) => {
    if (!v.resource_uuid) return;
    setOpen({
      frames: [{ resource_uuid: v.resource_uuid, label: null }],
      idx: 0,
      title: v.observable_name,
    });
  };
  const openSet = (v: RunValue, startIdx: number) => {
    if (!v.image_set_members) return;
    setOpen({
      frames: v.image_set_members.map((m) => ({
        resource_uuid: m.resource_uuid,
        label: m.label,
      })),
      idx: startIdx,
      title: v.observable_name,
    });
  };

  return (
    <div className="space-y-3">
      {visuals.map((v) => (
        <div key={v.value_uuid} className="border border-rule p-3">
          <div className="flex items-baseline gap-3 mb-2">
            <span className="mono text-[12px] text-ink">{v.observable_name}</span>
            <span className="mono text-[10.5px] text-ink-fade uppercase tracking-wider">
              {v.dtype}
            </span>
            {v.is_stale && (
              <span className="mono text-[10px] uppercase tracking-wider text-accent">stale</span>
            )}
          </div>
          {v.dtype === "image" && v.resource_uuid && (
            <button
              type="button"
              onClick={() => openSingle(v)}
              className="block bg-transparent border-0 p-0 cursor-zoom-in select-none"
              title="Click to enlarge"
            >
              <img
                src={`/api/resources/${v.resource_uuid}/download`}
                alt={v.observable_name}
                draggable={false}
                className="max-w-md border border-rule select-none"
              />
            </button>
          )}
          {v.dtype === "video" && v.resource_uuid && (
            <video
              src={`/api/resources/${v.resource_uuid}/download`}
              controls
              className="max-w-md border border-rule"
            />
          )}
          {v.dtype === "image_set" && v.image_set_members && (
            <ImageSetStrip
              members={v.image_set_members}
              onOpen={(i) => openSet(v, i)}
            />
          )}
        </div>
      ))}
      <ImageLightbox
        open={open !== null}
        frames={open?.frames ?? []}
        frameIdx={open?.idx ?? 0}
        onChangeFrame={(i) => setOpen((p) => (p ? { ...p, idx: i } : p))}
        onClose={() => setOpen(null)}
        title={open?.title}
      />
    </div>
  );
}

function ImageSetStrip({
  members,
  onOpen,
}: {
  members: {
    index: number;
    resource_id: number;
    resource_uuid: string | null;
    label: string | null;
  }[];
  onOpen: (idx: number) => void;
}) {
  return (
    <div className="overflow-x-auto">
      <div className="flex gap-2 pb-1">
        {members.map((m, i) => (
          <figure key={m.index} className="flex-none">
            {m.resource_uuid && (
              <button
                type="button"
                onClick={() => onOpen(i)}
                className="block bg-transparent border-0 p-0 cursor-zoom-in select-none"
                title="Click to enlarge"
              >
                <img
                  src={`/api/resources/${m.resource_uuid}/download`}
                  alt={m.label ?? `frame ${m.index}`}
                  draggable={false}
                  className="block h-32 border border-rule select-none"
                />
              </button>
            )}
            {m.label && (
              <figcaption className="mono text-[10.5px] text-ink-fade text-center mt-1 tabular">
                {m.label}
              </figcaption>
            )}
          </figure>
        ))}
      </div>
    </div>
  );
}

// ─── Resources ───────────────────────────────────────────────────────────────

function ResourcesTable({ resources }: { resources: Resource[] }) {
  return (
    <div className="border border-rule overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-rule bg-paper-2/50">
            <th className="text-left px-3 py-1.5 eyebrow text-ink-soft">name</th>
            <th className="text-left px-3 py-1.5 eyebrow text-ink-soft">type</th>
            <th className="text-right px-3 py-1.5 eyebrow text-ink-soft">size</th>
            <th className="text-left px-3 py-1.5 eyebrow text-ink-soft w-[80px]"></th>
          </tr>
        </thead>
        <tbody>
          {resources.map((r) => (
            <tr key={r.uuid} className="border-b border-rule last:border-b-0">
              <td className="px-3 py-1.5 mono text-[12px] text-ink">
                <ResourceLink
                  uuid={r.uuid}
                  path={(r as { path?: string | null }).path}
                  className="hover:text-accent transition-colors"
                  title={r.uuid}
                >
                  {r.name}
                </ResourceLink>
              </td>
              <td className="px-3 py-1.5 mono text-[11.5px] text-ink-soft">
                {r.resource_type}
              </td>
              <td className="px-3 py-1.5 mono text-[11.5px] tabular text-ink-soft text-right">
                {fmtBytes(r.file_size)}
              </td>
              <td className="px-3 py-1.5">
                <a
                  href={`/api/resources/${r.uuid}/download`}
                  className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
                  download
                >
                  download
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Lineage ─────────────────────────────────────────────────────────────────

/** Edge-shaped row covering both real ArtifactEdges and the synthetic
 *  "produced" rows we mint from observable values (which don't get explicit
 *  edges in the current schema — the run.id FK is implicit lineage). */
interface LineageRow {
  key: string;
  relation: string;
  role: string | null;
  otherKind: ArtifactKind;
  otherUuid: string | null;
  otherName: string;
  /** Optional inline detail — e.g. a scalar value, a unit, a resource size. */
  detail: string | null;
  /** Resource-only: absolute path so ResourceLink can offer "Copy path". */
  otherPath?: string | null;
}

function LineagePanel({
  runUuid,
  up,
  down,
  values,
}: {
  runUuid: string;
  up: ArtifactEdgeRow[];
  down: ArtifactEdgeRow[];
  values: RunValue[];
}) {
  const [expanded, setExpanded] = useState<null | "up" | "down">(null);
  const walk = useLineageWalk(
    runUuid,
    expanded ?? "down",
    expanded !== null,
  );
  const upstreamRows: LineageRow[] = up.map((e) => ({
    key: `edge-${e.id}`,
    relation: e.relation,
    role: e.role,
    otherKind: e.other_kind,
    otherUuid: e.other_uuid,
    otherName: e.other_name ?? `${e.other_kind}#${e.parent_id}`,
    otherPath: e.other_path,
    detail: e.name,
  }));
  const downstreamRows: LineageRow[] = [
    ...down.map((e) => ({
      key: `edge-${e.id}`,
      relation: e.relation,
      role: e.role,
      otherKind: e.other_kind,
      otherUuid: e.other_uuid,
      otherName: e.other_name ?? `${e.other_kind}#${e.child_id}`,
      otherPath: e.other_path,
      detail: e.name,
    })),
    // Synthetic rows for observable values: each scalar / array / image the
    // run recorded is a downstream "produced" artifact even when the
    // staleness engine never minted an explicit edge for it.
    ...values.map<LineageRow>((v) => ({
      key: `value-${v.value_uuid}`,
      relation: "produced",
      role: v.stage,
      otherKind: "observable_value",
      otherUuid: v.value_uuid,
      otherName: v.observable_name,
      detail:
        v.scalar_value !== null
          ? `${fmtNumber(v.scalar_value)}${v.unit ? ` ${v.unit}` : ""}`
          : v.dtype,
    })),
  ];

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <LineageColumn
          title="upstream"
          rows={upstreamRows}
          empty="No explicit upstream edges. Resources used as inputs would appear here."
          expanded={expanded === "up"}
          onExpand={() => setExpanded(expanded === "up" ? null : "up")}
        />
        <LineageColumn
          title="downstream"
          rows={downstreamRows}
          empty="No produced artifacts yet."
          expanded={expanded === "down"}
          onExpand={() => setExpanded(expanded === "down" ? null : "down")}
        />
      </div>
      {expanded && (
        <FullLineageTree
          direction={expanded}
          edges={walk.data?.edges ?? null}
          isLoading={walk.isLoading}
          error={walk.error}
        />
      )}
    </div>
  );
}

// Multi-hop lineage tree — collapsible expansion of LineagePanel. Hits
// /api/lineage which already enriches each node with uuid + display_name.
// Renders edges grouped by depth so the user can see a 2-hop or 3-hop reach
// at a glance ("this run's mesh → observable → 4 plots").
function FullLineageTree({
  direction,
  edges,
  isLoading,
  error,
}: {
  direction: "up" | "down";
  edges: LineageEdge[] | null;
  isLoading: boolean;
  error: unknown;
}) {
  if (isLoading) {
    return (
      <div className="border border-rule px-3 py-2 text-[12px] text-ink-fade italic">
        walking lineage…
      </div>
    );
  }
  if (error) {
    return (
      <div className="border border-rule px-3 py-2 mono text-[12px] text-accent">
        Could not walk lineage.
      </div>
    );
  }
  if (!edges || edges.length === 0) {
    return (
      <div className="border border-rule px-3 py-2 text-[12px] text-ink-fade italic">
        No multi-hop {direction === "up" ? "ancestors" : "descendants"}.
      </div>
    );
  }
  // Edges already arrive depth-sorted from the BFS. We just need them grouped
  // for visual indentation.
  const byDepth = new Map<number, LineageEdge[]>();
  for (const e of edges) {
    const arr = byDepth.get(e.depth) ?? [];
    arr.push(e);
    byDepth.set(e.depth, arr);
  }
  const depths = [...byDepth.keys()].sort((a, b) => a - b);
  return (
    <div className="border border-rule">
      <div className="px-3 py-1.5 border-b border-rule bg-paper-2/40 flex items-baseline gap-2">
        <span className="eyebrow text-ink-soft">
          full {direction === "up" ? "upstream" : "downstream"} reach
        </span>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{edges.length}]
        </span>
        <span className="ml-auto mono text-[10px] text-ink-fade tabular">
          max depth {depths[depths.length - 1] ?? 0}
        </span>
      </div>
      <ul>
        {depths.flatMap((depth) =>
          byDepth.get(depth)!.map((e) => (
            <LineageWalkRow key={`${e.edge_id}-${e.id}`} edge={e} />
          )),
        )}
      </ul>
    </div>
  );
}

function LineageWalkRow({ edge }: { edge: LineageEdge }) {
  const badge = KIND_BADGE[edge.kind as ArtifactKind];
  const label = edge.display_name ?? `${edge.kind}#${edge.id}`;
  const inner = (
    <span
      className={cn(
        "serif text-[13px] font-medium leading-tight",
        edge.uuid && edge.kind === "named_plot"
          ? "text-accent hover:text-ink"
          : edge.uuid
            ? "text-ink hover:text-accent"
            : "text-ink",
      )}
    >
      {label}
    </span>
  );
  const linked =
    edge.uuid && edge.kind === "run" ? (
      <RunLink uuid={edge.uuid}>{inner}</RunLink>
    ) : edge.uuid && edge.kind === "resource" ? (
      <ResourceLink uuid={edge.uuid} path={edge.path}>{inner}</ResourceLink>
    ) : edge.uuid && edge.kind === "named_plot" ? (
      <PlotLink uuid={edge.uuid}>{inner}</PlotLink>
    ) : (
      inner
    );
  return (
    <li
      className="px-3 py-1.5 border-b border-rule last:border-b-0 flex items-baseline gap-2.5"
      style={{ paddingLeft: `${12 + (edge.depth - 1) * 14}px` }}
    >
      <span className="mono text-[9.5px] text-ink-fade tabular w-6">
        d{edge.depth}
      </span>
      <span
        className={cn(
          "mono text-[9.5px] uppercase tracking-wider px-1 py-0.5 border leading-none",
          badge?.cls,
        )}
      >
        {badge?.label ?? edge.kind}
      </span>
      <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
        {edge.relation}
      </span>
      {linked}
    </li>
  );
}

function LineageColumn({
  title,
  rows,
  empty,
  expanded,
  onExpand,
}: {
  title: string;
  rows: LineageRow[];
  empty: string;
  expanded: boolean;
  onExpand: () => void;
}) {
  return (
    <div className="border border-rule">
      <div className="flex items-baseline gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40">
        <span className="eyebrow text-ink-soft">{title}</span>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{rows.length}]
        </span>
        <button
          onClick={onExpand}
          className={cn(
            "ml-auto mono text-[10px] uppercase tracking-wider transition-colors",
            expanded ? "text-accent" : "text-ink-fade hover:text-ink",
          )}
          title="Walk lineage multiple hops"
        >
          {expanded ? "hide full" : "show full"}
        </button>
      </div>
      {rows.length === 0 ? (
        <div className="px-3 py-3 text-[12px] text-ink-fade italic">
          {empty}
        </div>
      ) : (
        <ul>
          {rows.map((r) => (
            <LineageRowItem key={r.key} row={r} />
          ))}
        </ul>
      )}
    </div>
  );
}

const KIND_BADGE: Record<ArtifactKind, { label: string; cls: string }> = {
  run: { label: "run", cls: "text-ink bg-paper-2 border-rule" },
  resource: { label: "res", cls: "text-ink bg-paper-2 border-rule" },
  observable_value: { label: "obs", cls: "text-ink bg-paper-2 border-rule" },
  named_plot: { label: "plot", cls: "text-accent bg-accent-tint border-accent/30" },
};

function LineageRowItem({ row }: { row: LineageRow }) {
  const badge = KIND_BADGE[row.otherKind];
  const inner = (
    <span
      className={cn(
        "serif text-[13px] font-medium leading-tight",
        row.otherUuid && row.otherKind === "named_plot"
          ? "text-accent hover:text-ink"
          : row.otherUuid
            ? "text-ink hover:text-accent"
            : "text-ink",
      )}
    >
      {row.otherName}
    </span>
  );
  // Only named_plots and (eventually) resources have a detail page worth
  // linking to. Observable values share the run; runs have their own page.
  const linked =
    row.otherUuid && row.otherKind === "named_plot" ? (
      <PlotLink uuid={row.otherUuid}>{inner}</PlotLink>
    ) : row.otherUuid && row.otherKind === "run" ? (
      <RunLink uuid={row.otherUuid}>{inner}</RunLink>
    ) : row.otherUuid && row.otherKind === "resource" ? (
      <ResourceLink uuid={row.otherUuid} path={row.otherPath}>{inner}</ResourceLink>
    ) : (
      inner
    );

  return (
    <li className="px-3 py-1.5 border-b border-rule last:border-b-0 flex items-baseline gap-2.5">
      <span
        className={cn(
          "mono text-[9.5px] uppercase tracking-wider px-1 py-0.5 border leading-none",
          badge.cls,
        )}
      >
        {badge.label}
      </span>
      <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
        {row.relation}
      </span>
      {linked}
      {row.detail && (
        <span className="mono text-[11px] tabular text-ink-soft">
          {row.detail}
        </span>
      )}
      {row.role && (
        <span className="ml-auto mono text-[10px] uppercase tracking-wider text-ink-fade">
          {row.role}
        </span>
      )}
    </li>
  );
}

// ─── Collapsible section ─────────────────────────────────────────────────────

function CollapsibleSection({
  title,
  count,
  defaultOpen = false,
  children,
}: {
  title: string;
  count?: number;
  defaultOpen?: boolean;
  children: React.ReactNode;
}) {
  return (
    <details className="group" open={defaultOpen}>
      <summary className="flex items-baseline gap-2.5 mb-1.5 pb-1 border-b border-rule cursor-pointer list-none select-none">
        <span
          aria-hidden
          className="mono text-[10px] text-ink-fade transition-transform group-open:rotate-90"
        >
          ▶
        </span>
        <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
          {title}
        </h2>
        {count !== undefined && (
          <span className="mono text-[10.5px] text-ink-fade tabular">
            [{count}]
          </span>
        )}
      </summary>
      <div className="mt-1">{children}</div>
    </details>
  );
}

// ─── Provenance panel ────────────────────────────────────────────────────────

function ProvenancePanel({ provenance }: { provenance: Record<string, unknown> }) {
  // Split into a "primary" group (git, command, env identity) and the rest
  // (full env dump, anything custom).
  const PRIMARY_KEYS = [
    "git_commit",
    "git_branch",
    "git_dirty",
    "git_remote",
    "commands",
    "argv",
    "host",
    "user",
    "python",
    "platform",
  ];
  const primary: [string, unknown][] = [];
  const rest: [string, unknown][] = [];
  for (const [k, v] of Object.entries(provenance)) {
    (PRIMARY_KEYS.includes(k) ? primary : rest).push([k, v]);
  }

  return (
    <div className="space-y-3">
      <div className="border border-rule">
        <table className="w-full border-collapse">
          <tbody>
            {primary.map(([k, v]) => (
              <tr key={k} className="border-b border-rule last:border-b-0">
                <td className="px-3 py-1.5 mono text-[11.5px] text-ink-soft w-[160px] align-top">
                  {k}
                </td>
                <td className="px-3 py-1.5 mono text-[12px] text-ink break-all">
                  <ProvenanceValue value={v} keyName={k} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rest.length > 0 && (
        <details className="group">
          <summary className="cursor-pointer mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-ink transition-colors select-none">
            <span className="inline-block transition-transform group-open:rotate-90 mr-1">▶</span>
            {rest.length} more field{rest.length === 1 ? "" : "s"}
          </summary>
          <div className="mt-2 border border-rule">
            <table className="w-full border-collapse">
              <tbody>
                {rest.map(([k, v]) => (
                  <tr key={k} className="border-b border-rule last:border-b-0">
                    <td className="px-3 py-1.5 mono text-[11.5px] text-ink-soft w-[160px] align-top">
                      {k}
                    </td>
                    <td className="px-3 py-1.5 mono text-[12px] text-ink break-all">
                      <ProvenanceValue value={v} keyName={k} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}

function ProvenanceValue({
  value,
  keyName,
}: {
  value: unknown;
  keyName: string;
}) {
  if (value === null || value === undefined) {
    return <span className="text-ink-fade italic">—</span>;
  }
  if (keyName === "git_commit" && typeof value === "string") {
    return (
      <CopyButton text={value} label="commit" className="text-ink hover:text-accent">
        <span>{value.slice(0, 12)}</span>
        <span className="text-ink-fade">…{value.slice(-4)}</span>
      </CopyButton>
    );
  }
  if (keyName === "git_dirty" && typeof value === "boolean") {
    return (
      <span className={value ? "text-accent" : "text-positive"}>
        {value ? "dirty" : "clean"}
      </span>
    );
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-ink-fade italic">[]</span>;
    return (
      <ul className="space-y-0.5">
        {value.map((item, i) => (
          <li key={i} className="text-[12px]">
            {typeof item === "string" ? item : JSON.stringify(item)}
          </li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object") {
    return (
      <pre className="mono text-[11.5px] text-ink whitespace-pre-wrap leading-snug">
        {JSON.stringify(value, null, 2)}
      </pre>
    );
  }
  return <span>{String(value)}</span>;
}

// ─── Logs / stderr viewer ────────────────────────────────────────────────────

function LogsViewer({ resources }: { resources: Resource[] }) {
  return (
    <div className="space-y-3">
      {resources.map((r) => (
        <LogResource key={r.uuid} resource={r} />
      ))}
    </div>
  );
}

function LogResource({ resource }: { resource: Resource }) {
  const [content, setContent] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function load() {
    if (content !== null || loading) return;
    setLoading(true);
    fetch(`/api/resources/${resource.id}/download`)
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.text();
      })
      .then((text) => {
        setContent(text);
        setLoading(false);
      })
      .catch((e) => {
        setError(String(e));
        setLoading(false);
      });
  }

  // Auto-load stderr (typically smaller and the user wants it). stdout is
  // user-triggered to keep the page fast for noisy logs.
  useEffect(() => {
    if (resource.resource_type === "stderr") load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resource.id]);

  const isErr = resource.resource_type === "stderr";

  return (
    <div className="border border-rule">
      <div
        className={cn(
          "flex items-baseline gap-3 px-3 py-1.5 border-b border-rule",
          isErr ? "bg-accent-tint/40" : "bg-paper-2/50",
        )}
      >
        <span
          className={cn(
            "mono text-[10.5px] uppercase tracking-[0.14em] font-semibold",
            isErr ? "text-accent" : "text-ink-soft",
          )}
        >
          {resource.resource_type}
        </span>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          {fmtBytes(resource.file_size)}
        </span>
        <div className="ml-auto flex items-baseline gap-3">
          <a
            href={`/api/resources/${resource.id}/download?inline=1`}
            target="_blank"
            rel="noopener noreferrer"
            className="mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
            title="Open the log in a new tab"
          >
            open ↗
          </a>
          <a
            href={`/api/resources/${resource.id}/download`}
            className="mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
            download
            title="Save the log to disk"
          >
            download
          </a>
        </div>
      </div>
      {content !== null ? (
        <pre className="mono text-[11.5px] text-ink leading-snug whitespace-pre-wrap p-3 max-h-[420px] overflow-auto">
          {content || <span className="text-ink-fade italic">(empty)</span>}
        </pre>
      ) : loading ? (
        <div className="px-3 py-2 mono text-[11px] text-ink-fade">loading…</div>
      ) : error ? (
        <div className="px-3 py-2 mono text-[11px] text-accent">
          could not load: {error}
        </div>
      ) : (
        <button
          onClick={load}
          className="block w-full px-3 py-2 text-left mono text-[11px] text-ink-fade hover:text-ink hover:bg-paper-2/50 transition-colors"
        >
          click to load
        </button>
      )}
    </div>
  );
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

function duration(start: string | null, end: string | null): string | null {
  if (!start) return null;
  const s = Date.parse(start);
  const e = end ? Date.parse(end) : Date.now();
  if (!Number.isFinite(s) || !Number.isFinite(e) || e < s) return null;
  const sec = Math.round((e - s) / 1000);
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s`;
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return `${h}h ${m}m`;
}

function fmtRelative(iso: string): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "—";
  const d = Math.max(0, (Date.now() - t) / 1000);
  if (d < 60) return `${Math.round(d)}s ago`;
  if (d < 3600) return `${Math.round(d / 60)}m ago`;
  if (d < 86400) return `${Math.round(d / 3600)}h ago`;
  if (d < 86400 * 30) return `${Math.round(d / 86400)}d ago`;
  if (d < 86400 * 365) return `${Math.round(d / (86400 * 30))}mo ago`;
  return `${Math.round(d / (86400 * 365))}y ago`;
}

function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}
