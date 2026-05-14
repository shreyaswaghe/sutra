import { useMemo } from "react";

interface Props {
  values: unknown[];
  width?: number;
  height?: number;
  /** Maximum number of distinct values rendered as a count-per-value bar
   *  chart before falling back to binned histogram. Default 12. */
  discreteCutoff?: number;
  /** Number of bins to use for the continuous (binned) case. Default 14. */
  bins?: number;
}

/**
 * Tiny distribution preview for a numeric column. Rendered below the column
 * header in the runs table. Two modes:
 *   - "discrete" — when there are ≤ discreteCutoff distinct values, render a
 *     bar per value (height = count). Good for parameter axes like aoa ∈ {0, 5, 10}.
 *   - "binned" — otherwise bin into `bins` equal-width buckets across [min, max].
 *
 * Numeric values only; non-numerics are silently dropped.
 */
export function ColumnHistogram({
  values,
  width = 56,
  height = 14,
  discreteCutoff = 12,
  bins = 14,
}: Props) {
  const data = useMemo(() => {
    const nums: number[] = [];
    for (const v of values) {
      if (typeof v === "number" && Number.isFinite(v)) nums.push(v);
    }
    if (nums.length < 2) return null;

    const distinct = new Set(nums);
    if (distinct.size <= discreteCutoff) {
      // discrete: one bar per unique value, sorted asc
      const counts = new Map<number, number>();
      for (const n of nums) counts.set(n, (counts.get(n) ?? 0) + 1);
      const entries = [...counts.entries()].sort((a, b) => a[0] - b[0]);
      const maxCount = Math.max(...entries.map(([, c]) => c));
      return {
        kind: "discrete" as const,
        items: entries.map(([v, c]) => ({ v, c, h: c / maxCount })),
        nums,
      };
    }

    // binned
    const min = Math.min(...nums);
    const max = Math.max(...nums);
    if (max === min) return null;
    const w = (max - min) / bins;
    const counts = new Array(bins).fill(0);
    for (const n of nums) {
      let idx = Math.floor((n - min) / w);
      if (idx >= bins) idx = bins - 1;
      counts[idx]++;
    }
    const maxCount = Math.max(...counts);
    return {
      kind: "binned" as const,
      items: counts.map((c, i) => ({
        v: min + (i + 0.5) * w,
        c,
        h: c / maxCount,
      })),
      nums,
      min,
      max,
    };
  }, [values, discreteCutoff, bins]);

  if (!data) {
    return <div style={{ width, height }} aria-hidden />;
  }

  const n = data.items.length;
  const slotW = width / n;
  const barW = data.kind === "discrete" ? Math.max(2, slotW - 1) : slotW;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      aria-hidden
      style={{ display: "block" }}
    >
      {data.items.map((item, i) => {
        const h = Math.max(1, item.h * (height - 1));
        const x = data.kind === "discrete"
          ? i * slotW + (slotW - barW) / 2
          : i * slotW;
        return (
          <rect
            key={i}
            x={x}
            y={height - h}
            width={barW}
            height={h}
            fill="currentColor"
            opacity={0.5}
          />
        );
      })}
    </svg>
  );
}
