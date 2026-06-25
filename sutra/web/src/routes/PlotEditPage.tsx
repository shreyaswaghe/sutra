import { Link, useParams } from "@tanstack/react-router";
import { lazy, Suspense } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNamedPlot } from "@/lib/queries";
import { api } from "@/lib/api";

const CodePlot = lazy(() =>
  import("@/components/CodePlot").then((m) => ({ default: m.CodePlot })),
);

/** Full-viewport editor for code_plots — the "pop out" tab. The detail
 *  page's CodePlot uses layout="card"; this one uses layout="full" for a
 *  side-by-side editor + preview. */
export function PlotEditPage() {
  const { plotId } = useParams({ from: "/plots/$plotId/edit" });
  const qc = useQueryClient();
  const { data, isLoading, error } = useNamedPlot(plotId);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading plot…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load plot {plotId}.
      </div>
    );
  }
  const isCodePlot =
    (data.config as { plot_type?: string }).plot_type === "code_plot";
  if (!isCodePlot) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        This plot is not a code_plot — no editor available.{" "}
        <Link to="/plots/$plotId" params={{ plotId }} className="text-accent">
          back to detail
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <header className="flex items-baseline gap-3 pb-2 border-b border-rule">
        <span className="eyebrow">code plot editor</span>
        <h1 className="serif text-[1.25rem] tracking-tight font-semibold text-ink leading-none">
          {data.name}
        </h1>
        <Link
          to="/plots/$plotId"
          params={{ plotId }}
          className="ml-auto mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
        >
          ← back to detail
        </Link>
      </header>
      <Suspense
        fallback={
          <div className="border border-rule h-[70vh] flex items-center justify-center text-[12px] text-ink-fade italic">
            loading editor…
          </div>
        }
      >
        <CodePlot
          uuid={plotId}
          initialSource={(data.config as { source?: string }).source ?? ""}
          sweepUuids={data.sweep_uuids ?? null}
          layout="full"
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
      </Suspense>
    </div>
  );
}
