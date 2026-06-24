import { useNavigate, useSearch } from "@tanstack/react-router";
import { RunLink } from "@/components/ArtifactLink";
import { useEffect, useMemo, useState } from "react";
import { useSweepVisuals } from "@/lib/queries";
import type { Observable, VisualCell } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Read + write the visual-comparison slice of the sweep page's URL state.
 *  See ArrayOverlayPlot for the matching pattern on its own slice. */
function useVizSearch() {
  const search = useSearch({ from: "/sweeps/$sweepUuid" });
  const navigate = useNavigate({ from: "/sweeps/$sweepUuid" });
  const set = (patch: Partial<{
    vizObs: string | undefined;
    vizRow: string | undefined;
    vizCol: string | undefined;
    vizSlices: Record<string, string | null> | undefined;
    vizFrame: number | undefined;
  }>) => {
    navigate({ search: (prev) => ({ ...prev, ...patch }), replace: true, resetScroll: false });
  };
  return { search, set };
}

/**
 * Comparison grid over an image / image_set observable, laid out by the
 * sweep's two most-varying parameters. Click any cell to enlarge; for
 * image_set observables a single slider scrubs every cell in lockstep.
 */
export function VisualComparisonGrid({
  sweepUuid,
  observables,
}: {
  sweepUuid: string;
  observables: Observable[];
}) {
  const visualObs = useMemo(
    () => observables.filter((o) => o.dtype === "image" || o.dtype === "image_set"),
    [observables],
  );
  const { search, set } = useVizSearch();
  const defaultObs = visualObs[0]?.name ?? null;
  const selected = search.vizObs ?? defaultObs;
  const setSelected = (name: string) => {
    // Picking the default again clears the URL key so the bar stays tidy.
    // Switching observable also resets row/col/slices/frame because they
    // reference the previous observable's parameter taxonomy.
    set({
      vizObs: name === defaultObs ? undefined : name,
      vizRow: undefined,
      vizCol: undefined,
      vizSlices: undefined,
      vizFrame: undefined,
    });
  };

  if (visualObs.length === 0) return null;

  const selectedObs = visualObs.find((o) => o.name === selected) ?? visualObs[0];

  return (
    <section>
      <header className="flex items-baseline gap-2.5 mb-3 pb-1 border-b border-rule">
        <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
          Visual comparison
        </h2>
        <span className="ml-auto text-[11.5px] text-ink-fade italic">
          Thumbnails arranged by parameter point. Click to enlarge.
        </span>
      </header>
      <div className="mb-3 flex items-center gap-2">
        <span className="mono text-[11px] text-ink-fade uppercase tracking-wider">
          observable
        </span>
        <select
          value={selectedObs.name}
          onChange={(e) => setSelected(e.target.value)}
          className="mono text-[12px] bg-paper border border-rule px-2 py-0.5 hover:border-ink-soft focus:border-accent outline-none"
        >
          {visualObs.map((o) => (
            <option key={o.name} value={o.name}>
              {o.dtype === "image_set" ? "set · " : "img · "}
              {o.name}
            </option>
          ))}
        </select>
      </div>
      <GridBody sweepUuid={sweepUuid} observable={selectedObs} />
    </section>
  );
}

function GridBody({
  sweepUuid,
  observable,
}: {
  sweepUuid: string;
  observable: Observable;
}) {
  const { data, isLoading, error } = useSweepVisuals(sweepUuid, observable.name);

  if (isLoading) {
    return (
      <div className="eyebrow text-ink-fade py-4">loading thumbnails…</div>
    );
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-4 mono text-[12px] text-ink">
        Could not load visuals.
      </div>
    );
  }
  if (data.length === 0) {
    return (
      <div className="border border-rule p-4 text-[13px] text-ink-fade italic">
        (no runs recorded this observable)
      </div>
    );
  }

  return <Grid cells={data} observable={observable} />;
}

