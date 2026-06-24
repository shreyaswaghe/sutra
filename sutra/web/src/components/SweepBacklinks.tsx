import { Link } from "@tanstack/react-router";
import { lazy, Suspense } from "react";
import { useSweepNamedPlots } from "@/lib/queries";
import type { NamedPlot } from "@/lib/api";
import { PlotLink } from "@/components/ArtifactLink";

const NamedPlotThumb = lazy(() =>
  import("@/components/NamedPlotThumb").then((m) => ({ default: m.NamedPlotThumb })),
);

/**
 * Section on the sweep detail page that lists catalogue plots whose
 * auto-derived sources include this sweep. Clicking a card → the plot's
 * detail page on /plots. This sweep page no longer constructs plots —
 * /plots is where plots live; sweeps just contribute data.
 */
export function SweepBacklinks({ sweepUuid }: { sweepUuid: string }) {
  const { data, isLoading, error } = useSweepNamedPlots(sweepUuid);

  if (isLoading) {
    return (
      <section>
        <SectionHeader count={null} />
        <div className="eyebrow text-ink-fade py-4">loading plots…</div>
      </section>
    );
  }
  if (error) {
    return (
      <section>
        <SectionHeader count={null} />
        <div className="border border-rule p-4 mono text-[12px] text-ink">
          Could not load named plots.
        </div>
      </section>
    );
  }

  const plots = data ?? [];

  return (
    <section>
      <SectionHeader count={plots.length} />
      {plots.length === 0 ? (
        <div className="border border-rule p-6 text-center text-[13px] text-ink-fade italic">
          no plots include this sweep yet —{" "}
          <Link
            to="/plots"
            className="not-italic underline decoration-dotted text-ink hover:text-accent"
          >
            create one on /plots
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
          {plots.map((p) => (
            <BacklinkCard key={p.uuid} plot={p} />
          ))}
        </div>
      )}
    </section>
  );
}

function SectionHeader({ count }: { count: number | null }) {
  return (
    <div className="flex items-baseline gap-3 mb-3">
      <h2 className="serif text-[1.2rem] font-semibold text-ink">Plots</h2>
      <span className="mono text-[11px] text-ink-fade tabular">
        {count == null ? "[…]" : `[${count}]`}
      </span>
      <Link
        to="/plots"
        className="ml-auto mono text-[11px] uppercase tracking-wider border border-rule h-7 px-2.5 inline-flex items-center text-ink-soft hover:text-ink hover:border-ink-soft transition-colors"
      >
        all plots ↗
      </Link>
    </div>
  );
}

function BacklinkCard({ plot }: { plot: NamedPlot }) {
  return (
    <PlotLink
      uuid={plot.uuid}
      className="block border border-rule bg-paper hover:border-ink-soft transition-colors group"
      title={plot.name}
    >
      <div className="h-[140px] border-b border-rule bg-paper">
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
      <div className="px-3 py-2 space-y-1">
        <div className="flex items-baseline gap-2">
          <h3 className="serif text-[13.5px] font-semibold text-ink leading-tight group-hover:text-accent transition-colors flex-1 min-w-0 truncate">
            {plot.name}
          </h3>
          {plot.is_stale && (
            <span className="mono text-[9.5px] uppercase tracking-wider text-accent">
              stale
            </span>
          )}
        </div>
        <div className="mono text-[10px] text-ink-fade tabular truncate">
          {plot.uuid}
        </div>
      </div>
    </PlotLink>
  );
}
