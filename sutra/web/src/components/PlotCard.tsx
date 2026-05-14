import { useEffect, useMemo, useRef, useState } from "react";
import Plotly from "plotly.js-dist-min";
import createPlotComponent from "react-plotly.js/factory";
import { useTheme } from "@/lib/theme";
import {
  buildFigure,
  filterRuns,
  parseFilter,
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
}

const KIND_OPTIONS: { value: PlotKind; label: string }[] = [
  { value: "auto",    label: "auto" },
  { value: "scatter", label: "scatter" },
  { value: "line",    label: "line" },
  { value: "heatmap", label: "heatmap" },
];

export function PlotCard({ config, runs, cols, onChange, onRemove }: PlotCardProps) {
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
    () => buildFigure(config, filteredRuns, colsByKey, colors),
    [config, filteredRuns, colsByKey, colors],
  );

  const plotRef = useRef<Plotly.PlotlyHTMLElement | null>(null);
  const [exportMenu, setExportMenu] = useState(false);

  function exportAs(format: "svg" | "png") {
    if (!plotRef.current) return;
    const xCol = colsByKey[config.x]?.label ?? "x";
    const yCol = colsByKey[config.y]?.label ?? "y";
    Plotly.downloadImage(plotRef.current, {
      format,
      filename: `${yCol}_vs_${xCol}`.replace(/[^a-z0-9._-]/gi, "_"),
      width: 900,
      height: 600,
    });
    setExportMenu(false);
  }

  const colorOption: { key: string; label: string } = config.color
    ? { key: config.color, label: colsByKey[config.color]?.label ?? config.color }
    : { key: "", label: "none" };

  const filterActive = !!config.filter && config.filter.trim() !== "";
  const filterDropped = runs.length - filteredRuns.length;
  const filterError = parsed.error;

  return (
    <div className="border border-rule bg-paper">
      <header className="px-3 py-1.5 border-b border-rule bg-paper-2/40">
        {/* Row 1 — axes, kind, count, export, remove */}
        <div className="flex items-center gap-2 flex-wrap">
          <AxisSelect
            label="y"
            value={config.y}
            options={cols}
            onChange={(y) => onChange({ ...config, y })}
          />
          <span className="mono text-[11px] text-ink-fade">vs</span>
          <AxisSelect
            label="x"
            value={config.x}
            options={cols}
            onChange={(x) => onChange({ ...config, x })}
          />
          <AxisSelect
            label="c"
            value={colorOption.key}
            options={cols}
            allowNone
            noneLabel="—"
            onChange={(c) => onChange({ ...config, color: c || null })}
          />
          <KindSelect
            value={config.kind}
            onChange={(kind) => onChange({ ...config, kind })}
          />
          <span className="ml-auto mono text-[10.5px] text-ink-fade tabular">
            {figure.nPoints} pts
          </span>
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
      </header>
      <div className="h-[260px]">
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
            "  Examples:  Re > 1e5,  aoa == 0,  result.Cd < 0.05\n" +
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

function KindSelect({
  value,
  onChange,
}: {
  value: PlotKind;
  onChange: (v: PlotKind) => void;
}) {
  return (
    <div className="flex items-stretch border border-rule mono text-[10.5px] leading-none">
      {KIND_OPTIONS.map((o, i) => (
        <button
          key={o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            "px-2 py-0.5 transition-colors",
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
