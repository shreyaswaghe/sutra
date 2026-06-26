// Plotly figure builders. Keep this file framework-agnostic — no React.

import type { Observable, RunRow } from "./api";

export type ColumnKind = "param" | "scalar";
export interface ColumnOption {
  /** Stable key, e.g. "p:Re" or "o:result.Cd". Used as plot config value. */
  key: string;
  /** Human-readable label, e.g. "Re" or "result.Cd". */
  label: string;
  /** "param" or "scalar" — drives default plot-kind inference. */
  kind: ColumnKind;
  /** Display unit (no brackets), if any. */
  unit: string | null;
}

export type PlotKind = "scatter" | "line" | "heatmap" | "auto";

export type AggregationMode =
  | "none"
  | "mean"
  | "median"
  | "mean_band"
  | "median_band";

export interface PlotConfig {
  id: string;
  x: string;        // column key
  y: string;        // primary y series
  /** Additional y series rendered on the same axes. Each gets a palette color. */
  extraYs?: string[];
  /** Optional third column. Drives marker color, or for heatmaps the cell value.
   *  Ignored when extraYs is non-empty (palette takes priority). */
  color?: string | null;
  /** Categorical column whose distinct values split runs into separate traces.
   *  Each group gets its own palette color and legend entry. Mutually
   *  exclusive with `color` (continuous shading): if both are set, groupBy wins. */
  groupBy?: string | null;
  /** Collapse points sharing the same x within each trace.
   *  - "none":        every run is its own point (default)
   *  - "mean"/"median": single line through the central tendency
   *  - "mean_band":   mean ± 1 std-dev shaded band
   *  - "median_band": median + IQR (p25–p75) shaded band */
  aggregation?: AggregationMode;
  kind: PlotKind;
  title?: string;
  /** Logarithmic axis scales. Default linear. */
  xLog?: boolean;
  yLog?: boolean;
  /** Plot-specific filter (substring match against uuid + parameters + scalars). */
  filter?: string;
  /** Card height preset. Default "M". */
  height?: "S" | "M" | "L";
  /** When set, this plot is mirrored to a NamedPlot row in the catalogue.
   *  Auto-promoted when the user types a real title. */
  namedPlotUuid?: string | null;
}

/** Categorical palette for multi-Y traces. Picked to read well in both light
 *  and dark themes — saturated but not garish. The first entry is the
 *  primary accent so single-Y plots match the rest of the UI. */
export const TRACE_PALETTE = [
  "#B83018", // rust accent
  "#1F6E8C", // deep teal
  "#7A5C2E", // ochre
  "#6B3A6F", // plum
  "#3B5F39", // forest
];

/**
 * Build the list of column options visible to the plot pickers — parameters
 * first (typically the "X" candidates), then scalar observables (typical "Y"s).
 */
export function buildColumnOptions(
  parameterKeys: string[],
  scalarObs: Observable[],
): ColumnOption[] {
  return [
    ...parameterKeys.map<ColumnOption>((p) => ({
      key: `p:${p}`,
      label: p,
      kind: "param",
      unit: null,
    })),
    ...scalarObs.map<ColumnOption>((o) => ({
      key: `o:${o.name}`,
      label: o.name,
      kind: "scalar",
      unit: o.unit,
    })),
  ];
}

/** Resolve a column key + run → numeric value (or null). */
export function getValue(run: RunRow, colKey: string): number | null {
  if (colKey.startsWith("p:")) {
    const v = run.parameters[colKey.slice(2)];
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  }
  if (colKey.startsWith("o:")) {
    const v = run.scalars[colKey.slice(2)];
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  }
  return null;
}

/** Resolve a column key → a categorical key, used to bucket runs into traces.
 *  Strings and numbers are both legal group keys; numbers are formatted with
 *  Number.prototype.toString so 10000 and 1e4 collapse to the same bucket. */
function getCategoricalKey(run: RunRow, colKey: string): string | null {
  if (colKey.startsWith("p:")) {
    const v = run.parameters[colKey.slice(2)];
    if (v === null || v === undefined) return null;
    if (typeof v === "number") return Number.isFinite(v) ? String(v) : null;
    if (typeof v === "boolean") return v ? "true" : "false";
    return String(v);
  }
  if (colKey.startsWith("o:")) {
    const v = run.scalars[colKey.slice(2)];
    return v !== undefined && Number.isFinite(v) ? String(v) : null;
  }
  return null;
}

