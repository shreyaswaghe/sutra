import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";

export interface ContextMenuItem {
  label: string;
  /** Called when the item is activated. Receives nothing — the menu closes
   *  before the handler runs so navigation works without races. */
  onSelect: () => void;
  /** Optional inline icon / sigil — kept short ("↗", "⎘", etc.). */
  icon?: React.ReactNode;
  /** Mark this item as destructive — renders in accent color. */
  danger?: boolean;
  /** Optional shortcut hint shown muted on the right. Display-only. */
  shortcut?: string;
  /** Rendered in a floating card anchored to the menu item on hover
   *  (after a small delay). Use for thumbnails, mini-previews, etc.
   *  Sized to PREVIEW_W × PREVIEW_H — content should `w-full h-full`. */
  hoverPreview?: ReactNode;
}

/** Use one of these between sections of related items. */
export interface ContextMenuSeparator {
  type: "separator";
}

type ContextMenuEntry = ContextMenuItem | ContextMenuSeparator;

/**
 * Hook returning props to attach to any element + a menu element to render.
 * Open with right-click; close on outside click, Escape, or item activation.
 *
 *   const ctx = useContextMenu(items);
 *   <tr {...ctx.triggerProps}>...</tr>
 *   {ctx.menu}
 *
 * Positioning: anchored at the cursor. Clamped to the viewport so menus
 * near the bottom / right edges flip upward / leftward.
 */
export function useContextMenu(items: ContextMenuEntry[]) {
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);

  const open = (e: React.MouseEvent) => {
    e.preventDefault();
    setPos({ x: e.clientX, y: e.clientY });
  };
  const close = () => setPos(null);

  return {
    triggerProps: { onContextMenu: open },
    // True from open through dismissal. Used by callers that want to defer
    // expensive item-population (e.g. fetching related artifacts) until the
    // user actually right-clicks.
    isOpen: pos !== null,
    menu: pos
      ? createPortal(
          <Menu x={pos.x} y={pos.y} items={items} onClose={close} />,
          document.body,
        )
      : null,
  };
}

const PREVIEW_W = 280;
const PREVIEW_H = 200;
const HOVER_DELAY_MS = 150;


function Menu({
  x,
  y,
  items,
  onClose,
}: {
  x: number;
  y: number;
  items: ContextMenuEntry[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  // Measure post-mount so we know how far to flip when the menu would otherwise
  // clip past the viewport edge.
  const [adjusted, setAdjusted] = useState<{ left: number; top: number }>({
    left: x,
    top: y,
  });
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const hoverTimerRef = useRef<number | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    let left = x;
    let top = y;
    if (left + rect.width > vw - 6) left = Math.max(6, vw - rect.width - 6);
    if (top + rect.height > vh - 6) top = Math.max(6, vh - rect.height - 6);
    setAdjusted({ left, top });
  }, [x, y]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const onDown = (e: MouseEvent) => {
      // Any pointer down outside the menu closes it.
      if (!ref.current?.contains(e.target as Node)) onClose();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onDown);
    };
  }, [onClose]);

  // Clear pending hover timer on unmount.
  useEffect(() => {
    return () => {
      if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    };
  }, []);

  const onItemEnter = (idx: number) => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(
      () => setHoveredIdx(idx),
      HOVER_DELAY_MS,
    );
  };
  const onItemLeave = () => {
    if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
    hoverTimerRef.current = window.setTimeout(() => setHoveredIdx(null), 80);
  };

  // Compute floating-preview position. Anchor to the right edge of the
  // hovered item; flip to the left if no room. Clamp vertically.
  const hovered =
    hoveredIdx !== null && hoveredIdx < items.length ? items[hoveredIdx] : null;
  const previewNode =
    hovered && !("type" in hovered) ? hovered.hoverPreview : null;
  let previewStyle: CSSProperties | null = null;
  if (previewNode && hoveredIdx !== null) {
    const el = itemRefs.current[hoveredIdx];
    if (el) {
      const r = el.getBoundingClientRect();
      const spaceRight = window.innerWidth - r.right;
      const left =
        spaceRight > PREVIEW_W + 12 ? r.right + 8 : r.left - PREVIEW_W - 8;
      const top = Math.max(
        6,
        Math.min(r.top - 4, window.innerHeight - PREVIEW_H - 8),
      );
      previewStyle = { left, top, width: PREVIEW_W, height: PREVIEW_H };
    }
  }

  return (
    <>
      <div
        ref={ref}
        role="menu"
        className="fixed z-[60] border border-rule bg-paper shadow-lg min-w-[180px] py-0.5"
        style={{ left: adjusted.left, top: adjusted.top }}
        onContextMenu={(e) => e.preventDefault()}
      >
        {items.map((item, i) =>
          "type" in item ? (
            <div key={`sep-${i}`} className="my-0.5 border-t border-rule" />
          ) : (
            <button
              key={`${i}-${item.label}`}
              ref={(el) => { itemRefs.current[i] = el; }}
              role="menuitem"
              onClick={() => {
                // Close BEFORE invoking so onSelect can navigate / open
                // dialogs without React-rendering races.
                onClose();
                item.onSelect();
              }}
              onMouseEnter={() => onItemEnter(i)}
              onMouseLeave={onItemLeave}
              className={cn(
                "w-full text-left flex items-center gap-2 px-3 py-1.5 text-[12.5px] transition-colors",
                item.danger
                  ? "text-accent hover:bg-accent-tint"
                  : "text-ink hover:bg-paper-2",
              )}
            >
              {item.icon !== undefined && (
                <span className="mono text-[11.5px] w-3.5 text-center text-ink-fade">
                  {item.icon}
                </span>
              )}
              <span className="flex-1">{item.label}</span>
              {item.shortcut && (
                <span className="mono text-[10.5px] text-ink-fade tabular ml-3">
                  {item.shortcut}
                </span>
              )}
            </button>
          ),
        )}
      </div>
      {previewNode && previewStyle && (
        <div
          className="fixed z-[61] border border-rule bg-paper shadow-lg pointer-events-none overflow-hidden"
          style={previewStyle}
        >
          {previewNode}
        </div>
      )}
    </>
  );
}

