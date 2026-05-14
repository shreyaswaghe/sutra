import { useMemo } from "react";

interface Props {
  /** ISO date strings or nulls. Nulls are dropped. */
  timestamps: (string | null)[];
  width?: number;
  height?: number;
  /** Buckets across the value range. Default 24. */
  bins?: number;
}

/**
 * Tiny temporal-activity sparkline. Bins the supplied timestamps across their
 * [min, max] range and renders a bar per bin, height = count / maxCount.
 *
 *   ╷  ▁ ▂  ▄▆█▆▄ ▂ ▁  ╷    ← typical
 *      ▌                    ← single timestamp
 *
 * Edges:
 *   - 0 timestamps → empty placeholder (no bars).
 *   - 1 timestamp → a single centered tick.
 *   - all timestamps identical → also a single centered tick.
 *
 * Uses currentColor so it inherits the surrounding text color and stays
 * theme-neutral.
 */
export function ActivitySpark({
  timestamps,
  width = 64,
  height = 16,
  bins = 40,
}: Props) {
  const data = useMemo(() => {
    const times = timestamps
      .filter((t): t is string => t !== null)
      .map((t) => Date.parse(t))
      .filter((t) => Number.isFinite(t));
    if (times.length === 0) return null;
    const min = Math.min(...times);
    const max = Math.max(...times);
    if (min === max) {
      return { kind: "single" as const, min, max };
    }
    const w = (max - min) / bins;
    const counts = new Array(bins).fill(0);
    for (const t of times) {
      let idx = Math.floor((t - min) / w);
      if (idx >= bins) idx = bins - 1;
      counts[idx]++;
    }
    const maxCount = Math.max(...counts);
    return { kind: "bars" as const, counts, maxCount, min, max };
  }, [timestamps, bins]);

  if (!data) {
    return <div style={{ width, height }} aria-hidden />;
  }

  const title = fmtTitle(data, timestamps.length);

  if (data.kind === "single") {
    return (
      <svg width={width} height={height} aria-hidden role="img">
        <title>{title}</title>
        <line
          x1={width / 2}
          y1={1}
          x2={width / 2}
          y2={height - 1}
          stroke="currentColor"
          strokeWidth={1.4}
          opacity={0.38}
        />
      </svg>
    );
  }

  const n = data.counts.length;
  const slotW = width / n;
  const barW = Math.max(0.8, slotW - 0.35);
  return (
    <svg width={width} height={height} aria-hidden role="img">
      <title>{title}</title>
      {data.counts.map((c, i) => {
        if (c === 0) return null;
        const h = Math.max(1, (c / data.maxCount) * (height - 1));
        return (
          <rect
            key={i}
            x={i * slotW}
            y={height - h}
            width={barW}
            height={h}
            fill="currentColor"
            opacity={0.38}
          />
        );
      })}
    </svg>
  );
}

function fmtTitle(
  data: { kind: "single" | "bars"; min: number; max: number },
  count: number,
): string {
  const valid = count;  // we passed all timestamps; could be less after filtering
  const last = new Date(data.max);
  if (data.kind === "single" || data.min === data.max) {
    return `${valid} run${valid === 1 ? "" : "s"} at ${fmtRel(data.max)}`;
  }
  return `${valid} runs · ${fmtRel(data.min)} → ${fmtRel(data.max)} · latest ${last.toLocaleString()}`;
}

function fmtRel(ts: number): string {
  const now = Date.now();
  const dSec = Math.max(0, (now - ts) / 1000);
  if (dSec < 60) return `${Math.round(dSec)}s ago`;
  if (dSec < 3600) return `${Math.round(dSec / 60)}m ago`;
  if (dSec < 86400) return `${Math.round(dSec / 3600)}h ago`;
  if (dSec < 86400 * 30) return `${Math.round(dSec / 86400)}d ago`;
  if (dSec < 86400 * 365) return `${Math.round(dSec / (86400 * 30))}mo ago`;
  return `${Math.round(dSec / (86400 * 365))}y ago`;
}
