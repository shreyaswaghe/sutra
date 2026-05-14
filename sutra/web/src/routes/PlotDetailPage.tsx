import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { lazy, Suspense, useMemo } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNamedPlot } from "@/lib/queries";
import { CopyButton } from "@/components/CopyButton";
import { buildColumnOptions, type PlotConfig } from "@/lib/plot";
import { api } from "@/lib/api";

const PlotCard = lazy(() =>
  import("@/components/PlotCard").then((m) => ({ default: m.PlotCard })),
);

export function PlotDetailPage() {
  const { plotId } = useParams({ from: "/plots/$plotId" });
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { data, isLoading, error } = useNamedPlot(plotId);

  const colsAndConfig = useMemo(() => {
    if (!data) return null;
    const paramKeys = Array.from(
      new Set(
        data.sources_detail.flatMap((s) => Object.keys(s.parameter_schema ?? {})),
      ),
    );
    const scalarObs = data.observables.filter((o) => o.dtype === "scalar");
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
    // Persist edits back to the named plot. Strip the local-only fields.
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
    if (!window.confirm(`Delete named plot "${data.name}"?`)) return;
    try {
      await api.deleteNamedPlot(plotId);
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      navigate({ to: "/plots" });
    } catch {}
  }

  return (
    <div className="space-y-6">
      {/* Breadcrumb + masthead */}
      <section className="space-y-2 pb-3 border-b border-rule">
        <div className="flex items-baseline gap-2 eyebrow flex-wrap">
          <Link to="/plots" className="hover:text-accent transition-colors">
            plots
          </Link>
          <span className="text-ink-fade">/</span>
          <span className="text-ink">{data.name}</span>
        </div>
        <div className="flex items-baseline gap-x-5 gap-y-2 flex-wrap">
          <h1 className="serif text-[1.7rem] leading-none tracking-tight font-semibold text-ink">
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
          <button
            onClick={onDelete}
            className="ml-auto mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
            title="Delete this named plot"
          >
            delete
          </button>
        </div>
      </section>

      <Suspense
        fallback={
          <div className="border border-rule h-[480px] flex items-center justify-center text-[12px] text-ink-fade italic">
            loading plot engine…
          </div>
        }
      >
        <PlotCard
          config={cfg}
          runs={data.runs}
          cols={cols}
          onChange={onChange}
          onRemove={onDelete}
        />
      </Suspense>

      {/* Sources */}
      <section>
        <header className="flex items-baseline gap-2.5 mb-2 pb-1 border-b border-rule">
          <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
            Sources
          </h2>
          <span className="mono text-[10.5px] text-ink-fade tabular">
            [{data.sources_detail.length}]
          </span>
          <span className="ml-auto text-[11.5px] text-ink-fade italic">
            Sweeps contributing runs to this plot.
          </span>
        </header>
        {data.sources_detail.length === 0 ? (
          <div className="text-[13px] text-ink-fade italic py-3">
            (no sources)
          </div>
        ) : (
          <ul className="border border-rule">
            {data.sources_detail.map(({ sweep }) => (
              <li
                key={sweep.uuid}
                className="border-b border-rule last:border-b-0 px-3 py-2 flex items-baseline gap-3"
              >
                <Link
                  to="/sweeps/$sweepId"
                  params={{ sweepId: String(sweep.id) }}
                  className="serif text-[14px] font-medium text-ink hover:text-accent transition-colors"
                >
                  {sweep.name}
                </Link>
                <span className="mono text-[10.5px] text-ink-fade tabular">
                  {sweep.uuid}
                </span>
                <span className="ml-auto mono text-[11px] text-ink-soft tabular">
                  {data.runs.filter((r) => r.sweep_uuid === sweep.uuid).length} runs
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
