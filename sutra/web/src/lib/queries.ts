import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export const qk = {
  catalogue: ["catalogue"] as const,
  summary:   ["catalogue", "summary"] as const,
  sweep:     (id: number) => ["sweep", id] as const,
  sweepRuns: (id: number) => ["sweep", id, "runs"] as const,
  run:       (id: number) => ["run", id] as const,
  studies:   ["studies"] as const,
  study:     (uuid: string) => ["study", uuid] as const,
  stale:     ["stale"] as const,
  lineage:   (uuid: string, direction: "up" | "down") => ["lineage", uuid, direction] as const,
};

export function useCatalogueSummary() {
  return useQuery({ queryKey: qk.summary, queryFn: api.summary });
}

export function useSweep(id: number) {
  return useQuery({ queryKey: qk.sweep(id), queryFn: () => api.sweep(id) });
}

export function useSweepRuns(id: number) {
  return useQuery({ queryKey: qk.sweepRuns(id), queryFn: () => api.sweepRuns(id) });
}

export function useSweepDetail(id: number) {
  return useQuery({
    queryKey: ["sweep", id, "detail"] as const,
    queryFn: () => api.sweepDetail(id),
  });
}

export function useStudy(uuid: string) {
  return useQuery({ queryKey: qk.study(uuid), queryFn: () => api.study(uuid) });
}

export function useRun(id: number) {
  return useQuery({ queryKey: qk.run(id), queryFn: () => api.run(id) });
}

export function useRunDetail(id: number) {
  return useQuery({
    queryKey: ["run", id, "detail"] as const,
    queryFn: () => api.runDetail(id),
  });
}

export function useNamedPlots() {
  return useQuery({
    queryKey: ["named-plots"] as const,
    queryFn: () => api.namedPlots(),
  });
}

export function useNamedPlot(uuid: string) {
  return useQuery({
    queryKey: ["named-plots", uuid] as const,
    queryFn: () => api.namedPlot(uuid),
    enabled: !!uuid,
  });
}

export function useSweepNamedPlots(sweepId: number) {
  return useQuery({
    queryKey: ["sweep", sweepId, "named-plots"] as const,
    queryFn: () => api.sweepNamedPlots(sweepId),
  });
}

export function useSweepVisuals(sweepId: number, observableName: string | null) {
  return useQuery({
    queryKey: ["sweep", sweepId, "visuals", observableName] as const,
    queryFn: () => api.sweepVisuals(sweepId, observableName as string),
    enabled: !!observableName,
  });
}

export function useRunArray(
  runId: number,
  observableName: string,
  enabled: boolean = true,
) {
  return useQuery({
    queryKey: ["run", runId, "arrays", observableName] as const,
    queryFn: () => api.runArray(runId, observableName),
    enabled: enabled && !!observableName,
  });
}

export function useSweepArrays(sweepId: number, observableName: string | null) {
  return useQuery({
    queryKey: ["sweep", sweepId, "arrays", observableName] as const,
    queryFn: () => api.sweepArrays(sweepId, observableName as string),
    enabled: !!observableName,
  });
}
