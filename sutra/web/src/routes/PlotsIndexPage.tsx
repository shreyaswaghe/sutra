import { useNavigate } from "@tanstack/react-router";
import { PlotLink } from "@/components/ArtifactLink";
import { lazy, Suspense, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNamedPlots, useCatalogueSummary } from "@/lib/queries";
import type { PlotConfig } from "@/lib/plot";
import { api, type NamedPlot } from "@/lib/api";
import { cn } from "@/lib/utils";

// Lazy load — even small Plotly thumbnails pay the cost.
const NamedPlotThumb = lazy(() =>
  import("@/components/NamedPlotThumb").then((m) => ({ default: m.NamedPlotThumb })),
);

export function PlotsIndexPage() {
  const { data, isLoading, error } = useNamedPlots();
  const summary = useCatalogueSummary();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);

  // All hooks before any early return — React's rules-of-hooks.
  const sweepsById = useMemo(() => {
    const map: Record<number, { name: string; uuid: string; id: number }> = {};
    for (const sw of summary.data?.sweeps ?? []) {
      map[sw.id] = { name: sw.name, uuid: sw.uuid, id: sw.id };
    }
    return map;
  }, [summary.data]);

  async function onCreateCodePlot() {
    if (creating) return;
    setCreating(true);
    try {
      const config = {
        plot_type:   "code_plot",
        source:      "",      // CodePlot fills in the starter snippet
        sweep_uuids: null,
      };
      const created = await api.createNamedPlot({
        name: "Untitled code plot",
        config,
      });
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      navigate({ to: "/plots/$plotId", params: { plotId: created.uuid } });
    } catch (e) {
      window.alert(`Could not create plot: ${e}`);
    } finally {
      setCreating(false);
    }
  }

  async function onCreate() {
    if (creating) return;
    const sweeps = summary.data?.sweeps ?? [];
    const catalogueId = summary.data?.catalogue.id;
    if (sweeps.length === 0 || !catalogueId) {
      window.alert("Add a sweep to the catalogue before creating a plot.");
      return;
    }
    setCreating(true);
    try {
      // Seed defaults from the observable-coverage ranking so the new plot's
      // auto-derived source set spans as many sweeps as the catalogue allows.
      // Top scalar observable + the parameter recorded by the most of that
      // observable's sweeps. Falls back to the first sweep's first param/scalar
      // when coverage is unavailable (empty catalogue, network blip).
      let x = "";
      let y = "";
      try {
        const coverage = await api.observableCoverage(catalogueId);
        const top = coverage[0];
        if (top) {
          y = `o:${top.name}`;
          if (top.top_param) x = `p:${top.top_param.name}`;
        }
      } catch {
        // best-effort — fall through to the simpler seed
      }
      if (!x || !y) {
        const seed = sweeps.find((s) => s.parameter_keys.length > 0) ?? sweeps[0];
        if (!x && seed.parameter_keys[0]) x = `p:${seed.parameter_keys[0]}`;
        if (!y) {
          try {
            const obs = await api.sweepObservables(seed.uuid);
            const firstScalar = obs.find((o) => o.dtype === "scalar");
            if (firstScalar) y = `o:${firstScalar.name}`;
          } catch {
            // best-effort — leave y blank
          }
        }
      }
      const config: Partial<PlotConfig> = { x, y, kind: "auto", height: "M" };
      const created = await api.createNamedPlot({
        name: "Untitled plot",
        config: config as Record<string, unknown>,
      });
      qc.invalidateQueries({ queryKey: ["named-plots"] });
      navigate({ to: "/plots/$plotId", params: { plotId: created.uuid } });
    } catch (e) {
      window.alert(`Could not create plot: ${e}`);
    } finally {
      setCreating(false);
    }
  }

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
      <Masthead
        nPlots={plots.length}
        onCreate={onCreate}
        onCreateCodePlot={onCreateCodePlot}
        creating={creating}
      />

      {plots.length === 0 ? (
        <EmptyState onCreate={onCreate} creating={creating} />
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

function Masthead({
  nPlots,
  onCreate,
  onCreateCodePlot,
  creating,
}: {
  nPlots: number;
  onCreate: () => void;
  onCreateCodePlot: () => void;
  creating: boolean;
}) {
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
      <div className="inline-flex" role="group">
        <button
          onClick={onCreate}
          disabled={creating}
          className={cn(
            "mono text-[11px] uppercase tracking-wider border h-7 px-2.5 inline-flex items-center leading-none transition-colors",
            creating
              ? "border-rule text-ink-fade cursor-wait"
              : "border-rule text-ink-soft hover:text-ink hover:border-ink-soft",
          )}
          title="Create a new X/Y plot (auto)"
        >
          {creating ? "creating…" : "+ new plot"}
        </button>
        <button
          onClick={onCreateCodePlot}
          disabled={creating}
          className={cn(
            "mono text-[11px] uppercase tracking-wider border border-l-0 h-7 px-2.5 inline-flex items-center leading-none transition-colors",
            creating
              ? "border-rule text-ink-fade cursor-wait"
              : "border-rule text-ink-soft hover:text-ink hover:border-ink-soft",
          )}
          title="Create a code plot — Python / matplotlib / seaborn"
        >
          + code plot
        </button>
      </div>
    </section>
  );
}

// ─── Empty state ─────────────────────────────────────────────────────────────

function EmptyState({
  onCreate,
  creating,
}: {
  onCreate: () => void;
  creating: boolean;
}) {
  return (
    <section className="py-16 text-center border border-rule">
      <div className="eyebrow text-ink-fade mb-2">no named plots yet</div>
      <p className="text-ink-soft text-[13.5px] mb-4">
        Plots are catalogue-wide figures. Pick x/y/color columns; runs come
        from every sweep that has them.
      </p>
      <button
        onClick={onCreate}
        disabled={creating}
        className={cn(
          "mono text-[11.5px] uppercase tracking-wider border h-8 px-3 inline-flex items-center transition-colors",
          creating
            ? "border-rule text-ink-fade cursor-wait"
            : "border-ink-soft text-ink hover:text-accent hover:border-accent",
        )}
      >
        {creating ? "creating…" : "+ create the first plot"}
      </button>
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
    <PlotLink
      uuid={plot.uuid}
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
    </PlotLink>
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