function hexToRgba(hex: string, alpha: number): string {
  const c = hex.replace("#", "");
  const r = parseInt(c.slice(0, 2), 16);
  const g = parseInt(c.slice(2, 4), 16);
  const b = parseInt(c.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

interface AggregatedSeries {
  xs: number[];
  ys: number[];        // central tendency (mean or median)
  lo?: number[];       // lower band edge (mean−sd or p25)
  hi?: number[];       // upper band edge (mean+sd or p75)
  n: number[];         // sample count per x bucket
}

/** Bucket points by x and compute the central tendency + optional spread. */
function aggregateSeries(
  xs: number[],
  ys: number[],
  mode: AggregationMode,
): AggregatedSeries {
  const buckets = new Map<number, number[]>();
  for (let i = 0; i < xs.length; i++) {
    const arr = buckets.get(xs[i]) ?? [];
    arr.push(ys[i]);
    buckets.set(xs[i], arr);
  }
  const sorted = [...buckets.entries()].sort((a, b) => a[0] - b[0]);
  const out: AggregatedSeries = { xs: [], ys: [], n: [] };
  const withBand = mode === "mean_band" || mode === "median_band";
  if (withBand) { out.lo = []; out.hi = []; }
  for (const [x, vals] of sorted) {
    vals.sort((a, b) => a - b);
    const n = vals.length;
    out.xs.push(x);
    out.n.push(n);
    if (mode === "mean" || mode === "mean_band") {
      const mean = vals.reduce((s, v) => s + v, 0) / n;
      out.ys.push(mean);
      if (mode === "mean_band") {
        // Population sd; n=1 → 0 band, which renders as no visible spread.
        const variance = n > 1
          ? vals.reduce((s, v) => s + (v - mean) ** 2, 0) / n
          : 0;
        const sd = Math.sqrt(variance);
        out.lo!.push(mean - sd);
        out.hi!.push(mean + sd);
      }
    } else {
      // median / median_band — both use the median as the central line.
      const median = n % 2
        ? vals[(n - 1) >> 1]
        : (vals[n / 2 - 1] + vals[n / 2]) / 2;
      out.ys.push(median);
      if (mode === "median_band") {
        const q = (p: number) => {
          const pos = (n - 1) * p;
          const lo = Math.floor(pos);
          const hi = Math.ceil(pos);
          if (lo === hi) return vals[lo];
          return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo);
        };
        out.lo!.push(q(0.25));
        out.hi!.push(q(0.75));
      }
    }
  }
  return out;
}

/** Decide whether to draw markers, lines, or both based on the config + data
 *  shape. Heuristic for "line is appropriate": X is a parameter axis AND the
 *  X values are unique per run (otherwise we'd connect unrelated points). */
function inferMode(
  cfg: PlotConfig,
  xs: number[],
): "markers" | "lines" | "lines+markers" {
  if (cfg.kind === "scatter") return "markers";
  if (cfg.kind === "line") return "lines+markers";
  // auto
  const unique = new Set(xs).size === xs.length;
  return unique && xs.length > 2 ? "lines+markers" : "markers";
}

export interface ThemeColors {
  ink: string;
  inkSoft: string;
  inkFade: string;
  paper: string;
  rule: string;
  accent: string;
}

/** Did the user explicitly choose heatmap, OR is auto and the data shape
 *  suggests it (both axes are parameters with limited distinct values, color
 *  axis exists)? */
function shouldBeHeatmap(
  cfg: PlotConfig,
  cols: Record<string, ColumnOption>,
): boolean {
  if (cfg.kind === "heatmap") return true;
  if (cfg.kind !== "auto") return false;
  const xc = cols[cfg.x];
  const yc = cols[cfg.y];
  return !!(xc && yc && xc.kind === "param" && yc.kind === "param" && cfg.color);
}

const axisLabel = (c: ColumnOption | undefined): string => {
  if (!c) return "";
  return c.unit ? `${c.label} [${c.unit}]` : c.label;
};

/** Resolve `kind="auto"` to the concrete kind we'd actually render with for
 *  the current data. Returns the explicit kind when it's not "auto". Used
 *  by the KindSelect "view-as" pill so the user can see what auto picks. */
export function resolveKind(
  cfg: PlotConfig,
  runs: RunRow[],
  cols: Record<string, ColumnOption>,
): "scatter" | "line" | "heatmap" {
  if (cfg.kind === "scatter" || cfg.kind === "line" || cfg.kind === "heatmap") {
    return cfg.kind;
  }
  if (shouldBeHeatmap(cfg, cols)) return "heatmap";
  // Mirror the inferMode heuristic over the actual runs: lines+markers if
  // X is unique per run AND we have at least a handful of points.
  const xs: number[] = [];
  for (const r of runs) {
    const v = getValue(r, cfg.x);
    if (v !== null) xs.push(v);
  }
  const unique = new Set(xs).size === xs.length;
  return unique && xs.length > 2 ? "line" : "scatter";
}

function commonLayout(
  theme: ThemeColors,
  xCol?: ColumnOption,
  yCol?: ColumnOption,
  xLog?: boolean,
  yLog?: boolean,
) {
  return {
    autosize: true,
    margin: { l: 56, r: 12, t: 12, b: 44 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: {
      family: '"IBM Plex Mono", monospace',
      size: 11,
      color: theme.inkSoft,
    },
    xaxis: {
      title: { text: axisLabel(xCol), font: { size: 12, color: theme.ink } },
      gridcolor: theme.rule,
      zerolinecolor: theme.rule,
      tickfont: { color: theme.inkSoft },
      automargin: false,
      type: xLog ? ("log" as const) : ("linear" as const),
    },
    yaxis: {
      title: { text: axisLabel(yCol), font: { size: 12, color: theme.ink } },
      gridcolor: theme.rule,
      zerolinecolor: theme.rule,
      tickfont: { color: theme.inkSoft },
      automargin: false,
      type: yLog ? ("log" as const) : ("linear" as const),
    },
    hoverlabel: {
      bgcolor: theme.paper,
      bordercolor: theme.ink,
      font: { color: theme.ink, family: '"IBM Plex Sans", sans-serif' },
    },
    showlegend: false,
  };
}

/**
 * Build a Plotly figure (data + layout) from a config and the run data.
 * Returns an object with the two arrays Plotly expects.
 */
export function buildFigure(
  cfg: PlotConfig,
  runs: RunRow[],
  cols: Record<string, ColumnOption>,
  theme: ThemeColors,
) {
  const xCol = cols[cfg.x];
  const yCol = cols[cfg.y];
  const cCol = cfg.color ? cols[cfg.color] : undefined;

  if (shouldBeHeatmap(cfg, cols)) {
    return buildHeatmap(cfg, runs, xCol, yCol, cCol, theme);
  }

  const allYs = [cfg.y, ...(cfg.extraYs ?? [])].filter(Boolean);
  const isMultiY = allYs.length > 1;
  const groupKey = cfg.groupBy && cols[cfg.groupBy] ? cfg.groupBy : null;
  const grouped = !!groupKey;
  // Color-by is ignored when multi-Y *or* groupBy is in use — both consume
  // the categorical color dimension that continuous color-shading would need.
  const colorActive = !isMultiY && !grouped && !!cfg.color;
  const aggMode = cfg.aggregation ?? "none";
  const aggregating = aggMode !== "none";
  const withBand = aggMode === "mean_band" || aggMode === "median_band";
  // Stash group→color so the same group keeps its color across y series.
  const groupColors = new Map<string, string>();
  const groupOrder: string[] = [];

  let totalPoints = 0;
  const data: unknown[] = [];

  // Plotly dash style per y-series index — used to keep multi-Y readable
  // when group colors already occupy the categorical channel.
  const DASH_BY_Y_IDX = ["solid", "dash", "dot", "dashdot", "longdash"];

  allYs.forEach((yKey, yIdx) => {
    const yColTrace = cols[yKey];

    // Collect per-run points first.
    interface P { x: number; y: number; c: number; uuid: string; g: string }
    const points: P[] = [];
    for (const r of runs) {
      const x = getValue(r, cfg.x);
      const y = getValue(r, yKey);
      if (x === null || y === null) continue;
      const g = grouped && groupKey ? getCategoricalKey(r, groupKey) ?? "—" : "";
      let c = NaN;
      if (colorActive && cfg.color) {
        const cv = getValue(r, cfg.color);
        if (cv !== null) c = cv;
      }
      points.push({ x, y, c, uuid: r.uuid, g });
    }

    // Split into groups (one bucket when not grouping).
    const buckets = new Map<string, P[]>();
    for (const p of points) {
      const arr = buckets.get(p.g) ?? [];
      arr.push(p);
      buckets.set(p.g, arr);
    }
    // Stable group ordering: numeric ascending when all keys parse as numbers,
    // otherwise lexicographic. Cached across y series.
    const orderedGroupKeys = [...buckets.keys()].sort((a, b) => {
      const na = Number(a); const nb = Number(b);
      if (Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
      return a.localeCompare(b);
    });

    orderedGroupKeys.forEach((gKey) => {
      const ps = buckets.get(gKey)!;
      // Sort by x so lines connect left-to-right.
      ps.sort((a, b) => a.x - b.x);
      const xs = ps.map((p) => p.x);
      const ys = ps.map((p) => p.y);
      const cs = colorActive ? ps.map((p) => p.c) : null;
      const customdata = ps.map((p) => p.uuid);

      // Assign palette: grouped → by group key; ungrouped → by y idx.
      let traceColor: string;
      if (grouped) {
        if (!groupColors.has(gKey)) {
          const idx = groupColors.size % TRACE_PALETTE.length;
          groupColors.set(gKey, TRACE_PALETTE[idx]);
          groupOrder.push(gKey);
        }
        traceColor = groupColors.get(gKey)!;
      } else {
        traceColor = TRACE_PALETTE[yIdx % TRACE_PALETTE.length];
      }
      // Dash distinguishes y series when groups already own color.
      const dashStyle = grouped && isMultiY
        ? DASH_BY_Y_IDX[yIdx % DASH_BY_Y_IDX.length]
        : "solid";

      // Trace name
      const gLabel = cols[groupKey ?? ""]?.label ?? "";
      const traceName = grouped
        ? (isMultiY
            ? `${yColTrace?.label ?? yKey} · ${gLabel}=${gKey}`
            : `${gLabel}=${gKey}`)
        : (yColTrace?.label ?? yKey);

      const marker: Record<string, unknown> = {
        size: 8,
        line: { width: 0.5, color: theme.ink },
      };
      if (cs) {
        marker.color = cs;
        marker.colorscale = "Viridis";
        marker.showscale = true;
        marker.colorbar = {
          title: {
            text: axisLabel(cCol),
            side: "right",
            font: { size: 11, color: theme.ink },
          },
          tickfont: { color: theme.inkSoft },
          thickness: 8,
          outlinecolor: theme.rule,
          outlinewidth: 1,
          x: 1.0,
          xanchor: "left",
          len: 0.9,
        };
      } else {
        marker.color = traceColor;
      }

      const hovertemplate =
        `<b>${yColTrace?.label ?? "y"}</b>: %{y}<br>` +
        `<b>${xCol?.label ?? "x"}</b>: %{x}<br>` +
        (grouped ? `<b>${gLabel}</b>: ${gKey}<br>` : "") +
        (cs ? `<b>${cCol?.label ?? "c"}</b>: %{marker.color}<br>` : "") +
        `<span style="font-family:monospace;font-size:11px">%{customdata}</span>` +
        `<extra></extra>`;

      if (aggregating) {
        const agg = aggregateSeries(xs, ys, aggMode);
        // Band traces first (lo, then hi with fill="tonexty") so the line
        // draws on top.
        if (withBand && agg.lo && agg.hi) {
          data.push({
            x: agg.xs, y: agg.lo,
            type: "scatter" as const,
            mode: "lines",
            line: { color: "rgba(0,0,0,0)", width: 0 },
            showlegend: false,
            hoverinfo: "skip",
          });
          data.push({
            x: agg.xs, y: agg.hi,
            type: "scatter" as const,
            mode: "lines",
            line: { color: "rgba(0,0,0,0)", width: 0 },
            fill: "tonexty",
            fillcolor: hexToRgba(traceColor, 0.18),
            showlegend: false,
            hoverinfo: "skip",
          });
        }
        // Central line. Markers only when buckets are sparse — keeps clean
        // lines through dense grids but still reads when there are <8 points.
        const showMarkers = agg.xs.length <= 8;
        data.push({
          x: agg.xs,
          y: agg.ys,
          type: "scatter" as const,
          mode: showMarkers ? "lines+markers" : "lines",
          name: traceName,
          line: { color: traceColor, width: 1.8, dash: dashStyle },
          marker: { size: 7, color: traceColor, line: { width: 0.5, color: theme.ink } },
          customdata: agg.n,
          hovertemplate:
            `<b>${yColTrace?.label ?? "y"}</b>: %{y}<br>` +
            `<b>${xCol?.label ?? "x"}</b>: %{x}<br>` +
            (grouped ? `<b>${gLabel}</b>: ${gKey}<br>` : "") +
            `<b>n</b>: %{customdata}` +
            `<extra></extra>`,
        });
        totalPoints += xs.length;
      } else {
        const mode = inferMode(cfg, xs);
        data.push({
          x: xs,
          y: ys,
          mode,
          type: "scatter" as const,
          name: traceName,
          customdata,
          hovertemplate,
          marker,
          line: { color: traceColor, width: 1.5, dash: dashStyle },
        });
        totalPoints += xs.length;
      }
    });
  });

  // Y-axis label: single trace → its column label; multi-Y → blank (legend conveys it).
  const yLabel = isMultiY ? undefined : yCol;
  const layout = commonLayout(theme, xCol, yLabel, cfg.xLog, cfg.yLog);
  if (colorActive) {
    (layout as { margin: { r: number } }).margin.r = 64;
  }
  // Legend visible whenever we have more than one trace — multi-Y or grouped.
  const showLegend = isMultiY || grouped;
  if (showLegend) {
    (layout as { showlegend: boolean }).showlegend = true;
    // Sit the legend below the plot so it never occludes data. Pinned bottom-
    // center, horizontal, with extra margin.b to make room.
    (layout as { legend?: unknown }).legend = {
      orientation: "h",
      x: 0.5,
      xanchor: "center",
      y: -0.22,
      yanchor: "top",
      bgcolor: "rgba(0,0,0,0)",
      bordercolor: theme.rule,
      borderwidth: 0,
      font: { size: 10.5, color: theme.ink, family: '"IBM Plex Mono", monospace' },
    };
    (layout as { margin: { b: number } }).margin.b = 64;
  }

  return { data, layout, nPoints: totalPoints, colorbarTitle: "" };
}

/**
 * Build a figure with an optional ghost overlay underneath. The ghost is
 * just another buildFigure run; its traces are mutated to a uniform
 * neutral grey at low opacity with dotted lines, so they read as "previous
 * snapshot" without competing with the active palette.
 *
 * Active traces draw on top — ghost traces are inserted first.
 */
export function buildFigureWithGhost(
  cfg: PlotConfig,
  runs: RunRow[],
  cols: Record<string, ColumnOption>,
  theme: ThemeColors,
  ghost?: PlotConfig | null,
) {
  const active = buildFigure(cfg, runs, cols, theme);
  if (!ghost) return active;
  const ghostFig = buildFigure(ghost, runs, cols, theme);

  // Heatmaps overlaid on heatmaps is unreadable; skip ghost when either side
  // would render as a heatmap.
  const activeIsHeat = shouldBeHeatmap(cfg, cols);
  const ghostIsHeat = shouldBeHeatmap(ghost, cols);
  if (activeIsHeat || ghostIsHeat) return active;

  const grey = theme.inkSoft;
  const ghosted: unknown[] = (ghostFig.data as unknown[]).map((t) => {
    const trace = t as Record<string, unknown>;
    // Skip the band traces; they get re-styled below as a single tonexty
    // fill on the muted central line, otherwise the band fights the
    // active plot's own band for visual real estate.
    if (
      trace.fill === "tonexty" ||
      (trace.line as { color?: string } | undefined)?.color === "rgba(0,0,0,0)"
    ) {
      // Drop helper / fill traces — keep ghosts as bare lines for clarity.
      return null;
    }
    const name = trace.name ? `(ghost) ${trace.name}` : "(ghost)";
    return {
      ...trace,
      name,
      // Force a single muted grey across the whole ghost so the active
      // palette stays meaningful. Dotted line distinguishes from active.
      line: { color: grey, width: 1.1, dash: "dot" },
      marker: { color: grey, size: 4, opacity: 0.6 },
      opacity: 0.5,
      showlegend: true,
      legendgroup: `ghost-${trace.legendgroup ?? trace.name ?? "g"}`,
      hovertemplate:
        ((trace.hovertemplate as string | undefined) ?? "") +
        // Hover labels Plotly's "extra" badge — overrides anything the
        // active trace put there so the user can tell which they're on.
        "<extra style='font-style:italic'>ghost</extra>",
    };
  }).filter(Boolean) as unknown[];

  // Inserting ghost traces first means active draws on top.
  const data = [...ghosted, ...(active.data as unknown[])];
  // Active layout wins — its axis titles + legend placement are what the
  // user is editing. Force the legend on so the ghost is labelled.
  const layout = active.layout as Record<string, unknown>;
  (layout as { showlegend?: boolean }).showlegend = true;
  return { ...active, data, nPoints: active.nPoints, ghostNPoints: ghostFig.nPoints };
}

function buildHeatmap(
  cfg: PlotConfig,
  runs: RunRow[],
  xCol: ColumnOption | undefined,
  yCol: ColumnOption | undefined,
  cCol: ColumnOption | undefined,
  theme: ThemeColors,
) {
  // Pivot (x, y) cells → mean of color values. Multiple runs at the same
  // grid cell are averaged; that's what researchers expect for replicate
  // ensembles.
  if (!cfg.color) {
    return { data: [], layout: commonLayout(theme, xCol, yCol), nPoints: 0 };
  }
  const xVals = new Set<number>();
  const yVals = new Set<number>();
  const sum = new Map<string, number>();
  const cnt = new Map<string, number>();
  let nPoints = 0;
  for (const r of runs) {
    const x = getValue(r, cfg.x);
    const y = getValue(r, cfg.y);
    const c = getValue(r, cfg.color);
    if (x === null || y === null || c === null) continue;
    xVals.add(x);
    yVals.add(y);
    const k = `${x}|${y}`;
    sum.set(k, (sum.get(k) ?? 0) + c);
    cnt.set(k, (cnt.get(k) ?? 0) + 1);
    nPoints++;
  }
  const xs = [...xVals].sort((a, b) => a - b);
  const ys = [...yVals].sort((a, b) => a - b);
  const z = ys.map((y) =>
    xs.map((x) => {
      const k = `${x}|${y}`;
      const c = cnt.get(k);
      return c ? (sum.get(k) as number) / c : null;
    }),
  );

  const data = [
    {
      type: "heatmap" as const,
      x: xs,
      y: ys,
      z,
      colorscale: "Viridis",
      colorbar: {
        title: {
          text: axisLabel(cCol),
          side: "right",
          font: { size: 11, color: theme.ink },
        },
        tickfont: { color: theme.inkSoft },
        thickness: 8,
        outlinecolor: theme.rule,
        outlinewidth: 1,
        x: 1.0,
        xanchor: "left",
        len: 0.9,
      },
      hovertemplate:
        `<b>${cCol?.label ?? "c"}</b>: %{z}<br>` +
        `<b>${yCol?.label ?? "y"}</b>: %{y}<br>` +
        `<b>${xCol?.label ?? "x"}</b>: %{x}<extra></extra>`,
    },
  ];
  const layout = commonLayout(theme, xCol, yCol, cfg.xLog, cfg.yLog);
  (layout as { margin: { r: number } }).margin.r = 64;
  return { data, layout, nPoints };
}

// ─── Query filter ────────────────────────────────────────────────────────────

type ParsedTerm =
  | { kind: "cmp"; key: string; op: ">" | ">=" | "<" | "<=" | "==" | "!="; value: number | string }
  | { kind: "substring"; text: string };

export interface FilterParseResult {
  /** Terms to apply (AND-joined). Empty array = match-all. */
  terms: ParsedTerm[];
  /** Human-readable error if the query couldn't be parsed cleanly. */
  error: string | null;
}

/**
 * Parse a filter query. Structured form is comma-separated comparisons:
 *   alpha > 0.5, seed == 1, result.energy < 0.05
 * Bare tokens with no operator fall through to a substring match across the
 * whole run row. Operators: > >= < <= == != = (= is alias for ==).
 */
export function parseFilter(query: string): FilterParseResult {
  const trimmed = query.trim();
  if (!trimmed) return { terms: [], error: null };

  const parts = trimmed
    .split(/,(?![^"]*"$)/) // split on commas (naive, fine for our domain)
    .map((s) => s.trim())
    .filter(Boolean);

  const terms: ParsedTerm[] = [];
  for (const part of parts) {
    const m = part.match(/^(\S+?)\s*(>=|<=|==|!=|>|<|=)\s*(.+)$/);
    if (m) {
      const [, key, opRaw, rawValue] = m;
      const op = opRaw === "=" ? "==" : (opRaw as ParsedTerm extends { kind: "cmp"; op: infer O } ? O : never);
      const num = Number(rawValue.trim());
      const value: number | string = Number.isFinite(num) && rawValue.trim() !== ""
        ? num
        : rawValue.trim().replace(/^['"]|['"]$/g, "");
      terms.push({ kind: "cmp", key, op, value });
    } else {
      // Looks like a stray operator without operand?
      if (/[<>=!]/.test(part)) {
        return {
          terms: [],
          error: `couldn't parse "${part}" — expected "key op value"`,
        };
      }
      terms.push({ kind: "substring", text: part.toLowerCase() });
    }
  }
  return { terms, error: null };
}

function runFieldValue(run: RunRow, key: string): number | string | null | undefined {
  // Try parameters first, then scalars, then a few well-known top-level fields.
  if (key in run.parameters) {
    const v = run.parameters[key];
    return typeof v === "number" || typeof v === "string" ? v : null;
  }
  if (key in run.scalars) return run.scalars[key];
  if (key === "status") return run.status;
  if (key === "uuid") return run.uuid;
  if (key === "id") return run.id;
  if (key === "stale" || key === "is_stale") return run.is_stale ? 1 : 0;
  if (key === "bookmarked") return run.bookmarked ? 1 : 0;
  return undefined;
}

function compare(
  a: number | string | null | undefined,
  op: ">" | ">=" | "<" | "<=" | "==" | "!=",
  b: number | string,
): boolean {
  if (a === undefined || a === null) return false;
  // Numeric comparison when both sides parse to numbers
  if (typeof a === "number" && typeof b === "number") {
    switch (op) {
      case ">":  return a > b;
      case ">=": return a >= b;
      case "<":  return a < b;
      case "<=": return a <= b;
      case "==": return a === b;
      case "!=": return a !== b;
    }
  }
  // String comparison falls back to case-insensitive equality / inequality
  if (op === "==" || op === "!=") {
    const eq = String(a).toLowerCase() === String(b).toLowerCase();
    return op === "==" ? eq : !eq;
  }
  // Lexicographic for ordered ops on strings
  const cmp = String(a).localeCompare(String(b));
  switch (op) {
    case ">":  return cmp > 0;
    case ">=": return cmp >= 0;
    case "<":  return cmp < 0;
    case "<=": return cmp <= 0;
  }
  return false;
}

/**
 * Apply a parsed filter to a run set. Empty terms array matches everything;
 * AND across all terms; substring terms scan the full row.
 */
export function filterRuns(runs: RunRow[], terms: ParsedTerm[]): RunRow[] {
  if (terms.length === 0) return runs;
  return runs.filter((r) => {
    for (const t of terms) {
      if (t.kind === "cmp") {
        if (!compare(runFieldValue(r, t.key), t.op, t.value)) return false;
      } else {
        const hay = [
          r.uuid,
          r.status,
          Object.entries(r.parameters).map(([k, v]) => `${k}=${v}`).join(" "),
          Object.entries(r.scalars).map(([k, v]) => `${k}=${v}`).join(" "),
          r.notes ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(t.text)) return false;
      }
    }
    return true;
  });
}

/** Convenience wrapper preserving the old single-call shape used by PlotCard. */
export function filterRunsByQuery(runs: RunRow[], query: string): RunRow[] {
  return filterRuns(runs, parseFilter(query).terms);
}
