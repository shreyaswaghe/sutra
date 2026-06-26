import { useEffect, useMemo, useRef, useState } from "react";
import Plotly from "plotly.js-cartesian-dist-min";
import createPlotComponent from "react-plotly.js/factory";
import { useTheme } from "@/lib/theme";
import {
  buildFigureWithGhost,
  filterRuns,
  parseFilter,
  resolveKind,
  type AggregationMode,
  type ColumnOption,
  type PlotConfig,
  type PlotKind,
  type ThemeColors,
} from "@/lib/plot";
import type { RunRow } from "@/lib/api";
import { cn } from "@/lib/utils";

// Use the min bundle (cuts ~2MB off the page) and lazy-load via the parent's
// Suspense boundary.
const Plot = createPlotComponent(Plotly);

interface PlotCardProps {
  config: PlotConfig;
  runs: RunRow[];
  cols: ColumnOption[];
  onChange: (next: PlotConfig) => void;
  onRemove: () => void;
  /** Optional ghost overlay — a pinned PlotConfig drawn underneath the
   *  active plot in muted grey so the user can A/B against a baseline. */
  ghost?: PlotConfig | null;
}

const KIND_OPTIONS: { value: PlotKind; label: string }[] = [
  { value: "auto",    label: "auto" },
  { value: "scatter", label: "scatter" },
  { value: "line",    label: "line" },
  { value: "heatmap", label: "heatmap" },
];

const MAX_EXTRA_YS = 3;
// Heights tuned so even S is comfortably readable on its own — each card is
// a standalone figure with chrome, not a trellis cell. Real facet/subplot
// support is tracked in plans/ui_delight_ideas.md.
const HEIGHT_PX: Record<NonNullable<PlotConfig["height"]>, number> = {
  S: 260,
  M: 340,
  L: 480,
};

