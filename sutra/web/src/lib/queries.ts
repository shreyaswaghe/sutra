import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export function useCatalogueSummary() {
  return useQuery({ queryKey: ["catalogue", "summary"] as const, queryFn: api.summary });
}

export function useSweepDetail(uuid: string) {
  return useQuery({
    queryKey: ["sweep", uuid, "detail"] as const,
    queryFn: () => api.sweepDetail(uuid),
    enabled: !!uuid,
  });
}

export function useRunDetail(
  uuid: string,
  opts?: { sortBy?: string | null; sortDesc?: boolean; filter?: string | null },
) {
  // Keep the queryKey distinct per nav-param set so prev/next sequences
  // computed under different orderings don't trample each other in cache.
  return useQuery({
    queryKey: [
      "run", uuid, "detail",
      opts?.sortBy ?? null,
      opts?.sortDesc ? 1 : 0,
      opts?.filter ?? null,
    ] as const,
    queryFn: () => api.runDetail(uuid, opts),
    enabled: !!uuid,
  });
}

export function useResourceDetail(uuid: string) {
  return useQuery({
    queryKey: ["resource", uuid, "detail"] as const,
    queryFn: () => api.resourceDetail(uuid),
    enabled: !!uuid,
  });
}

export function useLineageWalk(
  uuid: string,
  direction: "up" | "down",
  enabled: boolean = true,
  maxDepth: number = 10,
) {
  return useQuery({
    queryKey: ["lineage", uuid, direction] as const,
    queryFn: () => api.lineage(uuid, direction, maxDepth),
    enabled: enabled && !!uuid,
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

export function useSweepNamedPlots(sweepUuid: string) {
  return useQuery({
    queryKey: ["sweep", sweepUuid, "named-plots"] as const,
    queryFn: () => api.sweepNamedPlots(sweepUuid),
    enabled: !!sweepUuid,
  });
}

export function useSweepVisuals(sweepUuid: string, observableName: string | null) {
  return useQuery({
    queryKey: ["sweep", sweepUuid, "visuals", observableName] as const,
    queryFn: () => api.sweepVisuals(sweepUuid, observableName as string),
    enabled: !!sweepUuid && !!observableName,
  });
}

export function useRunArray(
  runUuid: string,
  observableName: string,
  enabled: boolean = true,
) {
  return useQuery({
    queryKey: ["run", runUuid, "arrays", observableName] as const,
    queryFn: () => api.runArray(runUuid, observableName),
    enabled: enabled && !!runUuid && !!observableName,
  });
}

export function useSweepArrays(sweepUuid: string, observableName: string | null) {
  return useQuery({
    queryKey: ["sweep", sweepUuid, "arrays", observableName] as const,
    queryFn: () => api.sweepArrays(sweepUuid, observableName as string),
    enabled: !!sweepUuid && !!observableName,
  });
}
