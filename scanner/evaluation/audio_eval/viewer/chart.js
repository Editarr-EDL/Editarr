// Two SVG scatter plots: precision vs recall (with each score model's threshold sweep) and
// speed vs recall.

import { acc, el, point } from "./state.js";

const NS = "http://www.w3.org/2000/svg";
const COLORS = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#be185d",
  "#4d7c0f", "#6b7280", "#a16207", "#1e40af", "#7c2d12"];

function svg(tag, attributes = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function plot({ title, xLabel, yLabel, x, y, xLog = false, models, sweep = false }) {
  const width = 520, height = 340, left = 56, right = 16, top = 28, bottom = 44;
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, class: "chart", role: "img",
    "aria-label": title });
  root.append(svg("text", { x: left, y: 18, class: "chart-title" }, title));
  const xs = models.map(x).filter((value) => value > 0);
  const xMin = xLog ? Math.max(1, Math.min(...xs) / 2) : 0;
  const xMax = xLog ? Math.max(...xs) * 2 : 1;
  const sx = (value) => {
    const ratio = xLog ? Math.log10(value / xMin) / Math.log10(xMax / xMin) : value / xMax;
    return left + Math.max(0, Math.min(1, ratio)) * (width - left - right);
  };
  const sy = (value) => top + (1 - value) * (height - top - bottom);
  for (const tick of [0, 0.25, 0.5, 0.75, 1]) {
    root.append(svg("line", { x1: left, x2: width - right, y1: sy(tick), y2: sy(tick), class: "grid" }));
    root.append(svg("text", { x: left - 6, y: sy(tick) + 4, class: "tick", "text-anchor": "end" },
      `${tick * 100}%`));
  }
  const xTicks = xLog
    ? [1, 10, 100, 1000, 10000, 100000].filter((tick) => tick >= xMin && tick <= xMax)
    : [0, 0.25, 0.5, 0.75, 1];
  for (const tick of xTicks) {
    root.append(svg("text", { x: sx(tick), y: height - bottom + 16, class: "tick",
      "text-anchor": "middle" }, xLog ? `${tick}×` : `${tick * 100}%`));
  }
  root.append(svg("text", { x: (width + left) / 2, y: height - 6, class: "axis",
    "text-anchor": "middle" }, xLabel));
  root.append(svg("text", { x: 14, y: (height - bottom + top) / 2, class: "axis",
    "text-anchor": "middle", transform: `rotate(-90 14 ${(height - bottom + top) / 2})` }, yLabel));
  models.forEach((model, index) => {
    const color = COLORS[index % COLORS.length];
    if (sweep && model.kind === "scores") {
      const points = acc(model).sweep.filter((p) => p.precision !== null && p.recall !== null);
      root.append(svg("polyline", {
        points: points.map((p) => `${sx(p.recall)},${sy(p.precision)}`).join(" "),
        fill: "none", stroke: color, "stroke-opacity": 0.35, "stroke-width": 1.5 }));
    }
    const xv = x(model), yv = y(model);
    if (xv === null || yv === null || xv === undefined || yv === undefined) return;
    if (xLog && xv <= 0) return;
    const dot = svg("circle", { cx: sx(xv), cy: sy(yv), r: 5.5, fill: color });
    dot.append(svg("title", {}, `${model.display_name}`));
    root.append(dot);
    root.append(svg("text", { x: sx(xv) + 7, y: sy(yv) - 6, class: "label", fill: color },
      model.id));
  });
  return root;
}

export function renderChart(models) {
  return el("div", { class: "charts" },
    plot({
      title: "Precision vs recall (lines: threshold sweep)", xLabel: "Recall (tagged moments caught)",
      yLabel: "Precision", models, sweep: true,
      x: (model) => point(model).recall, y: (model) => point(model).precision,
    }),
    plot({
      title: "Speed vs recall", xLabel: "Speed (× real time, log scale)", yLabel: "Recall",
      xLog: true, models, x: (model) => model.speed.x_realtime, y: (model) => point(model).recall,
    }));
}
