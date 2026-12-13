// Model comparison: accuracy at each model's threshold, speed, and resource use.

import { renderChart } from "./chart.js";
import {
  acc, el, models, num, pct, point, setThresholdMode, state, tagLabel, threshold,
} from "./state.js";

let sortKey = "recall";
let sortDescending = true;
let focusKey = null;

function columns() {
  const tags = state.summary.tags;
  return [
    { key: "name", label: "Model", value: (m) => m.display_name, cell: nameCell },
    { key: "threshold", label: "Threshold", value: (m) => threshold(m), cell: thresholdCell },
    { key: "recall", label: "Recall (all tags)", value: (m) => point(m).recall,
      cell: (m) => {
        const cell = barCell(point(m).recall, `${point(m).caught}/${point(m).events}`);
        const any = point(m).recall_any_category;
        if (any !== undefined && any !== null && any !== point(m).recall) {
          cell.append(el("div", { class: "small muted", title:
            "Also counting moments flagged under another language category (e.g. swearing)" },
          `${pct(any)} incl. other categories`));
        }
        return cell;
      } },
    { key: "lift", label: "Recall above chance", value: (m) => recallLift(m),
      cell: (m) => el("td", {
        class: "num", title: "Recall minus the recall expected from the same number of flags placed at random",
      }, recallLift(m) === null ? "–" : `${recallLift(m) >= 0 ? "+" : ""}${(recallLift(m) * 100).toFixed(1)} pts`,
      el("small", {}, ` chance ${pct(point(m).chance_recall)}`)) },
    ...tags.map((tag) => ({
      key: `recall:${tag}`, label: `Recall: ${tagLabel(tag)}`,
      value: (m) => point(m).recall_by_tag[tag]?.recall,
      cell: (m) => {
        const value = point(m).recall_by_tag[tag];
        return barCell(value?.recall, value ? `${value.caught}/${value.events}` : "");
      },
    })),
    { key: "precision", label: "Precision", value: (m) => point(m).precision,
      cell: (m) => el("td", {
        class: "num", title: `Base rate (share of runtime in tagged windows): ${pct(acc(m).base_rate)}`,
      }, pct(point(m).precision), el("small", {}, ` ${point(m).matched_flags}/${point(m).flags}`),
      acc(m).base_rate && point(m).precision !== null
        ? el("div", { class: "small muted" }, `${num(point(m).precision / acc(m).base_rate, 1)}× base rate`)
        : null) },
    { key: "f1", label: "F1", value: (m) => point(m).f1, cell: (m) => numCell(point(m).f1, 3) },
    { key: "flags_per_hour", label: "Flags / hour",
      value: (m) => flagsPerHour(m), cell: (m) => numCell(flagsPerHour(m), 1) },
    { key: "load", label: "Load (s)", value: (m) => m.speed.load_s,
      cell: (m) => numCell(m.speed.load_s, 1) },
    { key: "inference", label: "Inference, all films (s)", value: (m) => m.speed.inference_s,
      cell: (m) => numCell(m.speed.inference_s, 1) },
    { key: "xrt", label: "× real time", value: (m) => m.speed.x_realtime,
      cell: (m) => numCell(m.speed.x_realtime, m.speed.x_realtime < 10 ? 1 : 0, "×") },
    { key: "ms_unit", label: "ms / sentence", value: (m) => m.speed.ms_per_unit,
      cell: (m) => numCell(m.speed.ms_per_unit, 2) },
    { key: "footprint", label: "Peak memory (MiB)",
      value: (m) => m.resources.peak_footprint_mb ?? m.resources.peak_rss_mb,
      cell: memoryCell },
    { key: "cpu", label: "Avg CPU cores", value: (m) => m.resources.avg_cpu_cores,
      cell: (m) => numCell(m.resources.avg_cpu_cores, 2) },
    { key: "device", label: "Device", value: (m) => m.device, cell: (m) => el("td", {}, m.device) },
  ];
}

function recallLift(model) {
  const p = point(model);
  return p.recall === null || p.chance_recall === null ? null : p.recall - p.chance_recall;
}

function flagsPerHour(model) {
  return acc(model).audio_hours ? point(model).flags / acc(model).audio_hours : null;
}

function nameCell(model) {
  return el("td", { class: "model-name" },
    el("strong", {}, model.display_name),
    el("div", { class: "muted small" }, model.id,
      ` · ${acc(model).films.length} film${acc(model).films.length === 1 ? "" : "s"}`),
    model.source?.startsWith("http")
      ? el("a", { href: model.source, target: "_blank", rel: "noreferrer", class: "small" },
        "model card") : null);
}

