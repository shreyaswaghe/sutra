import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export const qk = {
  catalogue: ["catalogue"] as const,
  summary:   ["catalogue", "summary"] as const,
  sweep:     (uuid: string) => ["sweep", uuid] as const,
  sweepRuns: (uuid: string) => ["sweep", uuid, "runs"] as const,
  run:       (uuid: string) => ["run", uuid] as const,
  studies:   ["studies"] as const,
  study:     (uuid: string) => ["study", uuid] as const,
  stale:     ["stale"] as const,
  lineage:   (uuid: string, direction: "up" | "down") => ["lineage", uuid, direction] as const,
};

export function useCatalogueSummary() {
  return useQuery({ queryKey: qk.summary, queryFn: api.summary });
}

export function useSweep(uuid: string) {
  return useQuery({ queryKey: qk.sweep(uuid), queryFn: () => api.sweep(uuid) });
}

export function useSweepRuns(uuid: string) {
  return useQuery({
    queryKey: qk.sweepRuns(uuid),
    queryFn: () => api.sweepRuns(uuid),
  });
}

export function useSweepDetail(uuid: string) {
  return useQuery({
    queryKey: ["sweep", uuid, "detail"] as const,
    queryFn: () => api.sweepDetail(uuid),
    enabled: !!uuid,
  });
}

export function useStudy(uuid: string) {
  return useQuery({ queryKey: qk.study(uuid), queryFn: () => api.study(uuid) });
}

export function useRun(uuid: string) {
  return useQuery({ queryKey: qk.run(uuid), queryFn: () => api.run(uuid) });
}

export function useRunDetail(uuid: string) {
  return useQuery({
    queryKey: ["run", uuid, "detail"] as const,
    queryFn: () => api.runDetail(uuid),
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
    queryKey: qk.lineage(uuid, direction),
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