function Grid({
  cells,
  observable,
}: {
  cells: VisualCell[];
  observable: Observable;
}) {
  const { search, set } = useVizSearch();

  // ── Parameter taxonomy ──────────────────────────────────────────────────
  // Distinct values per parameter, sorted numerically when possible. Used
  // by every downstream control so all of them agree on order.
  const { paramKeys, distinct } = useMemo(() => buildParamIndex(cells), [cells]);

  // ── Axis pickers ────────────────────────────────────────────────────────
  // URL overrides the inferred defaults. We track the inferred values
  // separately so swapping back to them clears the URL keys.
  const inferred = useMemo(() => inferAxes(cells, distinct), [cells, distinct]);
  const rowParam = search.vizRow ?? inferred.rowParam;
  const colParam = search.vizCol ?? inferred.colParam;
  const setRowParam = (p: string | null) =>
    set({ vizRow: p && p !== inferred.rowParam ? p : undefined });
  const setColParam = (p: string | null) =>
    set({ vizCol: p && p !== inferred.colParam ? p : undefined });

  // ── Slice state ─────────────────────────────────────────────────────────
  // Default = each parameter pinned to its first distinct value; URL keys
  // hold only the user's deviations from those defaults so URLs stay short.
  // null = "all" (collisions get an n=K badge).
  const sliceOverrides = search.vizSlices ?? {};
  const slices = useMemo(() => {
    const s: Record<string, string | null> = {};
    for (const p of paramKeys) {
      s[p] = p in sliceOverrides ? sliceOverrides[p] : (distinct[p][0] ?? null);
    }
    return s;
  }, [paramKeys, distinct, sliceOverrides]);
  const setSliceValue = (param: string, v: string | null) => {
    const defaultV = distinct[param][0] ?? null;
    const next: Record<string, string | null> = { ...sliceOverrides };
    if (v === defaultV) delete next[param];
    else next[param] = v;
    set({ vizSlices: Object.keys(next).length > 0 ? next : undefined });
  };

  const otherParams = paramKeys.filter((p) => p !== rowParam && p !== colParam);

  // Apply slice filters first — every non-axis param narrows the cell set.
  const filteredCells = useMemo(() => {
    return cells.filter((c) => {
      for (const p of otherParams) {
        const v = slices[p];
        if (v === null) continue; // "all"
        if (String(c.parameters[p]) !== v) return false;
      }
      return true;
    });
  }, [cells, otherParams, slices]);

  // Axes' available values come from the filtered set so we never render an
  // empty row/column.
  const rows = useMemo(
    () =>
      rowParam ? sortVals(uniqueParamVals(filteredCells, rowParam)) : ["*"],
    [filteredCells, rowParam],
  );
  const cols = useMemo(
    () =>
      colParam ? sortVals(uniqueParamVals(filteredCells, colParam)) : ["*"],
    [filteredCells, colParam],
  );

  // Buckets keyed (rowVal, colVal) → list of cells. With every non-axis
  // param sliced to one value, each bucket holds one cell; when a slice is
  // set to "all" the bucket may hold several and the UI renders an n=K badge.
  const cellsByCoord = useMemo(() => {
    const m = new Map<string, VisualCell[]>();
    for (const c of filteredCells) {
      const r = rowParam ? String(c.parameters[rowParam]) : "*";
      const k = colParam ? String(c.parameters[colParam]) : "*";
      const key = `${r}|${k}`;
      const arr = m.get(key) ?? [];
      arr.push(c);
      m.set(key, arr);
    }
    return m;
  }, [filteredCells, rowParam, colParam]);

  // ── Frame scrubber state (image_set only) ───────────────────────────────
  const isSet = observable.dtype === "image_set";
  const maxFrames = isSet
    ? Math.max(0, ...cells.map((c) => (c.frames?.length ?? 0)))
    : 0;
  const frameIdx = Math.min(search.vizFrame ?? 0, Math.max(0, maxFrames - 1));
  const setFrameIdx = (i: number) =>
    set({ vizFrame: i > 0 ? i : undefined });
  const sampleFrames = isSet
    ? (cells.find((c) => (c.frames?.length ?? 0) === maxFrames)?.frames ?? [])
    : [];

  // Lightbox does NOT own its own frame index — it reads and writes the
  // grid's frameIdx so any frame change there sticks when the lightbox closes.
  const [lightboxCell, setLightboxCell] = useState<VisualCell | null>(null);

  // Keyboard arrow nav. Active across both the grid (when no lightbox) and
  // the lightbox (the lightbox no longer registers its own handler).
  useEffect(() => {
    if (!isSet || maxFrames <= 1) return;
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement | null;
      if (t && /INPUT|TEXTAREA|SELECT/.test(t.tagName)) return;
      if (e.key === "ArrowLeft" && frameIdx > 0) {
        setFrameIdx(frameIdx - 1);
        e.preventDefault();
      } else if (e.key === "ArrowRight" && frameIdx < maxFrames - 1) {
        setFrameIdx(frameIdx + 1);
        e.preventDefault();
      } else if (e.key === "Escape" && lightboxCell) {
        setLightboxCell(null);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isSet, maxFrames, frameIdx, lightboxCell]);

  // Pick the cell with the most frames to populate the filmstrip thumbnails.
  // Every cell contributes the same parameter axis, so this representative
  // strip stands in for "what frame N looks like" across the grid.
  const filmstripCell = useMemo(
    () =>
      cells.find((c) => (c.frames?.length ?? 0) === maxFrames) ?? null,
    [cells, maxFrames],
  );

  return (
    <div className="space-y-3">
      <AxisPickerBar
        paramKeys={paramKeys}
        rowParam={rowParam}
        colParam={colParam}
        onChangeRow={(p) => {
          // Prevent picking the same param for both axes — swap if conflict.
          if (p === colParam) setColParam(rowParam);
          setRowParam(p);
        }}
        onChangeCol={(p) => {
          if (p === rowParam) setRowParam(colParam);
          setColParam(p);
        }}
      />
      {otherParams.length > 0 && (
        <SliceChipsBar
          params={otherParams}
          distinct={distinct}
          slices={slices}
          onChange={setSliceValue}
        />
      )}
      {isSet && maxFrames > 1 && (
        <FrameScrubber
          frameIdx={frameIdx}
          maxFrames={maxFrames}
          frames={sampleFrames}
          filmstripCell={filmstripCell}
          onChange={setFrameIdx}
        />
      )}
      <div className="border border-rule overflow-x-auto">
        <table className="border-collapse">
          <thead>
            <tr>
              <th className="bg-paper-2/40 border-r border-rule p-2 sticky left-0">
                {rowParam && colParam ? (
                  <span className="mono text-[10.5px] text-ink-fade uppercase tracking-wider">
                    {rowParam} ↓ / {colParam} →
                  </span>
                ) : (
                  <span />
                )}
              </th>
              {cols.map((c) => (
                <th
                  key={c}
                  className="bg-paper-2/40 border-r border-rule last:border-r-0 px-2 py-1.5 mono text-[10.5px] text-ink-soft tabular text-left"
                >
                  {colParam ? `${colParam}=${c}` : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r} className="border-t border-rule">
                <th className="bg-paper-2/40 border-r border-rule px-2 py-1.5 mono text-[10.5px] text-ink-soft tabular text-left sticky left-0">
                  {rowParam ? `${rowParam}=${r}` : ""}
                </th>
                {cols.map((c) => {
                  const bucket = cellsByCoord.get(`${r}|${c}`) ?? [];
                  const head = bucket[0];
                  return (
                    <td
                      key={c}
                      className="border-r border-rule last:border-r-0 p-1 align-top"
                    >
                      <Cell
                        cell={head}
                        nMatches={bucket.length}
                        frameIdx={frameIdx}
                        onClick={() => head && setLightboxCell(head)}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {lightboxCell && (
        <Lightbox
          cell={lightboxCell}
          frameIdx={frameIdx}
          observable={observable}
          onChangeFrame={setFrameIdx}
          onClose={() => setLightboxCell(null)}
        />
      )}
    </div>
  );
}

function Cell({
  cell,
  nMatches,
  frameIdx,
  onClick,
}: {
  cell: VisualCell | undefined;
  /** Number of runs the current slice settings collapse to this (row, col).
   *  When > 1 we render the first one with a small "n=K" badge so the
   *  ambiguity is visible — the user can switch a slice from "all" to a
   *  specific value to disambiguate. */
  nMatches: number;
  frameIdx: number;
  onClick: () => void;
}) {
  if (!cell) {
    return (
      <div className="h-[120px] w-[160px] flex items-center justify-center text-ink-fade mono text-[10px] italic">
        —
      </div>
    );
  }
  const resourceUuid =
    cell.dtype === "image_set"
      ? (cell.frames?.[Math.min(frameIdx, (cell.frames?.length ?? 1) - 1)]
          ?.resource_uuid ?? null)
      : cell.resource_uuid;
  if (!resourceUuid) {
    return (
      <div className="h-[120px] w-[160px] flex items-center justify-center text-ink-fade mono text-[10px] italic">
        (no image)
      </div>
    );
  }
  return (
    <button
      onClick={onClick}
      className="block relative h-[120px] w-[160px] bg-paper border border-rule hover:border-ink-soft transition-colors"
      title={`Run ${cell.run_uuid}`}
    >
      <img
        src={`/api/resources/${resourceUuid}/download`}
        alt=""
        className="h-full w-full object-contain"
        loading="lazy"
      />
      {nMatches > 1 && (
        <span
          className="absolute top-1 right-1 mono text-[9.5px] uppercase tracking-wider bg-accent text-paper px-1 leading-tight"
          title={`${nMatches} runs match — set a slice to disambiguate`}
        >
          n={nMatches}
        </span>
      )}
    </button>
  );
}

// ─── Param controls ──────────────────────────────────────────────────────────

function AxisPickerBar({
  paramKeys,
  rowParam,
  colParam,
  onChangeRow,
  onChangeCol,
}: {
  paramKeys: string[];
  rowParam: string | null;
  colParam: string | null;
  onChangeRow: (p: string | null) => void;
  onChangeCol: (p: string | null) => void;
}) {
  return (
    <div className="flex items-center gap-4 flex-wrap">
      <ParamAxisSelect
        label="rows"
        value={rowParam}
        options={paramKeys}
        onChange={onChangeRow}
      />
      <ParamAxisSelect
        label="cols"
        value={colParam}
        options={paramKeys}
        onChange={onChangeCol}
      />
    </div>
  );
}

function ParamAxisSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string | null;
  options: string[];
  onChange: (v: string | null) => void;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 mono text-[11px]">
      <span className="text-ink-fade uppercase tracking-wider">{label}</span>
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
        className="bg-paper border border-rule px-1.5 py-0.5 text-ink hover:border-ink-soft focus:border-accent outline-none tabular leading-none"
      >
        <option value="">—</option>
        {options.map((p) => (
          <option key={p} value={p}>
            {p}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Per-param segmented control for the unused parameter dimensions. Each
 *  strip has an "all" entry that lets cells collide (shown via n=K badge)
 *  and one entry per distinct value of that parameter. */
function SliceChipsBar({
  params,
  distinct,
  slices,
  onChange,
}: {
  params: string[];
  distinct: Record<string, string[]>;
  slices: Record<string, string | null>;
  onChange: (param: string, value: string | null) => void;
}) {
  return (
    <div className="flex flex-col gap-1.5 border border-rule px-3 py-2 bg-paper-2/30">
      <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
        slice
      </span>
      <div className="flex items-center gap-x-4 gap-y-2 flex-wrap">
        {params.map((p) => {
          const current = slices[p] ?? null;
          const vals = distinct[p] ?? [];
          return (
            <div key={p} className="inline-flex items-center gap-1.5">
              <span className="mono text-[11px] text-ink-soft tabular">
                {p}
              </span>
              <div className="flex items-stretch border border-rule mono text-[10.5px] leading-none">
                <SliceChip
                  active={current === null}
                  onClick={() => onChange(p, null)}
                  title="Include every value of this parameter (cells may collide)"
                >
                  all
                </SliceChip>
                {vals.map((v) => (
                  <SliceChip
                    key={v}
                    active={current === v}
                    onClick={() => onChange(p, v)}
                  >
                    {v}
                  </SliceChip>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function SliceChip({
  active,
  onClick,
  title,
  children,
}: {
  active: boolean;
  onClick: () => void;
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      title={title}
      className={cn(
        "px-1.5 py-0.5 border-l border-rule first:border-l-0 transition-colors tabular",
        active
          ? "bg-paper-2 text-ink"
          : "text-ink-fade hover:text-ink hover:bg-paper-2/50",
      )}
    >
      {children}
    </button>
  );
}

/**
 * Frame scrubber across all cells in lockstep. For small frame counts
 * (≤ FILMSTRIP_CAP) we render a visual filmstrip — actual thumbnails from
 * one representative cell. The user sees what each frame *looks* like and
 * picks by image, not by label. Larger frame counts fall back to a slider
 * since a 50-frame filmstrip would scroll unmanageably.
 *
 * Arrow ← / → at the page level steps frames; the parent owns that listener.
 */
const FILMSTRIP_CAP = 16;

function FrameScrubber({
  frameIdx,
  maxFrames,
  frames,
  filmstripCell,
  onChange,
}: {
  frameIdx: number;
  maxFrames: number;
  frames: { index: number; label: string | null }[];
  filmstripCell: VisualCell | null;
  onChange: (i: number) => void;
}) {
  const idx = Math.min(frameIdx, maxFrames - 1);
  const filmstripFrames = filmstripCell?.frames ?? [];
  const useFilmstrip = maxFrames <= FILMSTRIP_CAP && filmstripFrames.length > 0;
  const currentLabel = frames[idx]?.label ?? null;

  return (
    <div className="border border-rule bg-paper-2/30">
      <div className="flex items-center gap-3 px-3 py-1.5 border-b border-rule">
        <span className="mono text-[10.5px] uppercase tracking-wider text-ink-fade whitespace-nowrap">
          frame
        </span>
        <span className="mono text-[11px] text-ink tabular whitespace-nowrap">
          {idx + 1} / {maxFrames}
          {currentLabel ? ` · ${currentLabel}` : ""}
        </span>
        <span className="ml-auto mono text-[10px] text-ink-fade tabular whitespace-nowrap">
          ← / → to step
        </span>
      </div>
      {useFilmstrip ? (
        <div className="flex gap-1 p-1.5 overflow-x-auto">
          {filmstripFrames.map((f, i) => (
            <button
              key={f.index}
              onClick={() => onChange(i)}
              className={cn(
                "flex-none flex flex-col items-center gap-0.5 p-1 border transition-colors",
                i === idx
                  ? "border-accent bg-paper"
                  : "border-rule hover:border-ink-soft bg-paper/60",
              )}
              title={f.label ?? `frame ${i + 1}`}
            >
              <img
                src={f.resource_uuid ? `/api/resources/${f.resource_uuid}/download` : ""}
                alt=""
                className={cn(
                  "block h-12 w-16 object-contain bg-paper transition-opacity",
                  i === idx ? "opacity-100" : "opacity-60 hover:opacity-100",
                )}
                loading="lazy"
              />
              <span
                className={cn(
                  "mono text-[9.5px] tabular leading-none",
                  i === idx ? "text-ink" : "text-ink-fade",
                )}
              >
                {f.label ?? `#${i + 1}`}
              </span>
            </button>
          ))}
        </div>
      ) : (
        <div className="px-3 py-2">
          <input
            type="range"
            min={0}
            max={maxFrames - 1}
            value={idx}
            onChange={(e) => onChange(Number(e.target.value))}
            className="w-full accent-accent"
          />
        </div>
      )}
    </div>
  );
}

function Lightbox({
  cell,
  frameIdx,
  observable,
  onChangeFrame,
  onClose,
}: {
  cell: VisualCell;
  frameIdx: number;
  observable: Observable;
  onChangeFrame: (i: number) => void;
  onClose: () => void;
}) {
  const isSet = observable.dtype === "image_set";
  const frames = cell.frames ?? [];
  const n = isSet ? frames.length : 1;
  const idx = Math.max(0, Math.min(frameIdx, n - 1));
  const resourceUuid = isSet ? frames[idx]?.resource_uuid : cell.resource_uuid;
  const frameLabel = isSet ? frames[idx]?.label : null;

  // The grid owns the global keyboard listener (← / → / Esc); the lightbox
  // just renders the current shared frame and clickable controls.

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-6"
      onClick={onClose}
    >
      <div
        className="bg-paper border border-rule max-w-[90vw] max-h-[90vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-baseline gap-3 border-b border-rule px-4 py-2">
          <h3 className="serif text-[14px] font-semibold text-ink">
            {observable.name}
          </h3>
          <span className="mono text-[11px] text-ink-soft tabular">
            {Object.entries(cell.parameters)
              .map(([k, v]) => `${k}=${v}`)
              .join(" · ")}
          </span>
          <RunLink
            uuid={cell.run_uuid}
            className="mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
          >
            open run ↗
          </RunLink>
          <button
            onClick={onClose}
            className="ml-auto mono text-[12px] text-ink-fade hover:text-accent"
            aria-label="Close"
          >
            ×
          </button>
        </header>
        <div className="flex-1 overflow-auto p-4 flex items-center justify-center">
          {resourceUuid ? (
            <img
              src={`/api/resources/${resourceUuid}/download`}
              alt=""
              className="max-w-full max-h-[70vh] object-contain"
            />
          ) : (
            <div className="text-ink-fade italic">(no image)</div>
          )}
        </div>
        {isSet && n > 1 && (
          <footer className="border-t border-rule px-4 py-2 flex items-center gap-3">
            <button
              onClick={() => onChangeFrame(Math.max(0, idx - 1))}
              disabled={idx === 0}
              className={cn(
                "mono text-[11px] uppercase tracking-wider border border-rule px-2 h-7 transition-colors",
                idx === 0
                  ? "text-ink-fade/40 cursor-not-allowed"
                  : "text-ink-soft hover:text-ink hover:border-ink-soft",
              )}
            >
              ← prev
            </button>
            <input
              type="range"
              min={0}
              max={n - 1}
              value={idx}
              onChange={(e) => onChangeFrame(Number(e.target.value))}
              className="flex-1 accent-accent"
            />
            <button
              onClick={() => onChangeFrame(Math.min(n - 1, idx + 1))}
              disabled={idx === n - 1}
              className={cn(
                "mono text-[11px] uppercase tracking-wider border border-rule px-2 h-7 transition-colors",
                idx === n - 1
                  ? "text-ink-fade/40 cursor-not-allowed"
                  : "text-ink-soft hover:text-ink hover:border-ink-soft",
              )}
            >
              next →
            </button>
            <span className="mono text-[11px] text-ink tabular whitespace-nowrap">
              {idx + 1} / {n}
              {frameLabel ? ` · ${frameLabel}` : ""}
            </span>
          </footer>
        )}
      </div>
    </div>
  );
}

// ─── Parameter index helpers ─────────────────────────────────────────────────

/** Walk every cell once and produce: param names + sorted distinct values
 *  per parameter. Numbers sort numerically when both endpoints parse. */
function buildParamIndex(cells: VisualCell[]): {
  paramKeys: string[];
  distinct: Record<string, string[]>;
} {
  const paramKeys =
    cells.length > 0 ? Object.keys(cells[0].parameters ?? {}) : [];
  const sets: Record<string, Set<string>> = {};
  for (const k of paramKeys) sets[k] = new Set<string>();
  for (const c of cells) {
    for (const k of paramKeys) sets[k].add(String(c.parameters[k]));
  }
  const distinct: Record<string, string[]> = {};
  for (const k of paramKeys) distinct[k] = sortVals([...sets[k]]);
  return { paramKeys, distinct };
}

function sortVals(values: string[]): string[] {
  return [...values].sort((a, b) => {
    const na = Number(a);
    const nb = Number(b);
    if (Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
    return a.localeCompare(b);
  });
}

function uniqueParamVals(cells: VisualCell[], param: string): string[] {
  const s = new Set<string>();
  for (const c of cells) s.add(String(c.parameters[param]));
  return [...s];
}

/** Choose the two parameter axes for the grid's initial layout — the ones
 *  with the most distinct values. Degenerate (single-value) parameters
 *  never become an axis on first load. The user can override via the axis
 *  pickers. */
function inferAxes(
  cells: VisualCell[],
  distinct: Record<string, string[]>,
): { rowParam: string | null; colParam: string | null } {
  if (cells.length === 0) return { rowParam: null, colParam: null };
  const paramKeys = Object.keys(distinct);
  const ranked = [...paramKeys].sort((a, b) => {
    const d = distinct[b].length - distinct[a].length;
    return d !== 0 ? d : a.localeCompare(b);
  });
  const usable = ranked.filter((k) => distinct[k].length > 1);
  if (usable.length === 0) return { rowParam: null, colParam: null };
  if (usable.length === 1) return { rowParam: null, colParam: usable[0] };
  return { rowParam: usable[0], colParam: usable[1] };
}
