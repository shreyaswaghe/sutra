import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";

export type TableDensity = "compact" | "dense";

/** Vertical row padding per density. compact = default; dense is for when
 *  you want to fit as many rows on screen as possible. */
export const TABLE_DENSITY_PY: Record<TableDensity, string> = {
  compact: "py-1",
  dense: "py-px",
};

interface Col {
  key: string;
  label: string;
  /** Group label shown above this column in the picker (e.g. "params",
   *  "scalars"). Optional — ungrouped columns sit at the top. */
  group?: string;
}

/** Density toggle + column-visibility picker. Used by every row table in
 *  the app. State is owned by the parent (URL-driven) so the controls are
 *  shareable. */
export function TableControls({
  density,
  onChangeDensity,
  cols,
  hidden,
  onToggleColumn,
  /** Optional reset to "show all columns". */
  onShowAll,
  /** Optional "hide every column in the supplied list". */
  onHideAll,
}: {
  density: TableDensity;
  onChangeDensity: (d: TableDensity) => void;
  cols: Col[];
  hidden: Set<string>;
  onToggleColumn: (key: string) => void;
  onShowAll?: () => void;
  onHideAll?: (keys: string[]) => void;
}) {
  return (
    <div className="flex items-center gap-3 flex-wrap">
      <ColumnPicker
        cols={cols}
        hidden={hidden}
        onToggle={onToggleColumn}
        onShowAll={onShowAll}
        onHideAll={onHideAll}
      />
      <DensitySelect value={density} onChange={onChangeDensity} />
    </div>
  );
}

function DensitySelect({
  value,
  onChange,
}: {
  value: TableDensity;
  onChange: (v: TableDensity) => void;
}) {
  const opts: TableDensity[] = ["compact", "dense"];
  return (
    <div className="inline-flex border border-rule mono text-[10.5px] leading-none">
      {opts.map((o, i) => (
        <button
          key={o}
          onClick={() => onChange(o)}
          className={cn(
            "px-2 py-0.5 transition-colors",
            i > 0 && "border-l border-rule",
            value === o ? "bg-paper-2 text-ink" : "text-ink-fade hover:text-ink",
          )}
          title={o === "compact" ? "Compact rows (default)" : "Dense rows"}
        >
          {o}
        </button>
      ))}
    </div>
  );
}

function ColumnPicker({
  cols,
  hidden,
  onToggle,
  onShowAll,
  onHideAll,
}: {
  cols: Col[];
  hidden: Set<string>;
  onToggle: (key: string) => void;
  onShowAll?: () => void;
  onHideAll?: (keys: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const filtered = useMemo(() => {
    const qq = q.trim().toLowerCase();
    if (!qq) return cols;
    return cols.filter(
      (c) =>
        c.label.toLowerCase().includes(qq) || c.key.toLowerCase().includes(qq),
    );
  }, [cols, q]);

  // Group filtered cols by their `group` field so "p:Re" rows stack under
  // "params" and obs under "scalars". null group renders first, label-less.
  const groups = useMemo(() => {
    const m = new Map<string | undefined, Col[]>();
    for (const c of filtered) {
      const arr = m.get(c.group) ?? [];
      arr.push(c);
      m.set(c.group, arr);
    }
    return [...m.entries()];
  }, [filtered]);

  const nHidden = hidden.size;

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "mono text-[10.5px] uppercase tracking-wider border h-6 px-2 inline-flex items-center gap-1.5 leading-none transition-colors",
          nHidden > 0
            ? "bg-paper-2 text-ink border-ink-soft"
            : "border-rule text-ink-fade hover:text-ink hover:border-ink-soft",
        )}
        title="Show / hide columns"
      >
        columns
        {nHidden > 0 && (
          <span className="text-accent tabular">−{nHidden}</span>
        )}
        <span className="text-ink-fade">▾</span>
      </button>
      {open && (
        <div className="absolute z-20 mt-1 left-0 bg-paper border border-rule shadow-lg min-w-[260px] max-h-[420px] flex flex-col">
          <div className="border-b border-rule px-2 py-1.5 flex items-center gap-1.5">
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="filter columns…"
              spellCheck={false}
              className="flex-1 mono text-[11.5px] bg-paper border border-rule px-1.5 py-0.5 outline-none focus:border-accent text-ink placeholder:text-ink-fade"
            />
            <BulkToggle
              label="all"
              onClick={() => onShowAll?.()}
              disabled={!onShowAll || hidden.size === 0}
              title={q
                ? "Show every column (also clears the search filter)"
                : "Show every column"}
            />
            <BulkToggle
              label="none"
              onClick={() => onHideAll?.(filtered.map((c) => c.key))}
              disabled={!onHideAll || filtered.length === 0}
              title={q ? "Hide every column matching the filter"
                       : "Hide every column"}
            />
          </div>
          <div className="overflow-y-auto flex-1 py-0.5">
            {groups.map(([group, items]) => (
              <div key={group ?? "_"}>
                {group && (
                  <div className="px-3 pt-1.5 pb-0.5 eyebrow text-ink-fade">
                    {group}
                  </div>
                )}
                {items.map((c) => {
                  const on = !hidden.has(c.key);
                  return (
                    <button
                      key={c.key}
                      onClick={() => onToggle(c.key)}
                      className="w-full text-left flex items-center gap-2 px-3 py-1 text-[12px] hover:bg-paper-2 transition-colors"
                    >
                      <span
                        className={cn(
                          "inline-flex items-center justify-center w-3.5 h-3.5 border",
                          on
                            ? "bg-ink border-ink text-paper"
                            : "bg-paper border-rule",
                        )}
                      >
                        {on && (
                          <svg
                            viewBox="0 0 16 16"
                            fill="none"
                            className="w-2.5 h-2.5"
                          >
                            <path
                              d="M3 8.5 L7 12 L13 4"
                              stroke="currentColor"
                              strokeWidth="2.5"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        )}
                      </span>
                      <span
                        className={cn(
                          "mono text-[12px] flex-1 truncate",
                          on ? "text-ink" : "text-ink-fade line-through",
                        )}
                        title={c.key}
                      >
                        {c.label}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
            {filtered.length === 0 && (
              <div className="px-3 py-3 text-[12px] text-ink-fade italic">
                no columns match "{q}"
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/** Tiny pill button used by checkbox lists for "select all" / "select none"
 *  affordances. Visual companion to the search filter — same height, same
 *  monospace eyebrow style. */
export function BulkToggle({
  label,
  onClick,
  disabled,
  title,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={cn(
        "mono text-[10px] uppercase tracking-wider border px-1.5 h-[22px] inline-flex items-center leading-none transition-colors",
        disabled
          ? "border-rule text-ink-fade/40 cursor-not-allowed"
          : "border-rule text-ink-soft hover:text-ink hover:border-ink-soft",
      )}
    >
      {label}
    </button>
  );
}
