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

export interface PlotConfig {
  id: string;
  x: string;        // column key
  y: string;        // primary y series
  /** Additional y series rendered on the same axes. Each gets a palette color. */
  extraYs?: string[];
  /** Optional third column. Drives marker color, or for heatmaps the cell value.
   *  Ignored when extraYs is non-empty (palette takes priority). */
  color?: string | null;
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
  // Color-by is ignored when multi-Y is in use — the palette dimension wins.
  const colorActive = !isMultiY && !!cfg.color;

  let totalPoints = 0;
  const data: unknown[] = [];

  allYs.forEach((yKey, idx) => {
    const yColTrace = cols[yKey];
    const xs: number[] = [];
    const ys: number[] = [];
    const cs: number[] = [];
    const customdata: string[] = [];
    for (const r of runs) {
      const x = getValue(r, cfg.x);
      const y = getValue(r, yKey);
      if (x === null || y === null) continue;
      xs.push(x);
      ys.push(y);
      customdata.push(r.uuid);
      if (colorActive && cfg.color) {
        const c = getValue(r, cfg.color);
        cs.push(c ?? NaN);
      }
    }
    const sortIdx = xs.map((_, i) => i).sort((a, b) => xs[a] - xs[b]);
    const sortedX = sortIdx.map((i) => xs[i]);
    const sortedY = sortIdx.map((i) => ys[i]);
    const sortedCd = sortIdx.map((i) => customdata[i]);
    const sortedC = colorActive ? sortIdx.map((i) => cs[i]) : null;

    const mode = inferMode(cfg, sortedX);
    const traceColor = TRACE_PALETTE[idx % TRACE_PALETTE.length];

    const marker: Record<string, unknown> = {
      size: 8,
      line: { width: 0.5, color: theme.ink },
    };
    if (sortedC) {
      marker.color = sortedC;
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
      (sortedC ? `<b>${cCol?.label ?? "c"}</b>: %{marker.color}<br>` : "") +
      `<span style="font-family:monospace;font-size:11px">%{customdata}</span>` +
      `<extra></extra>`;

    data.push({
      x: sortedX,
      y: sortedY,
      mode,
      type: "scatter" as const,
      name: yColTrace?.label ?? yKey,
      customdata: sortedCd,
      hovertemplate,
      marker,
      line: { color: traceColor, width: 1.5 },
    });
    totalPoints += sortedX.length;
  });

  // Y-axis label: single trace → its column label; multi-Y → blank (legend conveys it).
  const yLabel = isMultiY ? undefined : yCol;
  const layout = commonLayout(theme, xCol, yLabel, cfg.xLog, cfg.yLog);
  if (colorActive) {
    (layout as { margin: { r: number } }).margin.r = 64;
  }
  if (isMultiY) {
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
 *   Re > 1e5, aoa == 0, result.Cd < 0.05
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
