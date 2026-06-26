import { useNavigate, useSearch } from "@tanstack/react-router";
import { useMemo, useState } from "react";

/** Shared hook: read+write the array-overlay slice of the sweep URL.
 *  Per-obs color and log are keyed by observable name.
 *
 *  `strict: false` so the hook tolerates rendering from contexts where
 *  the current route isn't /sweeps/$sweepUuid — this component is reused
 *  on /plots/$plotId for promoted array_overlay plots, and without the
 *  opt-out TanStack throws "Could not find an active match" the moment
 *  the user promotes from a sweep page into a plot page. */
function useArrayUrl() {
  const search = (useSearch({ strict: false }) ?? {}) as {
    arrHide?: string[];
    arrColor?: Record<string, string>;
    arrLog?: Record<string, boolean>;
  };
  const navigate = useNavigate();
  const set = (
    patch: Partial<{
      arrHide: string[] | undefined;
      arrColor: Record<string, string> | undefined;
      arrLog: Record<string, boolean> | undefined;
    }>,
  ) =>
    navigate({
      to: ".",
      search: (prev: Record<string, unknown>) => ({ ...prev, ...patch }),
      replace: true,
      resetScroll: false,
    });
  return { search, set };
}
import Plotly from "plotly.js-cartesian-dist-min";
import createPlotComponent from "react-plotly.js/factory";
import { useTheme } from "@/lib/theme";
import { useSweepArrays } from "@/lib/queries";
import { api, type Observable, type SweepArrayBatch } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useDialog } from "@/lib/dialog";

const Plot = createPlotComponent(Plotly);

const PALETTE = [
  "#B83018", // rust accent
  "#1F6E8C", // deep teal
  "#7A5C2E", // ochre
  "#6B3A6F", // plum
  "#3B5F39", // forest
  "#2E5F8C",
  "#A65F1F",
  "#5E3F70",
];

/**
 * Overlay of array_1d observables across every run in a sweep — one trace
 * per run, colored by a parameter the user picks. The defining "show me
 * every residual curve at once, colored by Re" plot for research catalogues.
 *
 * Lives on the Sweep Detail page above the visual comparison grid; only
 * renders when the sweep has at least one array_1d observable.
 */
export function ArrayOverlayPlot({
  sweepUuid,
  observables,
}: {
  sweepUuid: string;
  observables: Observable[];
}) {
  const arrayObs = useMemo(
    () => observables.filter((o) => o.dtype === "array_1d"),
    [observables],
  );
  const { search, set } = useArrayUrl();
  const hidden = useMemo(() => new Set(search.arrHide ?? []), [search.arrHide]);
  if (arrayObs.length === 0) return null;
  const visible = arrayObs.filter((o) => !hidden.has(o.name));
  const toggle = (name: string) => {
    const next = new Set(hidden);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    set({ arrHide: next.size > 0 ? Array.from(next) : undefined });
  };

  return (
    <section>
      <header className="flex items-baseline gap-2.5 mb-3 pb-1 border-b border-rule">
        <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
          Array overlay
        </h2>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{visible.length}/{arrayObs.length}]
        </span>
        <span className="ml-auto text-[11.5px] text-ink-fade italic">
          Click a chip to hide. One trace per run; color by a parameter.
        </span>
      </header>
      <div className="mb-3 flex items-center flex-wrap gap-1.5">
        {arrayObs.map((o) => {
          const on = !hidden.has(o.name);
          return (
            <button
              key={o.name}
              onClick={() => toggle(o.name)}
              className={cn(
                "mono text-[10.5px] tabular px-1.5 py-0.5 border leading-none transition-colors",
                on
                  ? "bg-paper-2 text-ink border-ink-soft"
                  : "border-rule text-ink-fade hover:text-ink hover:border-ink-soft line-through",
              )}
              title={on ? "Hide this observable" : "Show this observable"}
            >
              {o.name}
            </button>
          );
        })}
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {visible.map((obs) => (
          <Body key={obs.name} sweepUuid={sweepUuid} observable={obs} />
        ))}
      </div>
    </section>
  );
}