/** Open a URL in a new tab via a click-simulated anchor — keeps SPA routing
 *  intact while honoring the browser's "open in new tab" semantics. */
export function openInNewTab(href: string) {
  const a = document.createElement("a");
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** Copy a string to the clipboard with a graceful fallback for older
 *  browsers / non-secure contexts where navigator.clipboard is unavailable.
 *  On success, fires a tiny accent-coloured spark animation at the cursor
 *  so the user sees confirmation without a toast / banner. */
export async function copyToClipboard(text: string): Promise<void> {
  let ok = false;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      // fall through to legacy path
    }
  }
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    try { ok = document.execCommand("copy"); } finally { ta.remove(); }
  }
  if (ok) sparkAtCursor();
}

// ── Spark animation ────────────────────────────────────────────────────────
//
// Tracks the last cursor position via a single passive mousemove listener
// at module load. copyToClipboard fires `sparkAtCursor()` on success — a
// short radial burst of accent-coloured particles via Web Animations API
// (no React, no CSS dependency, no library).

let _lastX = 0;
let _lastY = 0;
if (typeof window !== "undefined") {
  window.addEventListener(
    "mousemove",
    (e) => { _lastX = e.clientX; _lastY = e.clientY; },
    { passive: true },
  );
}

function sparkAtCursor() {
  if (typeof document === "undefined") return;
  const N = 8;
  const R = 28;
  const accent = `hsl(${getComputedStyle(document.documentElement)
                       .getPropertyValue("--accent").trim()})`;
  for (let i = 0; i < N; i++) {
    const angle = (i / N) * 2 * Math.PI + (Math.PI / N);
    const dx = Math.cos(angle) * R;
    const dy = Math.sin(angle) * R;
    const p = document.createElement("div");
    p.style.cssText = (
      "position:fixed;" +
      `left:${_lastX - 3}px;top:${_lastY - 3}px;` +
      "width:6px;height:6px;border-radius:50%;" +
      `background:${accent};pointer-events:none;z-index:9999;`
    );
    document.body.appendChild(p);
    const anim = p.animate(
      [
        { transform: "translate(0,0) scale(1)",                       opacity: 1 },
        { transform: `translate(${dx}px, ${dy}px) scale(0.35)`,       opacity: 0 },
      ],
      { duration: 450, easing: "cubic-bezier(.2,.7,.3,1)" },
    );
    anim.onfinish = () => p.remove();
  }
}
