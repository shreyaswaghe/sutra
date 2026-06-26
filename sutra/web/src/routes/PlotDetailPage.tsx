import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useMemo } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNamedPlot } from "@/lib/queries";
import { CopyButton } from "@/components/CopyButton";
import { useDialog } from "@/lib/dialog";
import { isTypingTarget } from "@/lib/keyboard";
import { buildColumnOptions, type PlotConfig } from "@/lib/plot";
import { api, type NamedPlotDetail } from "@/lib/api";
import { cn } from "@/lib/utils";
import { SweepLink } from "@/components/ArtifactLink";

const PlotCard = lazy(() =>
  import("@/components/PlotCard").then((m) => ({ default: m.PlotCard })),
);
const CodePlot = lazy(() =>
  import("@/components/CodePlot").then((m) => ({ default: m.CodePlot })),
);
const ArrayOverlayPlot = lazy(() =>
  import("@/components/ArrayOverlayPlot").then((m) => ({ default: m.ArrayOverlayPlot })),
);

export function PlotDetailPage() {
  const { plotId } = useParams({ from: "/plots/$plotId" });
  const search = useSearch({ from: "/plots/$plotId" });
  const qc = useQueryClient();
  const navigate = useNavigate({ from: "/plots/$plotId" });
  const dialog = useDialog();
  const { data, isLoading, error } = useNamedPlot(plotId);

  // Ghost overlay — decoded from URL on every render so reloads and
  // shared links restore the pinned baseline. Decode-failures fall through
  // to null rather than crashing the page.
  const ghost = useMemo<PlotConfig | null>(() => {
    if (!search.ghost) return null;
    try {
      return JSON.parse(search.ghost) as PlotConfig;
    } catch {
      return null;
    }
  }, [search.ghost]);

  const pinAsGhost = () => {
    if (!data) return;
    // Strip the local-only fields before snapshotting — id / namedPlotUuid
    // come from this page's route, not the saved plot.
    const cfg = data.config as unknown as Record<string, unknown>;
    const { id: _id, namedPlotUuid: _np, ...rest } = cfg;
    navigate({
      search: (prev) => ({ ...prev, ghost: JSON.stringify(rest) }),
      replace: true,
      resetScroll: false,
    });
  };
  const clearGhost = () =>
    navigate({
      search: (prev) => ({ ...prev, ghost: undefined }),
      replace: true,
      resetScroll: false,
    });

  const colsAndConfig = useMemo(() => {
    if (!data) return null;
    // Column picker = strict intersection across in-pool sweeps. Every
    // option in the dropdown is guaranteed visible on every selected
    // sweep, so picking it can't push any sweep into "missing columns".
    // Toggle a sweep on the Sources list and the dropdown options update
    // in lockstep.
    const inPool = data.candidate_sweeps.filter((c) => c.in_pool);
    const intersect = <T,>(sets: Iterable<Set<T>>): Set<T> => {
      let acc: Set<T> | null = null;
      for (const s of sets) {
        if (acc === null) acc = new Set(s);
        else for (const v of acc) if (!s.has(v)) acc.delete(v);
      }
      return acc ?? new Set();
    };
    const paramSet = intersect(
      inPool.map((c) => new Set(Object.keys(c.parameter_schema ?? {}))),
    );
    const obsSet = intersect(
      inPool.map((c) => new Set(c.observable_names)),
    );
    const paramKeys = [...paramSet];
    const scalarObs = data.observables.filter(
      (o) => o.dtype === "scalar" && obsSet.has(o.name),
    );
    const cols = buildColumnOptions(paramKeys, scalarObs);
    const cfg: PlotConfig = {
      ...(data.config as unknown as PlotConfig),
      // Force a large, sticky height on the detail page regardless of saved value.
      height: "L",
      id: plotId,
      namedPlotUuid: plotId,
    };
    return { cols, cfg };
  }, [data, plotId]);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading plot…</div>;
  }
  if (error || !data || !colsAndConfig) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load plot {plotId}.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { cols, cfg } = colsAndConfig;

  async function onChange(next: PlotConfig) {
    const { id: _id, namedPlotUuid: _np, ...config } = next;
    const name = (next.title ?? "").trim();
    try {
      await api.updateNamedPlot(plotId, {
        config: config as Record<string, unknown>,
        ...(name ? { name } : {}),
      });
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
    } catch {
      // ignore — page will refetch on next nav
    }
  }

  async function onDelete() {
    if (!data) return;
    if (!await dialog.confirm(`Delete named plot "${data.name}"?`,
                              { tone: "danger", okLabel: "Delete" })) return;
    try {
      await api.deleteNamedPlot(plotId);
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      navigate({ to: "/plots" });
    } catch {}
  }

  // Page-level shortcuts — e for editor, r for re-render, ⌘D for delete.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "d") {
        e.preventDefault();
        onDelete();
        return;
      }
      if (mod) return;
      if (e.key === "e") {
        e.preventDefault();
        navigate({ to: "/plots/$plotId/edit", params: { plotId } });
        return;
      }
      if (e.key === "r") {
        e.preventDefault();
        // Re-render = invalidate the cached PNG/data so it refetches.
        qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
        return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, plotId]);

  async function setPool(nextSweepUuids: string[] | null) {
    if (!data) return;
    const nextConfig = {
      ...(data.config as Record<string, unknown>),
      sweep_uuids: nextSweepUuids,
    };
    try {
      await api.updateNamedPlot(plotId, { config: nextConfig });
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
    } catch (e) {
      await dialog.alert(`Could not update plot: ${e}`, { tone: "danger" });
    }
  }

  /** Toggle one sweep's membership in the pool. The first toggle on an
   *  auto-mode plot snapshots the current pool (= all catalogue sweeps) so
   *  the user has something concrete to subtract from. */
  function toggleSweep(sweepUuid: string) {
    if (!data) return;
    const isExplicit = Array.isArray(data.sweep_uuids);
    const baseline = isExplicit
      ? (data.sweep_uuids as string[])
      : data.candidate_sweeps.map((c) => c.sweep.uuid);
    const set = new Set(baseline);
    if (set.has(sweepUuid)) set.delete(sweepUuid);
    else set.add(sweepUuid);
    // If the user has put every sweep back, drop to auto so future sweeps
    // join the plot automatically — that's what "auto" means.
    const allUuids = data.candidate_sweeps.map((c) => c.sweep.uuid);
    const next = set.size === allUuids.length ? null : Array.from(set);
    setPool(next);
  }

  const sources = data.sources_detail;
  const isExplicit = Array.isArray(data.sweep_uuids);
  const nSelected = data.candidate_sweeps.filter((c) => c.in_pool).length;
  const total = data.candidate_sweeps.length;

  return (
    <div className="space-y-6">
      <section className="space-y-2 pb-3 border-b border-rule">
        <div className="flex items-baseline gap-2 eyebrow flex-wrap">
          <Link to="/plots" className="hover:text-accent transition-colors">
            plots
          </Link>
          <span className="text-ink-fade">/</span>
          <span className="text-ink">{data.name}</span>
        </div>
        <div className="flex items-baseline gap-x-5 gap-y-2 flex-wrap">
          <h1
            className="serif text-[1.7rem] leading-none tracking-tight font-semibold text-ink hover:text-accent cursor-text transition-colors"
            title="Click to rename"
            onClick={async () => {
              const next = await dialog.prompt("Rename plot:",
                                                { default: data.name });
              if (!next || next === data.name) return;
              try {
                await api.updateNamedPlot(plotId, { name: next });
                qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
                qc.invalidateQueries({ queryKey: ["named-plots"] });
              } catch (e) {
                await dialog.alert(`Rename failed: ${e}`, { tone: "danger" });
              }
            }}
          >
            {data.name}
          </h1>
          <CopyButton
            text={data.uuid}
            label="plot UUID"
            className="mono text-[11.5px] text-ink-fade tabular hover:text-accent leading-none"
          >
            <span>{data.uuid}</span>
          </CopyButton>
          {data.is_stale && (
            <span className="inline-flex items-center gap-1.5 px-1.5 py-0.5 mono text-[10.5px] uppercase tracking-wider text-accent bg-accent-tint border border-accent/30 leading-tight">
              <span className="block w-1.5 h-1.5 bg-accent" />
              stale
            </span>
          )}
          <div className="ml-auto flex items-baseline gap-3.5">
            {(data.config as { plot_type?: string }).plot_type ===
              "code_plot" && (
              <a
                href={`/plots/${plotId}/edit`}
                target="_blank"
                rel="noreferrer"
                className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
                title="Open the code editor in a new tab with a wider layout"
              >
                ↗ pop out
              </a>
            )}
            {ghost ? (
              <button
                onClick={clearGhost}
                className="mono text-[11px] uppercase tracking-wider text-accent hover:text-ink transition-colors"
                title="Remove the pinned ghost overlay"
              >
                ✕ clear ghost
              </button>
            ) : (
              <button
                onClick={pinAsGhost}
                className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
                title="Snapshot the current view as a faint ghost overlay so subsequent edits show as A/B against this baseline."
              >
                ◊ pin baseline
              </button>
            )}
            <button
              onClick={onDelete}
              className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
              title="Delete this named plot"
            >
              delete
            </button>
          </div>
        </div>
      </section>

      <Suspense
        fallback={
          <div className="border border-rule h-[480px] flex items-center justify-center text-[12px] text-ink-fade italic">
            loading plot engine…
          </div>
        }
      >
        {(data.config as { plot_type?: string }).plot_type === "code_plot" ? (
          <CodePlot
            uuid={plotId}
            initialSource={(data.config as { source?: string }).source ?? ""}
            sweepUuids={data.sweep_uuids ?? null}
            scope={(data.config as { scope?: "sweep" | "per_run" }).scope ?? "sweep"}
            onScopeChange={async (nextScope) => {
              const nextConfig = {
                ...(data.config as Record<string, unknown>),
                scope: nextScope,
              };
              await api.updateNamedPlot(plotId, { config: nextConfig });
              qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
            }}
            onSave={async (source) => {
              const nextConfig = {
                ...(data.config as Record<string, unknown>),
                source,
              };
              await api.updateNamedPlot(plotId, { config: nextConfig });
              qc.invalidateQueries({ queryKey: ["named-plots", plotId] });
            }}
          />
        ) : (data.config as { plot_type?: string }).plot_type === "array_overlay" ? (
          (() => {
            // Resolve the array_overlay scope: it's saved with exactly one
            // sweep + one observable name. Pick the first matching sweep
            // from candidate_sweeps + synthesize a one-element observable
            // list (ArrayOverlayPlot filters to array_1d itself).
            const obsName = (data.config as { y?: string }).y ?? "";
            const sweepUuid = data.sweep_uuids?.[0]
              ?? data.candidate_sweeps[0]?.sweep.uuid;
            if (!sweepUuid || !obsName) {
              return (
                <div className="border border-rule p-4 mono text-sm">
                  Array overlay needs a scope sweep + observable name.
                </div>
              );
            }
            return (
              <ArrayOverlayPlot
                sweepUuid={sweepUuid}
                observables={data.observables}
              />
            );
          })()
        ) : (
          <PlotCard
            config={cfg}
            runs={data.runs}
            cols={cols}
            onChange={onChange}
            onRemove={onDelete}
            ghost={ghost}
          />
        )}
      </Suspense>

      <SourcesSection
        data={data}
        isExplicit={isExplicit}
        nSelected={nSelected}
        nActive={sources.length}
        total={total}
        onToggle={toggleSweep}
        onResetToAuto={() => setPool(null)}
      />
    </div>
  );
}

