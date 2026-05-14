import { useMemo } from "react";
import Plotly from "plotly.js-cartesian-dist-min";
import createPlotComponent from "react-plotly.js/factory";
import { useNamedPlot } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import {
  buildColumnOptions,
  buildFigure,
  filterRuns,
  parseFilter,
  type PlotConfig,
  type ThemeColors,
} from "@/lib/plot";
import { useEffect, useState } from "react";

const Plot = createPlotComponent(Plotly);

export function NamedPlotThumb({ plotUuid }: { plotUuid: string }) {
  const { data, isLoading, error } = useNamedPlot(plotUuid);
  const colors = useThemeColors();

  const figure = useMemo(() => {
    if (!data) return null;
    const cfg = data.config as unknown as PlotConfig;
    // Build the column lookup from the union of all source sweeps' observables.
    const paramKeys = Array.from(
      new Set(
        data.sources_detail.flatMap((s) =>
          Object.keys(s.parameter_schema ?? {}),
        ),
      ),
    );
    const scalarObs = data.observables.filter((o) => o.dtype === "scalar");
    const colOpts = buildColumnOptions(paramKeys, scalarObs);
    const colsByKey: Record<string, (typeof colOpts)[number]> = {};
    for (const c of colOpts) colsByKey[c.key] = c;

    const parsed = parseFilter(cfg.filter ?? "");
    const filteredRuns = parsed.error ? data.runs : filterRuns(data.runs, parsed.terms);

    return buildFigure(cfg, filteredRuns, colsByKey, colors);
  }, [data, colors]);

  if (isLoading) {
    return (
      <div className="h-full flex items-center justify-center text-[11px] text-ink-fade italic">
        loading…
      </div>
    );
  }
  if (error || !data || !figure) {
    return (
      <div className="h-full flex items-center justify-center text-[11px] text-ink-fade italic">
        no preview
      </div>
    );
  }
  if (figure.nPoints === 0) {
    return (
      <div className="h-full flex items-center justify-center text-[11px] text-ink-fade italic">
        no data
      </div>
    );
  }

  // Strip the layout heavy chrome — thumbnails are visual cues, not legible.
  const thumbLayout = {
    ...(figure.layout as Record<string, unknown>),
    margin: { l: 24, r: 12, t: 8, b: 22 },
    xaxis: {
      ...(figure.layout as { xaxis: Record<string, unknown> }).xaxis,
      title: { text: "" },
      showticklabels: false,
    },
    yaxis: {
      ...(figure.layout as { yaxis: Record<string, unknown> }).yaxis,
      title: { text: "" },
      showticklabels: false,
    },
    showlegend: false,
  };

  return (
    <Plot
      data={figure.data as unknown as Plotly.Data[]}
      layout={thumbLayout as unknown as Partial<Plotly.Layout>}
      config={{
        displaylogo: false,
        responsive: true,
        displayModeBar: false,
        staticPlot: true,
      }}
      style={{ width: "100%", height: "100%" }}
      useResizeHandler
    />
  );
}

// ─── Theme color subscription (mirrored from PlotCard) ──────────────────────

function useThemeColors(): ThemeColors {
  const { theme } = useTheme();
  const [colors, setColors] = useState<ThemeColors>(() => readThemeColors());
  useEffect(() => {
    const id = window.requestAnimationFrame(() => setColors(readThemeColors()));
    return () => window.cancelAnimationFrame(id);
  }, [theme]);
  return colors;
}

function readThemeColors(): ThemeColors {
  if (typeof window === "undefined") {
    return {
      ink: "#1a1a1a", inkSoft: "#444", inkFade: "#888",
      paper: "#fff", rule: "#ddd", accent: "#b83018",
    };
  }
  const cs = getComputedStyle(document.documentElement);
  const v = (name: string) => `hsl(${cs.getPropertyValue(name).trim()})`;
  return {
    ink:     v("--ink"),
    inkSoft: v("--ink-soft"),
    inkFade: v("--ink-fade"),
    paper:   v("--paper"),
    rule:    v("--rule"),
    accent:  v("--accent"),
  };
}