export function PlotCard({
  config,
  runs,
  cols,
  onChange,
  onRemove,
  ghost,
}: PlotCardProps) {
  const colsByKey = useMemo(() => {
    const map: Record<string, ColumnOption> = {};
    for (const c of cols) map[c.key] = c;
    return map;
  }, [cols]);

  const colors = useThemeColors();
  const parsed = useMemo(
    () => parseFilter(config.filter ?? ""),
    [config.filter],
  );
  const filteredRuns = useMemo(
    () => (parsed.error ? runs : filterRuns(runs, parsed.terms)),
    [runs, parsed],
  );
  const figure = useMemo(
    () => buildFigureWithGhost(config, filteredRuns, colsByKey, colors, ghost ?? null),
    [config, filteredRuns, colsByKey, colors, ghost],
  );
  const resolvedKind = useMemo(
    () => resolveKind(config, filteredRuns, colsByKey),
    [config, filteredRuns, colsByKey],
  );

  const plotRef = useRef<Plotly.PlotlyHTMLElement | null>(null);
  const [exportMenu, setExportMenu] = useState(false);

  function autoTitle(): string {
    const xLabel = colsByKey[config.x]?.label ?? "x";
    const ys = [config.y, ...(config.extraYs ?? [])]
      .map((k) => colsByKey[k]?.label ?? k);
    if (ys.length > 1) return `${ys.join(", ")} vs ${xLabel}`;
    return `${ys[0]} vs ${xLabel}`;
  }
  const titleText = config.title?.trim() || autoTitle();

  function exportAs(format: "svg" | "png") {
    if (!plotRef.current) return;
    Plotly.downloadImage(plotRef.current, {
      format,
      filename: titleText.replace(/[^a-z0-9._-]/gi, "_"),
      width: 900,
      height: 600,
    });
    setExportMenu(false);
  }

  const colorOption: { key: string; label: string } = config.color
    ? { key: config.color, label: colsByKey[config.color]?.label ?? config.color }
    : { key: "", label: "none" };

  const height = HEIGHT_PX[config.height ?? "M"];
  const extraYs = config.extraYs ?? [];
  const isMultiY = extraYs.length > 0;

  function addExtraY() {
    if (extraYs.length >= MAX_EXTRA_YS) return;
    // Suggest the next scalar not already in use.
    const used = new Set([config.y, ...extraYs]);
    const next = cols.find((c) => c.kind === "scalar" && !used.has(c.key)) ?? cols[0];
    onChange({ ...config, extraYs: [...extraYs, next.key] });
  }
  function setExtraY(i: number, v: string) {
    const next = [...extraYs];
    next[i] = v;
    onChange({ ...config, extraYs: next });
  }
  function removeExtraY(i: number) {
    onChange({ ...config, extraYs: extraYs.filter((_, idx) => idx !== i) });
  }

  const filterActive = !!config.filter && config.filter.trim() !== "";
  const filterDropped = runs.length - filteredRuns.length;
  const filterError = parsed.error;

  return (
    <div className="border border-rule bg-paper">
      <header className="px-3 py-1.5 border-b border-rule bg-paper-2/40">
        <div className="flex items-baseline gap-2">
          <div className="flex-1 min-w-0">
            <TitleInput
              value={config.title ?? ""}
              placeholder={autoTitle()}
              onChange={(t) => onChange({ ...config, title: t })}
            />
          </div>
        </div>
        {/* Row 1 — axes, kind, count, export, remove */}
        <div className="flex items-center gap-2 flex-wrap mt-1">
          <AxisSelect
            label="y"
            value={config.y}
            options={cols}
            onChange={(y) => onChange({ ...config, y })}
          />
          {extraYs.map((ey, i) => (
            <ExtraYChip
              key={i}
              value={ey}
              options={cols}
              onChange={(v) => setExtraY(i, v)}
              onRemove={() => removeExtraY(i)}
            />
          ))}
          {extraYs.length < MAX_EXTRA_YS && (
            <button
              onClick={addExtraY}
              className="mono text-[10.5px] uppercase tracking-wider border border-rule h-6 px-1.5 text-ink-fade hover:text-ink hover:border-ink-soft leading-none transition-colors"
              title="Add another y series"
            >
              + y
            </button>
          )}
          <span className="mono text-[11px] text-ink-fade">vs</span>
          <AxisSelect
            label="x"
            value={config.x}
            options={cols}
            onChange={(x) => onChange({ ...config, x })}
          />
          {!isMultiY && (
            <AxisSelect
              label="c"
              value={colorOption.key}
              options={cols}
              allowNone
              noneLabel="—"
              onChange={(c) => onChange({ ...config, color: c || null })}
            />
          )}
          <KindSelect
            value={config.kind}
            resolved={resolvedKind}
            onChange={(kind) => onChange({ ...config, kind })}
          />
          <span className="ml-auto mono text-[10.5px] text-ink-fade tabular">
            {figure.nPoints} pts
          </span>
          <HeightSelect
            value={config.height ?? "M"}
            onChange={(h) => onChange({ ...config, height: h })}
          />
          <ExportMenu
            open={exportMenu}
            setOpen={setExportMenu}
            onExport={exportAs}
          />
          <button
            onClick={onRemove}
            className="ml-0.5 mono text-[14px] text-ink-fade hover:text-accent leading-none"
            title="Remove plot"
            aria-label="Remove plot"
          >
            ×
          </button>
        </div>
        {/* Row 2 — log scales, filter */}
        <div className="flex items-center gap-3 mt-1.5">
          <LogToggle
            xLog={!!config.xLog}
            yLog={!!config.yLog}
            onChange={(p) => onChange({ ...config, ...p })}
          />
          <FilterInput
            value={config.filter ?? ""}
            onChange={(filter) => onChange({ ...config, filter })}
            dropped={filterActive ? filterDropped : 0}
            error={filterError}
            active={filterActive}
          />
        </div>
        {/* Row 3 — group + aggregation. Heatmap already aggregates per cell, so
            these controls are meaningless there and stay hidden. */}
        {config.kind !== "heatmap" && (
          <div className="flex items-center gap-3 mt-1.5">
            <AxisSelect
              label="group"
              value={config.groupBy ?? ""}
              options={cols}
              allowNone
              noneLabel="—"
              onChange={(g) => onChange({ ...config, groupBy: g || null })}
            />
            <AggregationSelect
              value={config.aggregation ?? "none"}
              onChange={(a) => onChange({ ...config, aggregation: a })}
            />
          </div>
        )}
      </header>
      <div style={{ height }}>
        {figure.nPoints === 0 ? (
          <div className="h-full flex items-center justify-center text-[12px] text-ink-fade italic">
            no numeric points for this configuration
          </div>
        ) : (
          <Plot
            data={figure.data as unknown as Plotly.Data[]}
            layout={figure.layout as unknown as Partial<Plotly.Layout>}
            config={{
              displaylogo: false,
              responsive: true,
              displayModeBar: false,
            }}
            style={{ width: "100%", height: "100%" }}
            useResizeHandler
            onInitialized={(_fig, gd) => {
              plotRef.current = gd as Plotly.PlotlyHTMLElement;
            }}
            onUpdate={(_fig, gd) => {
              plotRef.current = gd as Plotly.PlotlyHTMLElement;
            }}
          />
        )}
      </div>
    </div>
  );
}

