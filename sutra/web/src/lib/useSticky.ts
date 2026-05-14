import { useCallback, useEffect, useState } from "react";

/**
 * useState whose value persists to localStorage. Reads on mount; writes on
 * every change. Survives navigation, refresh, and tab restarts.
 *
 * Use for view preferences (sort, filter, view mode, etc) that the user
 * expects to "stay how I left it." Don't use for ephemeral state.
 *
 * Key convention: "sutra:<page>:<setting>" — e.g. "sutra:home:view".
 */
export function useSticky<T>(
  key: string,
  initial: T,
): [T, (v: T | ((prev: T) => T)) => void] {
  const [val, setVal] = useState<T>(() => {
    if (typeof window === "undefined") return initial;
    try {
      const raw = window.localStorage.getItem(key);
      if (raw !== null) return JSON.parse(raw) as T;
    } catch {
      // fall through
    }
    return initial;
  });

  // Cross-tab sync: when another tab writes the same key, mirror it here.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const handler = (e: StorageEvent) => {
      if (e.key !== key || e.newValue === null) return;
      try {
        setVal(JSON.parse(e.newValue) as T);
      } catch {
        // ignore
      }
    };
    window.addEventListener("storage", handler);
    return () => window.removeEventListener("storage", handler);
  }, [key]);

  const set = useCallback(
    (v: T | ((prev: T) => T)) => {
      setVal((prev) => {
        const next =
          typeof v === "function" ? (v as (p: T) => T)(prev) : v;
        try {
          window.localStorage.setItem(key, JSON.stringify(next));
        } catch {
          // ignore (private-mode, quota, etc)
        }
        return next;
      });
    },
    [key],
  );

  return [val, set];
}