// ─── Sources section ─────────────────────────────────────────────────────────

function SourcesSection({
  data,
  isExplicit,
  nSelected,
  nActive,
  total,
  onToggle,
  onResetToAuto,
}: {
  data: NamedPlotDetail;
  isExplicit: boolean;
  nSelected: number;
  nActive: number;
  total: number;
  onToggle: (sweepUuid: string) => void;
  onResetToAuto: () => void;
}) {
  return (
    <section>
      <header className="flex items-baseline gap-2.5 mb-2 pb-1 border-b border-rule flex-wrap">
        <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
          Sources
        </h2>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{nActive} active · {nSelected}/{total} selected]
        </span>
        <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
          mode:
        </span>
        <span
          className={cn(
            "mono text-[10px] uppercase tracking-wider px-1.5 py-0.5",
            isExplicit
              ? "bg-paper-2 text-ink"
              : "bg-accent-tint text-accent",
          )}
          title={
            isExplicit
              ? "You've curated this plot's sources. New catalogue sweeps won't auto-join."
              : "Every catalogue sweep is a candidate. Newly added sweeps auto-join."
          }
        >
          {isExplicit ? "curated" : "auto"}
        </span>
        {isExplicit && (
          <button
            onClick={onResetToAuto}
            className="mono text-[10px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
            title="Switch back to auto-derived sources"
          >
            ↺ auto
          </button>
        )}
        <span className="ml-auto text-[11.5px] text-ink-fade italic">
          Toggle a sweep to add or remove it; column dropdowns above update accordingly.
        </span>
      </header>
      {total === 0 ? (
        <div className="text-[13px] text-ink-fade italic py-3">
          (no sweeps in this catalogue)
        </div>
      ) : (
        <ul className="border border-rule">
          {data.candidate_sweeps.map(({ sweep, in_pool, columns_match }) => {
            const nRuns = data.runs.filter((r) => r.sweep_uuid === sweep.uuid).length;
            return (
              <SourceRow
                key={sweep.uuid}
                sweepUuid={sweep.uuid}
                sweepName={sweep.name}
                inPool={in_pool}
                columnsMatch={columns_match}
                nRuns={nRuns}
                onToggle={() => onToggle(sweep.uuid)}
              />
            );
          })}
        </ul>
      )}
    </section>
  );
}