// ─── Title input ─────────────────────────────────────────────────────────────

function TitleInput({
  value,
  placeholder,
  onChange,
}: {
  value: string;
  placeholder: string;
  onChange: (v: string) => void;
}) {
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      spellCheck={false}
      className={cn(
        "block w-full bg-transparent border-none outline-none leading-tight",
        "serif text-[14px] font-semibold text-ink",
        "placeholder:font-normal placeholder:italic placeholder:text-ink-fade",
        "focus:bg-paper-2/40 px-1 -mx-1 transition-colors",
      )}
      title="Plot title — used for exports. Leave empty for auto."
    />
  );
}

// ─── Height select ──────────────────────────────────────────────────────────

function HeightSelect({
  value,
  onChange,
}: {
  value: NonNullable<PlotConfig["height"]>;
  onChange: (v: NonNullable<PlotConfig["height"]>) => void;
}) {
  const options: NonNullable<PlotConfig["height"]>[] = ["S", "M", "L"];
  return (
    <div className="flex items-stretch border border-rule mono text-[10.5px] leading-none">
      {options.map((h, i) => (
        <button
          key={h}
          onClick={() => onChange(h)}
          className={cn(
            "px-1.5 py-0.5 transition-colors w-5 text-center",
            i > 0 && "border-l border-rule",
            value === h
              ? "bg-paper-2 text-ink"
              : "text-ink-fade hover:text-ink",
          )}
          title={`Plot height: ${h === "S" ? "small" : h === "M" ? "medium" : "large"}`}
        >
          {h}
        </button>
      ))}
    </div>
  );
}

// ─── Pickers ────────────────────────────────────────────────────────────────

function AxisSelect({
  label,
  value,
  options,
  onChange,
  allowNone = false,
  noneLabel = "none",
}: {
  label: string;
  value: string;
  options: ColumnOption[];
  onChange: (v: string) => void;
  allowNone?: boolean;
  noneLabel?: string;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 mono text-[11px]">
      <span className="text-ink-fade uppercase tracking-wider">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          "bg-paper border border-rule px-1.5 py-0.5 text-ink",
          "hover:border-ink-soft focus:border-accent outline-none",
          "tabular leading-none",
        )}
      >
        {allowNone && <option value="">{noneLabel}</option>}
        {options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.kind === "param" ? "p · " : "θ · "}
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Compact chip for an additional Y series. Shows just the column label —
 *  no "y2/y3/y4" prefix — and an inline × to remove. Click the label area to
 *  swap the column. */
