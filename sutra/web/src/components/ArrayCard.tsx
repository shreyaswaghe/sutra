import { useMemo, useState } from "react";
import Plotly from "plotly.js-cartesian-dist-min";
import createPlotComponent from "react-plotly.js/factory";
import { useTheme } from "@/lib/theme";
import { useRunArray } from "@/lib/queries";
import type { RunValue } from "@/lib/api";
import { cn } from "@/lib/utils";

const Plot = createPlotComponent(Plotly);

/**
 * One inline rendering of a single array-typed observable value on the Run
 * Detail page. Lazy-loaded so Plotly's bundle only kicks in when arrays are
 * actually visible.
 *
 *   array_1d → line plot, with a log-y heuristic when the values span more
 *              than two orders of magnitude (residual histories light up).
 *   array_2d → heatmap.
 *   array_3d → falls back to a text summary; rendering a slicer here would
 *              compete with the comparison-grid story without adding much.
 */
export function ArrayCard({
  runUuid,
  value,
}: {
  runUuid: string;
  value: RunValue;
}) {
  const colors = useThemeColors();
  const { data, isLoading, error } = useRunArray(runUuid, value.observable_name);

  return (
    <div className="border border-rule bg-paper">
      <header className="flex items-baseline gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40">
        <span className="mono text-[12px] text-ink font-medium">
          {value.observable_name}
        </span>
        <span className="mono text-[10.5px] uppercase tracking-wider text-ink-fade">
          {value.dtype}
        </span>
        {data && (
          <span className="mono text-[10.5px] text-ink-fade tabular">
            [{data.shape.join("×")}]
          </span>
        )}
        {value.unit && (
          <span className="mono text-[10.5px] text-ink-fade">
            {value.unit}
          </span>
        )}
        {value.is_stale && (
          <span className="ml-auto mono text-[10px] uppercase tracking-wider text-accent">
            stale
          </span>
        )}
      </header>
      <div className="h-[220px]">
        {isLoading && (
          <div className="h-full flex items-center justify-center text-[12px] text-ink-fade italic">
            loading array…
          </div>
        )}
        {error && (
          <div className="h-full flex items-center justify-center text-[12px] text-accent italic px-4 text-center">
            could not load: {String(error)}
          </div>
        )}
        {data && value.dtype === "array_1d" && (
          <LinePlot data={data.data as number[]} unit={value.unit} colors={colors} />
        )}
        {data && value.dtype === "array_2d" && (
          <HeatmapPlot data={data.data as number[][]} colors={colors} />
        )}
        {data && value.dtype === "array_3d" && (
          <Array3DSummary shape={data.shape} />
        )}
      </div>
    </div>
  );
}

// ─── Renderers ───────────────────────────────────────────────────────────────

function LinePlot({
  data,
  unit,
  colors,
}: {
  data: number[];
  unit: string | null;
  colors: ThemeColors;
}) {
  const xs = useMemo(() => data.map((_, i) => i), [data]);
  // Log-y heuristic: positive values spanning ≥2 orders of magnitude get a
  // log axis automatically. Residual decay histories light up; flat or
  // signed signals stay linear. User can toggle if we ever surface a control.
  const autoLog = useMemo(() => suggestLogY(data), [data]);
  const [yLog, setYLog] = useState(autoLog);

  return (
    <div className="relative h-full">
      <button
        onClick={() => setYLog((v) => !v)}
        className={cn(
          "absolute top-1.5 right-1.5 z-10 mono text-[10px] uppercase tracking-wider border px-1.5 h-5 transition-colors leading-none",
          yLog
            ? "bg-paper-2 text-ink border-ink-soft"
            : "bg-paper text-ink-fade border-rule hover:text-ink hover:border-ink-soft",
        )}
        title="Toggle y-axis log scale"
      >
        log y
      </button>
      <Plot
        data={
          [
            {
              x: xs,
              y: data,
              type: "scatter",
              mode: data.length > 60 ? "lines" : "lines+markers",
              line: { color: colors.accent, width: 1.5 },
              marker: {
                size: 5,
                color: colors.accent,
                line: { width: 0.5, color: colors.ink },
              },
              hovertemplate:
                `<b>i</b>: %{x}<br><b>value</b>: %{y}` +
                (unit ? ` ${unit}` : "") +
                `<extra></extra>`,
            },
          ] as unknown as Plotly.Data[]
        }
        layout={
          {
            autosize: true,
            margin: { l: 56, r: 12, t: 16, b: 36 },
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
              automargin: false,
            },
            yaxis: {
              title: {
                text: unit ?? "",
                font: { size: 11, color: colors.ink },
              },
              gridcolor: colors.rule,
              zerolinecolor: colors.rule,
              tickfont: { color: colors.inkSoft },
              type: yLog ? "log" : "linear",
              automargin: false,
            },
            showlegend: false,
            hoverlabel: {
              bgcolor: colors.paper,
              bordercolor: colors.ink,
              font: {
                color: colors.ink,
                family: '"IBM Plex Sans", sans-serif',
              },
            },
          } as unknown as Partial<Plotly.Layout>
        }
        config={{
          displaylogo: false,
          responsive: true,
          displayModeBar: false,
        }}
        style={{ width: "100%", height: "100%" }}
        useResizeHandler
      />
    </div>
  );
}