function SourceRow({
  sweepUuid,
  sweepName,
  inPool,
  columnsMatch,
  nRuns,
  onToggle,
}: {
  sweepUuid: string;
  sweepName: string;
  inPool: boolean;
  columnsMatch: boolean;
  nRuns: number;
  onToggle: () => void;
}) {
  const active = inPool && columnsMatch;
  // Status copy makes each row honest about WHY it's contributing or not.
  let status: { text: string; cls: string };
  if (active) {
    status = { text: `${nRuns} runs`, cls: "text-ink-soft" };
  } else if (inPool && !columnsMatch) {
    status = {
      text: "selected · missing columns",
      cls: "text-accent",
    };
  } else {
    status = { text: "off", cls: "text-ink-fade" };
  }

  return (
    <li
      className={cn(
        "border-b border-rule last:border-b-0 px-3 py-2 flex items-baseline gap-3 transition-colors",
        !inPool && "bg-paper-2/30",
      )}
    >
      <Checkbox checked={inPool} onChange={onToggle} />
      <SweepLink
        uuid={sweepUuid}
        className={cn(
          "serif text-[14px] font-medium transition-colors",
          inPool
            ? active
              ? "text-ink hover:text-accent"
              : "text-ink-soft hover:text-accent"
            : "text-ink-fade hover:text-ink line-through decoration-rule decoration-1",
        )}
      >
        {sweepName}
      </SweepLink>
      <span className="mono text-[10.5px] text-ink-fade tabular truncate">
        {sweepUuid}
      </span>
      <span className={cn("ml-auto mono text-[11px] tabular", status.cls)}>
        {status.text}
      </span>
    </li>
  );
}

function Checkbox({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: () => void;
}) {
  return (
    <button
      role="checkbox"
      aria-checked={checked}
      onClick={onChange}
      className={cn(
        "w-4 h-4 border flex items-center justify-center transition-colors",
        checked
          ? "bg-ink border-ink text-paper"
          : "bg-paper border-rule hover:border-ink-soft",
      )}
      title={checked ? "Remove from sources" : "Include in sources"}
    >
      {checked && (
        <svg
          viewBox="0 0 16 16"
          fill="none"
          className="w-3 h-3"
          aria-hidden
        >
          <path
            d="M3 8.5 L7 12 L13 4"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      )}
    </button>
  );
}
