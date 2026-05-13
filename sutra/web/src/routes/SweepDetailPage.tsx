import { useParams } from "@tanstack/react-router";

export function SweepDetailPage() {
  const { sweepId } = useParams({ from: "/sweeps/$sweepId" });
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Sweep {sweepId}</h1>
    </div>
  );
}