function HeatmapPlot({
  data,
  colors,
}: {
  data: number[][];
  colors: ThemeColors;
}) {
  // Plotly's heatmap takes z as [row][col]. Demo data records 20×40 with
  // y as rows and x as cols, which is how we render it here too.
  return (
    <Plot
      data={
        [
          {
            type: "heatmap",
            z: data,
            colorscale: "RdBu",
            reversescale: true,
            colorbar: {
              tickfont: { color: colors.inkSoft },
              thickness: 8,
              outlinecolor: colors.rule,
              outlinewidth: 1,
              len: 0.9,
            },
            hovertemplate:
              `<b>col</b>: %{x}<br>` +
              `<b>row</b>: %{y}<br>` +
              `<b>value</b>: %{z}<extra></extra>`,
          },
        ] as unknown as Plotly.Data[]
      }
      layout={
        {
          autosize: true,
          margin: { l: 40, r: 56, t: 16, b: 36 },
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: {
            family: '"IBM Plex Mono", monospace',
            size: 10.5,
            color: colors.inkSoft,
          },
          xaxis: {
            title: { text: "col", font: { size: 11, color: colors.ink } },
            gridcolor: colors.rule,
            tickfont: { color: colors.inkSoft },
          },
          yaxis: {
            title: { text: "row", font: { size: 11, color: colors.ink } },
            gridcolor: colors.rule,
            tickfont: { color: colors.inkSoft },
          },
          showlegend: false,
        } as unknown as Partial<Plotly.Layout>
      }
      config={{
        displaylogo: false,
        responsive: true,
        displayModeBar: false,
      }}
      style={{ width: "100%", height: "100%" }}
      useResizeHandler
    />
  );
}

function Array3DSummary({ shape }: { shape: number[] }) {
  return (
    <div className="h-full flex flex-col items-center justify-center gap-1 px-4 text-center">
      <div className="eyebrow text-ink-fade">3-D array</div>
      <div className="mono text-[11.5px] text-ink-soft tabular">
        shape: [{shape.join(" × ")}] ({shape.reduce((a, b) => a * b, 1)} cells)
      </div>
      <div className="text-[11px] text-ink-fade italic mt-1">
        Inline 3-D rendering not yet wired — fetch via the API for now.
      </div>
    </div>
  );
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

function suggestLogY(values: number[]): boolean {
  let min = Infinity;
  let max = -Infinity;
  for (const v of values) {
    if (!Number.isFinite(v) || v <= 0) return false; // log y needs all-positive
    if (v < min) min = v;
    if (v > max) max = v;
  }
  if (!Number.isFinite(min) || !Number.isFinite(max) || min === 0) return false;
  return max / min >= 100;
}

interface ThemeColors {
  ink: string;
  inkSoft: string;
  inkFade: string;
  paper: string;
  rule: string;
  accent: string;
}

function useThemeColors(): ThemeColors {
  // Reuse the same CSS variable scheme as PlotCard's theme reader.
  const { theme } = useTheme();
  // Re-read on theme change.
  return useMemo(() => {
    if (typeof window === "undefined") {
      return {
        ink: "#1a1a1a",
        inkSoft: "#444",
        inkFade: "#888",
        paper: "#fff",
        rule: "#ddd",
        accent: "#b83018",
      };
    }
    const cs = getComputedStyle(document.documentElement);
    const v = (name: string) => `hsl(${cs.getPropertyValue(name).trim()})`;
    return {
      ink: v("--ink"),
      inkSoft: v("--ink-soft"),
      inkFade: v("--ink-fade"),
      paper: v("--paper"),
      rule: v("--rule"),
      accent: v("--accent"),
    };
    // Recompute when the theme prop changes — CSS variables update with it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);
}
