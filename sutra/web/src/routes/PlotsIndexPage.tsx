import { Link } from "@tanstack/react-router";
import { lazy, Suspense, useMemo } from "react";
import { useNamedPlots, useCatalogueSummary } from "@/lib/queries";
import type { PlotConfig } from "@/lib/plot";
import type { NamedPlot } from "@/lib/api";
import { cn } from "@/lib/utils";

// Lazy load — even small Plotly thumbnails pay the cost.
const NamedPlotThumb = lazy(() =>
  import("@/components/NamedPlotThumb").then((m) => ({ default: m.NamedPlotThumb })),
);

export function PlotsIndexPage() {
  const { data, isLoading, error } = useNamedPlots();
  const summary = useCatalogueSummary();

  // All hooks before any early return — React's rules-of-hooks.
  const sweepsById = useMemo(() => {
    const map: Record<number, { name: string; uuid: string; id: number }> = {};
    for (const sw of summary.data?.sweeps ?? []) {
      map[sw.id] = { name: sw.name, uuid: sw.uuid, id: sw.id };
    }
    return map;
  }, [summary.data]);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading plots…</div>;
  }
  if (error) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load /api/named-plots.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const plots = data ?? [];

  return (
    <div className="space-y-6">
      <Masthead nPlots={plots.length} />

      {plots.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-5">
          {plots.map((p) => (
            <PlotIndexCard key={p.uuid} plot={p} sweepsById={sweepsById} />
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Masthead ────────────────────────────────────────────────────────────────

function Masthead({ nPlots }: { nPlots: number }) {
  return (
    <section className="flex items-baseline gap-x-6 gap-y-2 flex-wrap pb-3 border-b border-rule">
      <div className="flex items-baseline gap-3 mr-auto">
        <span className="eyebrow">named plots</span>
        <h1 className="serif text-[1.4rem] tracking-tight font-semibold text-ink leading-none">
          Plots
        </h1>
        <span className="text-[13px] text-ink-soft italic">
          · saved, catalogue-wide, named figures
        </span>
      </div>
      <span className="mono text-[12px] text-ink-fade tabular leading-none">
        <span className="uppercase tracking-wider mr-1.5">total</span>
        <span className="text-ink font-medium">{nPlots}</span>
      </span>
    </section>
  );
}

// ─── Empty state ─────────────────────────────────────────────────────────────

function EmptyState() {
  return (
    <section className="py-16 text-center border border-rule">
      <div className="eyebrow text-ink-fade mb-2">no named plots yet</div>
      <p className="text-ink-soft text-[13.5px]">
        Type a title on any plot card in a sweep — it'll save here automatically.
      </p>
    </section>
  );
}

// ─── Card ───────────────────────────────────────────────────────────────────

function PlotIndexCard({
  plot,
  sweepsById,
}: {
  plot: NamedPlot;
  sweepsById: Record<number, { name: string; uuid: string; id: number }>;
}) {
  const cfg = plot.config as Partial<PlotConfig>;
  const sources = plot.sources
    .map((s) => sweepsById[s.sweep_id])
    .filter(Boolean);

  return (
    <Link
      to="/plots/$plotId"
      params={{ plotId: plot.uuid }}
      className={cn(
        "block border border-rule bg-paper hover:border-ink-soft transition-colors group",
      )}
      title={plot.name}
    >
      {/* Thumbnail — the affordance itself. Render in a small Plotly instance
          via lazy module. Falls back to a placeholder while loading. */}
      <div className="h-[180px] border-b border-rule bg-paper">
        <Suspense
          fallback={
            <div className="h-full flex items-center justify-center text-[11px] text-ink-fade italic">
              loading preview…
            </div>
          }
        >
          <NamedPlotThumb plotUuid={plot.uuid} />
        </Suspense>
      </div>

      <div className="p-3 space-y-1.5">
        <div className="flex items-baseline gap-2">
          <h3 className="serif text-[14.5px] font-semibold text-ink leading-tight group-hover:text-accent transition-colors flex-1 min-w-0 truncate">
            {plot.name}
          </h3>
          {plot.is_stale && (
            <span className="mono text-[9.5px] uppercase tracking-wider text-accent">
              stale
            </span>
          )}
        </div>
        <div className="mono text-[10.5px] text-ink-fade tabular truncate">
          {plot.uuid}
        </div>
        <AxesSummary cfg={cfg} />
        {sources.length > 0 && (
          <div className="flex flex-wrap gap-1 pt-1">
            {sources.map((s) => (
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
      </div>
    </Link>
  );
}

function AxesSummary({ cfg }: { cfg: Partial<PlotConfig> }) {
  const stripPrefix = (k: string | undefined) => (k ? k.replace(/^[po]:/, "") : "—");
  return (
    <div className="mono text-[11px] text-ink-soft tabular leading-snug">
      <span className="text-ink-fade">y:</span> {stripPrefix(cfg.y)}
      {(cfg.extraYs ?? []).map((y, i) => (
        <span key={i}>
          <span className="text-ink-fade">,</span> {stripPrefix(y)}
        </span>
      ))}
      <span className="text-ink-fade"> · x:</span> {stripPrefix(cfg.x)}
      {cfg.color && (
        <>
          <span className="text-ink-fade"> · c:</span> {stripPrefix(cfg.color)}
        </>
      )}
    </div>
  );
}

