import { useState, useCallback, useRef, useEffect } from "react";

/**
 * Returns a `(text) => handler` that wires up a double-click-to-copy onto an
 * element. After a successful copy, the returned `lastCopied` value flashes
 * to that text for ~1.2s so callers can render a subtle confirmation cue.
 *
 * Usage:
 *   const { onDblClick, lastCopied } = useDblCopy();
 *   <th onDoubleClick={onDblClick("result.Cd uuid")} />
 *   {lastCopied === "result.Cd uuid" && <CopiedFlash />}
 */
export function useDblCopy() {
  const [lastCopied, setLastCopied] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current);
  }, []);

  const copy = useCallback((text: string) => {
    if (!text || !navigator.clipboard) return;
    navigator.clipboard.writeText(text).then(() => {
      setLastCopied(text);
      if (timer.current) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setLastCopied(null), 1200);
    });
  }, []);

  return { copy, lastCopied };
}