function thresholdCell(model) {
  if (model.kind !== "scores") return el("td", { class: "muted" }, "binary");
  const select = el("select", {
    "aria-label": `Threshold for ${model.display_name}`,
    onchange: (event) => {
      state.thresholds[model.id] = Number(event.target.value);
      state.thresholdMode = "custom";
      rerender();
    },
  }, acc(model).sweep.map((candidate) => el("option", {
    value: candidate.threshold,
    selected: candidate.threshold === point(model).threshold,
  }, candidate.threshold.toFixed(2))));
  return el("td", {}, select,
    acc(model).best.threshold === point(model).threshold ? el("small", { class: "badge" }, "best F1") : null);
}

function barCell(value, detail) {
  const width = value === null || value === undefined ? 0 : Math.round(value * 100);
  return el("td", { class: "num bar-cell" },
    el("div", { class: "bar", style: `width:${width}%` }),
    el("span", {}, pct(value)), detail ? el("small", {}, ` ${detail}`) : null);
}

function numCell(value, digits, suffix = "") {
  return el("td", { class: "num" }, num(value, digits, suffix));
}

function memoryCell(model) {
  const r = model.resources;
  const parts = [];
  if (r.model_footprint_mb !== undefined) parts.push(`+${num(r.model_footprint_mb, 0)} for model`);
  if (r.accelerator_peak_mb) parts.push(`${num(r.accelerator_peak_mb, 0)} GPU`);
  return el("td", { class: "num", title: `RSS peak ${num(r.peak_rss_mb, 0)} MiB` },
    num(r.peak_footprint_mb ?? r.peak_rss_mb, 0),
    parts.length ? el("small", {}, ` (${parts.join(", ")})`) : null);
}

let rerender = () => {};

export function renderModels(section, render) {
  rerender = render;
  const cols = columns();
  const column = cols.find((candidate) => candidate.key === sortKey) || cols[2];
  const rows = [...models()].sort((a, b) => {
    const left = column.value(a) ?? -Infinity;
    const right = column.value(b) ?? -Infinity;
    const order = left < right ? -1 : left > right ? 1 : 0;
    return sortDescending ? -order : order;
  });
  const controls = el("div", { class: "controls" },
    el("label", {}, "Thresholds: ",
      el("select", {
        onchange: (event) => { setThresholdMode(event.target.value); render(); },
      },
      el("option", { value: "default", selected: state.thresholdMode === "default" },
        "Each model's default (0.5)"),
      el("option", { value: "best", selected: state.thresholdMode === "best" }, "Best F1 per model"),
      state.thresholdMode === "custom" ? el("option", { value: "custom", selected: true }, "Custom") : null)),
    el("span", { class: "muted small" },
      "Score models flag a sentence when its probability ≥ threshold. Recall: share of tagged ",
      "moments with a flag inside the match window; chance is the recall the same number of randomly ",
      "placed flags would get. Precision: share of flags inside a tagged window; base rate is the ",
      `share of runtime inside one (${pct(state.summary.base_rate)} across all films).`));
  const head = el("tr", {}, cols.map((candidate) => {
    const sorted = candidate.key === sortKey;
    return el("th", {
      class: sorted ? "sorted" : null,
      "aria-sort": sorted ? (sortDescending ? "descending" : "ascending") : "none",
    }, el("button", {
      type: "button", class: "sort",
      onclick: () => {
        sortDescending = sorted ? !sortDescending : true;
        sortKey = candidate.key;
        focusKey = candidate.key;
        render();
      },
    }, candidate.label, sorted ? el("span", { "aria-hidden": "true" }, sortDescending ? " ▾" : " ▴") : ""));
  }));
  const body = rows.map((model) => el("tr", {}, cols.map((candidate) => candidate.cell(model))));
  section.replaceChildren(
    controls,
    el("div", { class: "table-wrap" }, el("table", { class: "models" },
      el("thead", {}, head), el("tbody", {}, body))),
    renderChart(rows),
    el("p", { class: "muted small" },
      "Peak memory is the run process's peak physical footprint (includes Metal/GPU allocations ",
      "on macOS); “for model” subtracts the footprint before the model loaded. Each model ran in ",
      "its own process over the same transcripts; transcription time is listed under Films."),
  );
  if (focusKey) {
    const index = cols.findIndex((candidate) => candidate.key === focusKey);
    focusKey = null;
    head.children[index]?.querySelector("button")?.focus();
  }
}
