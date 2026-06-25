import { useCallback, useEffect, useRef, useState } from "react";

/** Vertical-splitter hook. Returns the current width (px), a drag-handle
 *  callback, and toggle/state for collapsed mode. Width is persisted to
 *  localStorage under `storageKey`. Width is clamped to [min, max]. */
export function useSplitter(opts: {
  storageKey: string;
  initial:    number;
  min:        number;
  max:        number;
}) {
  const { storageKey, initial, min, max } = opts;

  const [width, setWidth] = useState<number>(() => {
    if (typeof window === "undefined") return initial;
    const raw = window.localStorage.getItem(storageKey);
    const parsed = raw ? parseInt(raw, 10) : NaN;
    return Number.isFinite(parsed) ? clamp(parsed, min, max) : initial;
  });

  const [collapsed, setCollapsed] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(`${storageKey}:collapsed`) === "1";
  });

  // Persist on change.
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(storageKey, String(width));
  }, [width, storageKey]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(`${storageKey}:collapsed`, collapsed ? "1" : "0");
  }, [collapsed, storageKey]);

  // Drag state is held in refs so we don't re-render on every mousemove.
  const dragRef = useRef<{ startX: number; startW: number } | null>(null);

  const onMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    dragRef.current = { startX: e.clientX, startW: width };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current) return;
      const next = clamp(
        dragRef.current.startW + (ev.clientX - dragRef.current.startX),
        min, max,
      );
      setWidth(next);
    };
    const onUp = () => {
      dragRef.current = null;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }, [width, min, max]);

  return {
    width,
    collapsed,
    setCollapsed,
    toggle: () => setCollapsed((v) => !v),
    handleProps: { onMouseDown },
  };
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}
