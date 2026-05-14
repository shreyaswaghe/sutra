// Minimal type shim for plotly.js-dist-min — re-export the full plotly.js
// type surface, which @types/plotly.js provides.
declare module "plotly.js-dist-min" {
  import * as Plotly from "plotly.js";
  export = Plotly;
}

declare module "react-plotly.js/factory" {
  import type { ComponentType } from "react";
  import type { PlotParams } from "react-plotly.js";
  const createPlotComponent: (plotly: unknown) => ComponentType<PlotParams>;
  export default createPlotComponent;
}