function Body({
  sweepUuid,
  observable,
}: {
  sweepUuid: string;
  observable: Observable;
}) {
  const { data, isLoading, error } = useSweepArrays(sweepUuid, observable.name);
  if (isLoading) {
    return (
      <div className="eyebrow text-ink-fade py-4">loading arrays…</div>
    );
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-4 mono text-[12px] text-ink">
        Could not load arrays.
      </div>
    );
  }
  if (data.runs.length === 0) {
    return (
      <div className="border border-rule p-4 text-[13px] text-ink-fade italic">
        (no runs recorded this observable)
      </div>
    );
  }
  return <OverlayChart batch={data} sweepUuid={sweepUuid} />;
}

function OverlayChart({
  batch,
  sweepUuid,
}: {
  batch: SweepArrayBatch;
  sweepUuid: string;
}) {
  const colors = useThemeColors();
  const navigate = useNavigate();
  const { search, set } = useArrayUrl();
  const obsName = batch.observable.name;
  const paramKeys = useMemo(
    () => Object.keys(batch.runs[0]?.parameters ?? {}),
    [batch.runs],
  );
  // Default color-by = the parameter with the most distinct values. Computed
  // each render but it's just a Set walk over the loaded runs.
  const inferredColorBy = useMemo(() => {
    const distinct: Record<string, Set<string>> = {};
    for (const k of paramKeys) distinct[k] = new Set();
    for (const r of batch.runs) {
      for (const k of paramKeys) distinct[k].add(String(r.parameters[k]));
    }
    const ranked = [...paramKeys].sort(
      (a, b) => distinct[b].size - distinct[a].size,
    );
    return ranked.find((k) => distinct[k].size > 1) ?? null;
  }, [paramKeys, batch.runs]);
  const colorBy = search.arrColor?.[obsName] ?? inferredColorBy;
  const setColorBy = (next: string | null) => {
    const map = { ...(search.arrColor ?? {}) };
    if (next && next !== inferredColorBy) map[obsName] = next;
    else delete map[obsName];
    set({ arrColor: Object.keys(map).length ? map : undefined });
  };

  // Bucket runs by color-by value so each bucket maps to one palette slot.
  // The same value across multiple runs shares a color & a legend entry.
  const { traces, autoLog } = useMemo(() => {
    const buckets = new Map<string, typeof batch.runs>();
    for (const r of batch.runs) {
      const k = colorBy ? String(r.parameters[colorBy]) : "all";
      const arr = buckets.get(k) ?? [];
      arr.push(r);
      buckets.set(k, arr);
    }
    // Stable order: numeric ascending where possible, else lexicographic.
    const orderedKeys = [...buckets.keys()].sort((a, b) => {
      const na = Number(a); const nb = Number(b);
      if (Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
      return a.localeCompare(b);
    });
    const traces: Plotly.Data[] = [];
    let sawPositiveSpan = true;
    let globalMin = Infinity;
    let globalMax = -Infinity;
    orderedKeys.forEach((groupKey, gIdx) => {
      const groupColor = PALETTE[gIdx % PALETTE.length];
      const groupRuns = buckets.get(groupKey)!;
      groupRuns.forEach((run, withinGroupIdx) => {
        const ys = run.data;
        const xs = ys.map((_, i) => i);
        for (const y of ys) {
          if (!Number.isFinite(y) || y <= 0) sawPositiveSpan = false;
          else { globalMin = Math.min(globalMin, y); globalMax = Math.max(globalMax, y); }
        }
        const paramSummary = Object.entries(run.parameters)
          .map(([k, v]) => `${k}=${v}`)
          .join(" · ");
        // Per-point customdata so onClick can resolve the run no matter
        // which segment the cursor hits. A single uuid, repeated.
        const customdata = xs.map(() => run.run_uuid);
        traces.push({
          x: xs,
          y: ys,
          type: "scatter" as const,
          // Pure lines — no markers — keeps the SVG cheap enough that
          // legend-driven visibility toggles feel instant.
          mode: "lines",
          // First run in each color group carries the legend label; the rest
          // share its legendgroup so they show/hide together.
          name: colorBy ? `${colorBy}=${groupKey}` : "all",
          legendgroup: groupKey,
          showlegend: withinGroupIdx === 0,
          line: { color: groupColor, width: 1.2 },
          opacity: 0.75,
          customdata,
          hovertemplate:
            `<b>i</b>: %{x}<br><b>value</b>: %{y}<br>` +
            paramSummary +
            `<extra>${run.run_uuid}</extra>`,
        } as unknown as Plotly.Data);
      });
    });
    const autoLog = sawPositiveSpan && Number.isFinite(globalMin) &&
      Number.isFinite(globalMax) && globalMax / globalMin >= 100;
    return { traces, autoLog };
  }, [batch.runs, colorBy]);

  // undefined = use the heuristic so auto-log keeps working when data shifts.
  const yLog = search.arrLog?.[obsName] ?? autoLog;
  const setYLog = (next: boolean) => {
    const map = { ...(search.arrLog ?? {}) };
    if (next === autoLog) delete map[obsName];
    else map[obsName] = next;
    set({ arrLog: Object.keys(map).length ? map : undefined });
  };

  return (
    <div className="border border-rule bg-paper">
      <header className="flex items-center gap-3 px-3 py-1.5 border-b border-rule bg-paper-2/40 flex-wrap">
        <span
          className="mono text-[12px] text-ink font-medium truncate"
          title={batch.observable.name}
        >
          {batch.observable.name}
        </span>
        <label className="inline-flex items-center gap-1.5 mono text-[11px]">
          <span className="text-ink-fade uppercase tracking-wider">color by</span>
          <select
            value={colorBy ?? ""}
            onChange={(e) => setColorBy(e.target.value || null)}
            className="bg-paper border border-rule px-1.5 py-0.5 text-ink hover:border-ink-soft focus:border-accent outline-none tabular leading-none"
          >
            <option value="">—</option>
            {paramKeys.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          {batch.runs.length} runs · {batch.runs[0]?.data.length ?? 0} pts each
        </span>
        <button
          onClick={() => setYLog(!yLog)}
          className={cn(
            "ml-auto mono text-[10.5px] uppercase tracking-wider border px-1.5 h-6 leading-none transition-colors",
            yLog
              ? "bg-paper-2 text-ink border-ink-soft"
              : "bg-paper text-ink-fade border-rule hover:text-ink hover:border-ink-soft",
          )}
          title="Toggle y-axis log scale"
        >
          log y
        </button>
      </header>
      <div className="h-[360px]">
        <Plot
          data={traces}
          layout={
            {
              autosize: true,
              margin: { l: 60, r: 16, t: 12, b: 56 },
              paper_bgcolor: "rgba(0,0,0,0)",
              plot_bgcolor: "rgba(0,0,0,0)",
              font: {
                family: '"IBM Plex Mono", monospace',
                size: 10.5,
                color: colors.inkSoft,
              },
              xaxis: {
                title: { text: "index", font: { size: 11, color: colors.ink } },
                gridcolor: colors.rule,
                zerolinecolor: colors.rule,
                tickfont: { color: colors.inkSoft },
              },
              yaxis: {
                title: {
                  text: batch.observable.unit ?? batch.observable.name,
                  font: { size: 11, color: colors.ink },
                },
                gridcolor: colors.rule,
                zerolinecolor: colors.rule,
                tickfont: { color: colors.inkSoft },
                type: yLog ? "log" : "linear",
              },
              showlegend: true,
              legend: {
                orientation: "h",
                x: 0.5,
                xanchor: "center",
                y: -0.18,
                yanchor: "top",
                bgcolor: "rgba(0,0,0,0)",
                font: {
                  size: 10.5,
                  color: colors.ink,
                  family: '"IBM Plex Mono", monospace',
                },
              },
              hoverlabel: {
                bgcolor: colors.paper,
                bordercolor: colors.ink,
                font: { color: colors.ink, family: '"IBM Plex Sans", sans-serif' },
              },
              // uirevision tells Plotly to preserve UI state (notably which
              // legend traces are hidden) across React redraws — without it
              // every prop update wipes the visibility flags and forces a
              // full SVG re-layout, which is what the user felt as "slow".
              uirevision: "array-overlay",
            } as unknown as Partial<Plotly.Layout>
          }
          config={{
            displaylogo: false,
            responsive: true,
            displayModeBar: false,
          }}
          style={{ width: "100%", height: "100%" }}
          useResizeHandler
          onClick={(e) => {
            // Click a curve → jump to that run's detail page via SPA nav.
            const point = e?.points?.[0] as unknown as
              | { customdata?: string }
              | undefined;
            const runUuid = point?.customdata;
            if (typeof runUuid === "string" && runUuid) {
              navigate({ to: "/runs/$runUuid", params: { runUuid } });
            }
          }}
        />
      </div>
      <footer className="px-3 py-1.5 border-t border-rule mono text-[10.5px] text-ink-fade tabular flex items-center gap-3">
        <span>click any curve to open the run</span>
        <SaveAsNamedPlot
          obsName={obsName}
          sweepUuid={sweepUuid}
          colorBy={colorBy}
          yLog={yLog}
        />
      </footer>
    </div>
  );
}

interface ThemeColors {
  ink: string; inkSoft: string; inkFade: string;
  paper: string; rule: string; accent: string;
}
function useThemeColors(): ThemeColors {
  const { theme } = useTheme();
  return useMemo(() => {
    if (typeof window === "undefined") {
      return {
        ink: "#1a1a1a", inkSoft: "#444", inkFade: "#888",
        paper: "#fff", rule: "#ddd", accent: "#b83018",
      };
    }
    const cs = getComputedStyle(document.documentElement);
    const v = (n: string) => `hsl(${cs.getPropertyValue(n).trim()})`;
    return {
      ink: v("--ink"),
      inkSoft: v("--ink-soft"),
      inkFade: v("--ink-fade"),
      paper: v("--paper"),
      rule: v("--rule"),
      accent: v("--accent"),
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);
}

// ─── "Save as named plot" promotion ─────────────────────────────────────────
//
// Takes the array-overlay's live state (observable name, color-by parameter,
// y-log toggle, scope sweep) and creates a NamedPlot with plot_type =
// "array_overlay". PlotDetailPage dispatches on this type to render the
// same overlay component on a dedicated, shareable page.

function SaveAsNamedPlot({
  obsName,
  sweepUuid,
  colorBy,
  yLog,
}: {
  obsName: string;
  sweepUuid: string;
  colorBy: string | null;
  yLog: boolean;
}) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const [busy, setBusy] = useState(false);

  const onSave = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const config = {
        plot_type:   "array_overlay",
        y:           obsName,
        color:       colorBy,
        yLog,
        sweep_uuids: [sweepUuid],
        height:      "L",
      };
      const created = await api.createNamedPlot({
        name:   obsName,
        config: config as Record<string, unknown>,
      });
      navigate({
        to: "/plots/$plotId",
        params: { plotId: created.uuid },
      });
    } catch (e) {
      await dialog.alert(`Could not promote: ${e}`, { tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      type="button"
      onClick={onSave}
      disabled={busy}
      className="ml-auto mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-accent disabled:opacity-50 disabled:cursor-wait transition-colors"
      title="Create a NamedPlot from this overlay so you can pin it, share its URL, and edit it later"
    >
      {busy ? "saving…" : "save as named plot ↗"}
    </button>
  );
}
