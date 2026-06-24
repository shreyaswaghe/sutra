import { useEffect, useLayoutEffect, useRef, useState } from "react";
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
    menu: pos
      ? createPortal(
          <Menu x={pos.x} y={pos.y} items={items} onClose={close} />,
          document.body,
        )
      : null,
  };
}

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
  // Measure post-mount so we know how far to flip when the menu would otherwise
  // clip past the viewport edge.
  const [adjusted, setAdjusted] = useState<{ left: number; top: number }>({
    left: x,
    top: y,
  });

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

  return (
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
            role="menuitem"
            onClick={() => {
              // Close BEFORE invoking so onSelect can navigate / open
              // dialogs without React-rendering races.
              onClose();
              item.onSelect();
            }}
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
 *  browsers / non-secure contexts where navigator.clipboard is unavailable. */
export async function copyToClipboard(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {
      // fall through
    }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  try {
    document.execCommand("copy");
  } finally {
    ta.remove();
  }
}
