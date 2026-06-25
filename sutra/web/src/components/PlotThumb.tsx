import { Suspense, lazy } from "react";

// NamedPlotThumb pulls in Plotly (1.4 MB). Only loaded when we actually
// need to render a non-code_plot thumbnail.
const PlotlyThumb = lazy(() =>
  import("@/components/NamedPlotThumb").then((m) => ({
    default: m.NamedPlotThumb,
  })),
);

/** Thumbnail for any named plot. For code_plots we point an `<img>` at the
 *  server-rendered PNG (cached via the existing /render endpoint) — no
 *  Plotly download. For legacy plots we keep the Plotly-driven thumb.
 *
 *  Pass `plotType` from the parent's plot row so this component doesn't
 *  re-fetch metadata it already has. */
export function PlotThumb({
  plotUuid,
  plotType,
  fallbackLabel = "loading preview…",
}: {
  plotUuid:  string;
  plotType?: string | null;
  fallbackLabel?: string;
}) {
  if (plotType === "code_plot") {
    return (
      <img
        src={`/api/named-plots/${plotUuid}/render`}
        alt=""
        loading="lazy"
        className="w-full h-full object-contain bg-paper-2"
      />
    );
  }
  return (
    <Suspense
      fallback={
        <div className="h-full flex items-center justify-center text-[11px] text-ink-fade italic">
          {fallbackLabel}
        </div>
      }
    >
      <PlotlyThumb plotUuid={plotUuid} />
    </Suspense>
  );
}
