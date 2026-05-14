// Re-export the full plotly.js type surface for the trimmed bundles we ship
// (cartesian-only). The runtime is missing 3D/geo traces but the types are
// permissive — we only use scatter/heatmap which both bundles include.
declare module "plotly.js-cartesian-dist-min" {
  import * as Plotly from "plotly.js";
  export = Plotly;
}

declare module "react-plotly.js/factory" {
  import type { ComponentType } from "react";
  import type { PlotParams } from "react-plotly.js";
  const createPlotComponent: (plotly: unknown) => ComponentType<PlotParams>;
  export default createPlotComponent;
}
