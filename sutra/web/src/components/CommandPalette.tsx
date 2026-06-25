import { useEffect, useRef, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

type Mention = {
  kind:     "sweep" | "study" | "plot" | "observable" | "run" | "resource";
  uuid:     string;
  label:    string;
  sublabel: string;
};

/** Per-kind route mapping. Only the kinds we have detail routes for can
 *  be opened — study/observable typeahead hits still appear in the chat's
 *  @-mentions, but the palette filters them out so Enter never dead-ends. */
const ROUTE: Partial<
  Record<Mention["kind"], (uuid: string) => { to: string; params: Record<string, string> }>
> = {
  sweep:    (uuid) => ({ to: "/sweeps/$sweepUuid",       params: { sweepUuid: uuid } }),
  run:      (uuid) => ({ to: "/runs/$runUuid",           params: { runUuid: uuid } }),
  plot:     (uuid) => ({ to: "/plots/$plotId",           params: { plotId: uuid } }),
  resource: (uuid) => ({ to: "/resources/$resourceUuid", params: { resourceUuid: uuid } }),
};

export function CommandPalette({
  open, onClose,
}: { open: boolean; onClose: () => void }) {
  const [q, setQ]             = useState("");
  const [results, setResults] = useState<Mention[]>([]);
  const [idx, setIdx]         = useState(0);
  const navigate              = useNavigate();
  const inputRef              = useRef<HTMLInputElement>(null);

  // Reset + focus on open. requestAnimationFrame so the input is in the
  // DOM before we ask the browser to focus it.
  useEffect(() => {
    if (!open) return;
    setQ("");
    setResults([]);
    setIdx(0);
    requestAnimationFrame(() => inputRef.current?.focus());
  }, [open]);

  // Debounced typeahead. 120ms is short enough to feel live, long enough
  // to coalesce a fast typist's burst.
  useEffect(() => {
    if (!open) return;
    if (!q.trim()) { setResults([]); return; }
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const r = await api.mentions(q, { limit: 16 });
        if (cancelled) return;
        setResults(r.filter((m) => m.kind in ROUTE));
        setIdx(0);
      } catch { /* network blip — just leave the prior list */ }
    }, 120);
    return () => { cancelled = true; clearTimeout(t); };
  }, [q, open]);

  // Keyboard navigation. Bound on window so the input's onKeyDown doesn't
  // need separate plumbing; the input still gets text input as normal.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault(); onClose(); return;
      }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setIdx((i) => Math.min(results.length - 1, i + 1));
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setIdx((i) => Math.max(0, i - 1));
        return;
      }
      if (e.key === "Enter") {
        const m = results[idx];
        if (!m) return;
        const r = ROUTE[m.kind]?.(m.uuid);
        if (!r) return;
        e.preventDefault();
        navigate({ to: r.to, params: r.params });
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, results, idx, navigate, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] bg-ink/40 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Command palette"
        className="w-full max-w-[560px] mx-4 bg-paper border border-rule shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <input
          ref={inputRef}
          type="text"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Jump to sweep, run, plot, resource…"
          className="w-full px-4 py-3 bg-transparent border-b border-rule text-ink placeholder:text-ink-fade outline-none mono text-[13px]"
        />
        <ul className="max-h-[50vh] overflow-y-auto">
          {q.trim() && results.length === 0 && (
            <li className="px-4 py-3 mono text-[11.5px] text-ink-fade italic">
              no matches
            </li>
          )}
          {!q.trim() && (
            <li className="px-4 py-3 mono text-[11.5px] text-ink-fade italic">
              start typing to search…
            </li>
          )}
          {results.map((m, i) => (
            <li
              key={`${m.kind}:${m.uuid}`}
              onMouseEnter={() => setIdx(i)}
              onClick={() => {
                const r = ROUTE[m.kind]?.(m.uuid);
                if (!r) return;
                navigate({ to: r.to, params: r.params });
                onClose();
              }}
              className={cn(
                "px-4 py-2 cursor-pointer flex items-baseline gap-3",
                i === idx ? "bg-paper-2 text-ink" : "text-ink-soft hover:bg-paper-2/50",
              )}
            >
              <span className="mono text-[10px] uppercase tracking-wider text-ink-fade w-[64px] shrink-0">
                {m.kind}
              </span>
              <span className="serif text-[13px] truncate flex-1">{m.label}</span>
              <span className="mono text-[10.5px] text-ink-fade truncate max-w-[200px]">
                {m.sublabel}
              </span>
            </li>
          ))}
        </ul>
        <div className="px-4 py-1.5 border-t border-rule mono text-[10px] text-ink-fade uppercase tracking-wider flex gap-4">
          <span>↑↓ navigate</span>
          <span>↵ open</span>
          <span>esc close</span>
        </div>
      </div>
    </div>
  );
}
