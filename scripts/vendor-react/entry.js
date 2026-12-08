// What a ```react block can import. Add a module here, then run `npm run build`.
import React from "react";
import ReactDOM from "react-dom";
import * as client from "react-dom/client";
import * as jsx from "react/jsx-runtime";
import { transform } from "sucrase";

import * as axis from "@visx/axis";
import * as curve from "@visx/curve";
import * as event from "@visx/event";
import * as gradient from "@visx/gradient";
import * as grid from "@visx/grid";
import * as group from "@visx/group";
import * as heatmap from "@visx/heatmap";
import * as hierarchy from "@visx/hierarchy";
import * as legend from "@visx/legend";
import * as scale from "@visx/scale";
import * as shape from "@visx/shape";
import * as text from "@visx/text";
import * as tooltip from "@visx/tooltip";
import * as xychart from "@visx/xychart";
import * as d3Array from "d3-array";
import * as d3Format from "d3-format";
import * as d3TimeFormat from "d3-time-format";

window.deskcReact = {
  transform,
  modules: {
    react: React,
    "react-dom": ReactDOM,
    "react-dom/client": client,
    "react/jsx-runtime": jsx,
    "@visx/axis": axis,
    "@visx/curve": curve,
    "@visx/event": event,
    "@visx/gradient": gradient,
    "@visx/grid": grid,
    "@visx/group": group,
    "@visx/heatmap": heatmap,
    "@visx/hierarchy": hierarchy,
    "@visx/legend": legend,
    "@visx/scale": scale,
    "@visx/shape": shape,
    "@visx/text": text,
    "@visx/tooltip": tooltip,
    "@visx/xychart": xychart,
    "d3-array": d3Array,
    "d3-format": d3Format,
    "d3-time-format": d3TimeFormat,
  },
};