function ExtraYChip({
  value,
  options,
  onChange,
  onRemove,
}: {
  value: string;
  options: ColumnOption[];
  onChange: (v: string) => void;
  onRemove: () => void;
}) {
  return (
    <span className="inline-flex items-stretch border border-rule mono text-[10.5px] leading-none h-6">
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          "bg-paper-2/40 px-1.5 text-ink outline-none border-none",
          "hover:bg-paper-2 focus:bg-paper-2 transition-colors",
          "appearance-none cursor-pointer pr-3",
        )}
        title="Y series column"
      >
        {options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </select>
      <button
        onClick={onRemove}
        className="border-l border-rule px-1.5 text-ink-fade hover:text-accent hover:bg-paper-2 transition-colors"
        title="Remove this y series"
        aria-label="Remove y series"
      >
        ×
      </button>
    </span>
  );
}

function LogToggle({
  xLog,
  yLog,
  onChange,
}: {
  xLog: boolean;
  yLog: boolean;
  onChange: (patch: { xLog?: boolean; yLog?: boolean }) => void;
}) {
  return (
    <span className="inline-flex items-baseline gap-1.5 mono text-[10.5px] leading-none">
      <span className="text-ink-fade uppercase tracking-wider">log</span>
      <button
        onClick={() => onChange({ xLog: !xLog })}
        className={cn(
          "px-1.5 py-0.5 border transition-colors",
          xLog
            ? "bg-paper-2 text-ink border-ink-soft"
            : "border-rule text-ink-fade hover:text-ink",
        )}
        title="Toggle x-axis log scale"
      >
        x
      </button>
      <button
        onClick={() => onChange({ yLog: !yLog })}
        className={cn(
          "px-1.5 py-0.5 border transition-colors",
          yLog
            ? "bg-paper-2 text-ink border-ink-soft"
            : "border-rule text-ink-fade hover:text-ink",
        )}
        title="Toggle y-axis log scale"
      >
        y
      </button>
    </span>
  );
}

function FilterInput({
  value,
  onChange,
  dropped,
  error,
  active,
}: {
  value: string;
  onChange: (v: string) => void;
  dropped: number;
  error: string | null;
  active: boolean;
}) {
  return (
    <div className="flex-1 min-w-0 max-w-md">
      <label
        className={cn(
          "flex items-center border h-6 px-2 mono text-[11px] transition-colors leading-none",
          error
            ? "border-accent focus-within:border-accent"
            : active
              ? "border-accent/50 focus-within:border-accent"
              : "border-rule focus-within:border-accent",
        )}
      >
        <span className="text-ink-fade mr-2">/</span>
        <input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="Re > 1e5, aoa == 0, status == failed"
          spellCheck={false}
          className="bg-transparent outline-none flex-1 placeholder:text-ink-fade text-ink"
          title={
            "Filter syntax:\n" +
            "  key OP value, comma-separated for AND\n" +
            "  OP ∈ { > >= < <= == != }\n" +
            "  Examples:  alpha > 0.5,  seed == 1,  result.energy < 0.05\n" +
            "  Bare words fall back to substring match (try: completed, failed)"
          }
        />
        {value && (
          <>
            <span
              className={cn(
                "mono text-[10px] tabular ml-2",
                error
                  ? "text-accent"
                  : dropped > 0
                    ? "text-ink-soft"
                    : "text-ink-fade",
              )}
            >
              {error ? "err" : dropped > 0 ? `−${dropped}` : "0"}
            </span>
            <button
              type="button"
              onClick={() => onChange("")}
              className="ml-2 text-ink-fade hover:text-ink"
              aria-label="clear filter"
            >
              ×
            </button>
          </>
        )}
      </label>
      {error && (
        <div className="mono text-[10px] text-accent mt-1 leading-tight">
          {error}
        </div>
      )}
    </div>
  );
}

const AGG_OPTIONS: { value: AggregationMode; label: string; title: string }[] = [
  { value: "none",        label: "raw",   title: "Every run is its own point (no aggregation)" },
  { value: "mean",        label: "μ",     title: "Mean of runs at each x" },
  { value: "median",      label: "med",   title: "Median of runs at each x" },
  { value: "mean_band",   label: "μ±σ",   title: "Mean line ± one standard deviation band" },
  { value: "median_band", label: "med±IQR", title: "Median line + interquartile (p25–p75) band" },
];

