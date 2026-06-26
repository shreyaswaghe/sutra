import { useEffect } from "react";
import { cn } from "@/lib/utils";

export interface LightboxFrame {
  resource_uuid: string | null;
  label?: string | null;
}

export interface ImageLightboxProps {
  open: boolean;
  frames: LightboxFrame[];
  frameIdx: number;
  onChangeFrame: (i: number) => void;
  onClose: () => void;
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
}

/** Shared image lightbox with optional filmstrip controls.
 *
 * Used by VisualComparisonGrid (sweep-page comparison) and the RunDetailPage
 * Visuals section. Single-image: pass frames=[{resource_uuid}]. image_set:
 * pass all frames + parent-owned frameIdx so the scrub state can be persisted
 * (URL, ref, etc.). */
export function ImageLightbox({
  open,
  frames,
  frameIdx,
  onChangeFrame,
  onClose,
  title,
  subtitle,
}: ImageLightboxProps) {
  const n = frames.length;
  const idx = Math.max(0, Math.min(frameIdx, n - 1));
  const frame = frames[idx];
  const resourceUuid = frame?.resource_uuid ?? null;
  const frameLabel = frame?.label ?? null;
  const hasStrip = n > 1;

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowLeft" && hasStrip) onChangeFrame(Math.max(0, idx - 1));
      else if (e.key === "ArrowRight" && hasStrip)
        onChangeFrame(Math.min(n - 1, idx + 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, idx, n, hasStrip, onChangeFrame, onClose]);

  if (!open) return null;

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
          {title && (
            <h3 className="serif text-[14px] font-semibold text-ink">{title}</h3>
          )}
          {subtitle && (
            <span className="mono text-[11px] text-ink-soft tabular">{subtitle}</span>
          )}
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
              draggable={false}
              className="max-w-full max-h-[70vh] object-contain select-none"
            />
          ) : (
            <div className="text-ink-fade italic">(no image)</div>
          )}
        </div>
        {hasStrip && (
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
