import { cn } from "@/lib/utils";
import type { RunStatus } from "@/lib/api";

const COLOR: Record<RunStatus, string> = {
  pending:   "bg-status-pending",
  submitted: "bg-status-submitted",
  running:   "bg-status-running",
  completed: "bg-status-completed",
  harvested: "bg-status-harvested",
  failed:    "bg-status-failed",
};

const LABEL: Record<RunStatus, string> = {
  pending:   "pending",
  submitted: "queued",
  running:   "running",
  completed: "complete",
  harvested: "harvested",
  failed:    "failed",
};

const ANIMATED: Partial<Record<RunStatus, string>> = {
  running:   "animate-status-pulse",
  submitted: "animate-status-pulse-slow",
};

export function StatusDot({
  status,
  label = true,
  size = 7,
  className,
}: {
  status: RunStatus;
  label?: boolean;
  size?: number;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)}>
      <span
        className={cn(
          "inline-block rounded-full",
          COLOR[status],
          ANIMATED[status],
        )}
        style={{ width: size, height: size }}
      />
      {label && (
        <span className="text-[11.5px] text-ink-soft tabular">
          {LABEL[status]}
        </span>
      )}
    </span>
  );
}