function AggregationSelect({
  value,
  onChange,
}: {
  value: AggregationMode;
  onChange: (v: AggregationMode) => void;
}) {
  return (
    <span className="inline-flex items-baseline gap-1.5 mono text-[10.5px] leading-none">
      <span className="text-ink-fade uppercase tracking-wider">agg</span>
      <div className="flex items-stretch border border-rule">
        {AGG_OPTIONS.map((o, i) => (
          <button
            key={o.value}
            onClick={() => onChange(o.value)}
            title={o.title}
            className={cn(
              "px-1.5 py-0.5 transition-colors",
              i > 0 && "border-l border-rule",
              value === o.value
                ? "bg-paper-2 text-ink"
                : "text-ink-fade hover:text-ink",
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
    </span>
  );
}

function KindSelect({
  value,
  resolved,
  onChange,
}: {
  value: PlotKind;
  /** What `auto` actually resolved to with the current data; surfaced as a
   *  trailing `· scatter` annotation on the "auto" button so the user can
   *  tell what they'd be overriding. */
  resolved: "scatter" | "line" | "heatmap";
  onChange: (v: PlotKind) => void;
}) {
  return (
    <div className="flex items-stretch border border-rule mono text-[10.5px] leading-none">
      {KIND_OPTIONS.map((o, i) => (
        <button
          key={o.value}
          onClick={() => onChange(o.value)}
          title={
            o.value === "auto"
              ? `Inferred from data: ${resolved}. Click to keep auto-inference.`
              : `Force the plot to render as ${o.value}.`
          }
          className={cn(
            "px-2 py-0.5 transition-colors",
            i > 0 && "border-l border-rule",
            value === o.value
              ? "bg-paper-2 text-ink"
              : "text-ink-fade hover:text-ink",
          )}
        >
          {o.label}
          {o.value === "auto" && (
            <span className="ml-1 text-ink-fade">· {resolved}</span>
          )}
        </button>
      ))}
    </div>
  );
}

// ─── Export menu ────────────────────────────────────────────────────────────

function ExportMenu({
  open,
  setOpen,
  onExport,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
  onExport: (fmt: "svg" | "png") => void;
}) {
  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    function onDoc(e: MouseEvent) {
      const t = e.target as HTMLElement | null;
      if (!t?.closest("[data-export-menu]")) setOpen(false);
    }
    window.addEventListener("mousedown", onDoc);
    return () => window.removeEventListener("mousedown", onDoc);
  }, [open, setOpen]);

  return (
    <div className="relative" data-export-menu>
      <button
        onClick={() => setOpen(!open)}
        className="mono text-[10.5px] uppercase tracking-wider border border-rule px-1.5 py-0.5 text-ink-soft hover:text-ink hover:border-ink-soft transition-colors leading-none"
        title="Export figure"
      >
        ⤓
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-1 z-10 bg-paper border border-rule min-w-[120px] py-0.5 shadow-sm">
          <ExportItem onClick={() => onExport("svg")}>
            <span className="mono uppercase text-[10.5px] text-ink-fade w-7">svg</span>
            <span>vector</span>
          </ExportItem>
          <ExportItem onClick={() => onExport("png")}>
            <span className="mono uppercase text-[10.5px] text-ink-fade w-7">png</span>
            <span>raster</span>
          </ExportItem>
          <div className="mt-1 pt-1 border-t border-rule px-3 py-1 text-[10.5px] text-ink-fade italic">
            pdf / pgf coming soon
          </div>
        </div>
      )}
    </div>
  );
}

function ExportItem({
  onClick,
  children,
}: {
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className="w-full text-left flex items-center gap-2 px-3 py-1 text-[12px] text-ink hover:bg-paper-2 transition-colors"
    >
      {children}
    </button>
  );
}

// ─── Theme color subscription ───────────────────────────────────────────────

function useThemeColors(): ThemeColors {
  const { theme } = useTheme();
  const [colors, setColors] = useState<ThemeColors>(() => readThemeColors());
  useEffect(() => {
    // Wait a frame so the DOM has finished applying the new theme class
    // before we read computed styles.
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
