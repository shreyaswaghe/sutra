import { useParams } from "@tanstack/react-router";

export function RunDetailPage() {
  const { runId } = useParams({ from: "/runs/$runId" });
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Run {runId}</h1>
    </div>
  );
}
