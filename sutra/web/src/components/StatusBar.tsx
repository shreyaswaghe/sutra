import { cn } from "@/lib/utils";

interface StatusBarProps {
  counts: Record<string, number>;
  total?: number;
  className?: string;
  /** Show "47/50" style numeric overlay */
  showNumbers?: boolean;
}

const ORDER = [
  "harvested",
  "completed",
  "running",
  "submitted",
  "pending",
  "failed",
] as const;

const COLOR: Record<string, string> = {
  harvested:  "bg-status-harvested",
  completed:  "bg-status-completed",
  running:    "bg-status-running",
  submitted:  "bg-status-submitted",
  pending:    "bg-status-pending",
  failed:     "bg-status-failed",
};

/**
 * A single horizontal bar split into segments by run status, sized
 * proportionally. Tiny by default — meant to live inline in a table cell.
 */
export function StatusBar({ counts, total, className, showNumbers = false }: StatusBarProps) {
  const sum = total ?? Object.values(counts).reduce((a, b) => a + b, 0);
  if (sum === 0) {
    return (
      <div
        className={cn("h-[5px] w-full bg-paper-2 border border-rule", className)}
        title="no runs"
      />
    );
  }
  return (
    <div className={cn("space-y-1", className)}>
      <div className="flex h-[5px] w-full overflow-hidden border border-rule">
        {ORDER.map((status) => {
          const n = counts[status] ?? 0;
          if (n === 0) return null;
          return (
            <div
              key={status}
              className={cn("h-full", COLOR[status])}
              style={{ width: `${(n / sum) * 100}%` }}
              title={`${status}: ${n}`}
            />
          );
        })}
      </div>
      {showNumbers && (
        <div className="mono text-[10px] text-ink-fade tabular flex gap-2">
          {ORDER.filter((s) => (counts[s] ?? 0) > 0).map((s) => (
            <span key={s} className="flex items-center gap-1">
              <span className={cn("inline-block w-1.5 h-1.5", COLOR[s])} />
              {counts[s]} {s}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
