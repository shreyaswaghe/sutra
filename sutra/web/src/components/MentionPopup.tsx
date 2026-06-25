import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface MentionCandidate {
  kind:     "sweep" | "study" | "plot" | "observable" | "run" | "resource";
  uuid:     string;
  label:    string;
  sublabel: string;
}

const KIND_BADGE: Record<MentionCandidate["kind"], { txt: string; cls: string }> = {
  sweep:      { txt: "sw",  cls: "text-ink border-ink-soft" },
  study:      { txt: "st",  cls: "text-accent border-accent/40" },
  plot:       { txt: "pl",  cls: "text-accent border-accent/40 bg-accent-tint" },
  observable: { txt: "obs", cls: "text-ink-soft border-rule" },
  run:        { txt: "ru",  cls: "text-ink-soft border-rule" },
  resource:   { txt: "rs",  cls: "text-ink-soft border-rule" },
};

interface MentionPopupProps {
  query: string;
  /** Pixel offset (relative to viewport) for popup positioning. */
  anchor: { x: number; y: number } | null;
  onSelect: (c: MentionCandidate) => void;
  onClose: () => void;
}

/** Floating @-mention picker. Renders nothing when `anchor` is null. */
export function MentionPopup({ query, anchor, onSelect, onClose }: MentionPopupProps) {
  const [items, setItems] = useState<MentionCandidate[]>([]);
  const [idx, setIdx]     = useState(0);
  const [loading, setLoading] = useState(false);
  const reqRef = useRef(0);                       // request-coalescing token

  // Debounced fetch — 80ms is short enough to feel live, long enough to skip
  // the per-keystroke firehose.
  useEffect(() => {
    if (!anchor) return;
    setLoading(true);
    const my = ++reqRef.current;
    const t = setTimeout(async () => {
      try {
        const rows = await api.mentions(query, { limit: 20 });
        if (reqRef.current !== my) return;        // a later request raced us
        setItems(rows);
        setIdx(0);
      } finally {
        if (reqRef.current === my) setLoading(false);
      }
    }, 80);
    return () => clearTimeout(t);
  }, [query, anchor]);

  // Reset selection when the candidate list shifts. `anchor` deliberately
  // NOT in the dep list — it can re-mint on every keystroke in the
  // textarea and would otherwise clobber keyboard navigation.
  useEffect(() => { setIdx(0); }, [items.length]);

  // Auto-scroll the selected row into view so keyboard nav stays visible
  // when the highlight moves off the end of the popup.
  const listRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = listRef.current?.children[idx] as HTMLElement | undefined;
    el?.scrollIntoView({ block: "nearest" });
  }, [idx]);

  // Keyboard nav. Capture-phase so we intercept before the textarea's
  // onKeyDown (which would otherwise submit on Enter or move the cursor).
  useEffect(() => {
    if (!anchor) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        e.stopPropagation();
        setIdx((i) => Math.min(i + 1, Math.max(items.length - 1, 0)));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        e.stopPropagation();
        setIdx((i) => Math.max(i - 1, 0));
      } else if (e.key === "Enter" || e.key === "Tab") {
        if (items[idx]) {
          e.preventDefault();
          e.stopPropagation();
          onSelect(items[idx]);
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [anchor, items, idx, onSelect, onClose]);

  const positionStyle = useMemo(() => {
    if (!anchor) return { display: "none" };
    // Anchor the popup just ABOVE the cursor so it doesn't cover what
    // you're typing. Clamp to the viewport so it doesn't fall off-screen
    // on narrow windows.
    const POPUP_H = 240;
    const top = Math.max(8, anchor.y - POPUP_H);
    const left = Math.max(8, Math.min(anchor.x, window.innerWidth - 360));
    return { position: "fixed", top, left, width: 340 } as const;
  }, [anchor]);

  if (!anchor) return null;

  return (
    <div
      style={positionStyle}
      className="z-50 bg-paper border border-rule shadow-xl max-h-[240px] overflow-y-auto"
      onMouseDown={(e) => e.preventDefault()}    // keep textarea focus
    >
      {loading && items.length === 0 && (
        <div className="mono text-[10.5px] text-ink-fade px-3 py-2 italic">
          searching…
        </div>
      )}
      {!loading && items.length === 0 && (
        <div className="mono text-[10.5px] text-ink-fade px-3 py-2 italic">
          no matches for “{query}”
        </div>
      )}
      {items.map((c, i) => {
        const badge = KIND_BADGE[c.kind];
        return (
          <button
            key={`${c.kind}-${c.uuid}`}
            type="button"
            onClick={() => onSelect(c)}
            onMouseEnter={() => setIdx(i)}
            className={cn(
              "w-full text-left flex items-baseline gap-2 px-3 py-1.5 transition-colors",
              i === idx
                ? "bg-paper-2 text-ink"
                : "text-ink hover:bg-paper-2/60",
            )}
          >
            <span className={cn(
              "mono text-[9px] uppercase tracking-wider border px-1 leading-[1.4]",
              badge.cls,
            )}>
              {badge.txt}
            </span>
            <span className="text-[12px] truncate flex-1">{c.label}</span>
            <span className="mono text-[10px] text-ink-fade tabular truncate max-w-[120px]">
              {c.sublabel}
            </span>
          </button>
        );
      })}
    </div>
  );
}
