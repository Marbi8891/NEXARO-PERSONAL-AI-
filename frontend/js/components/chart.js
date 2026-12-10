// Gráfico de barras diarias en SVG. Una sola serie, un solo color (--accent), eje desde cero y
// alternativa textual: el resumen va en aria-label y la tabla completa en un <details>.
import { h } from "../dom.js";

const NS = "http://www.w3.org/2000/svg";
const W = 600;
const H = 160;
const PAD_TOP = 8;
const PAD_BOTTOM = 0;

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  node.append(...children);
  return node;
}

const shortDate = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

// Por defecto, una barra por día (`date`, «dd/mm»). Para otras series: `labelKey`, `formatLabel`,
// `formatValue` (p. ej. céntimos a euros), `periodNoun`/`maxWord` y `keyHeader`.
export function barChart({ data, valueKey, label, unit, labelKey = "date", formatLabel = shortDate, formatValue = String, periodNoun = "días", maxWord = "diario", keyHeader = "Día" }) {
  const max = Math.max(1, ...data.map((d) => d[valueKey]));
  const total = data.reduce((sum, d) => sum + d[valueKey], 0);
  const slot = W / data.length;
  const plot = H - PAD_TOP - PAD_BOTTOM;

  const bars = data.map((d, i) => {
    const height = Math.round((d[valueKey] / max) * plot);
    const bar = svg("rect", { class: "bar", x: i * slot + slot * 0.15, y: PAD_TOP + plot - height, width: slot * 0.7, height, rx: 2 }, svg("title", {}, `${formatLabel(d[labelKey])}: ${formatValue(d[valueKey])} ${unit}`));
    return bar;
  });
  const chart = svg(
    "svg",
    { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": `${label}: ${formatValue(total)} ${unit} en ${data.length} ${periodNoun}, máximo ${maxWord} ${formatValue(max)}.`, class: "chart" },
    svg("line", { class: "baseline", x1: 0, x2: W, y1: PAD_TOP + plot, y2: PAD_TOP + plot }),
    ...bars,
  );

  const rows = data.map((d) => h("tr", {}, h("td", {}, d[labelKey]), h("td", {}, formatValue(d[valueKey]))));
  return h(
    "figure",
    { class: "chart-figure" },
    h("figcaption", {}, label),
    chart,
    h("div", { class: "chart-axis", "aria-hidden": "true" }, h("span", {}, formatLabel(data[0][labelKey])), h("span", {}, formatLabel(data[data.length - 1][labelKey]))),
    h("details", { class: "chart-data" }, h("summary", {}, "Ver datos"), h("table", { class: "table compact" }, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, keyHeader), h("th", { scope: "col" }, unit))), h("tbody", {}, rows))),
  );
}

// Serie temporal en SVG (Control Center, ADR-0052). Una sola línea (--accent) sobre el eje de
// tiempo real; los huecos (sin muestra o valor desconocido) cortan la línea en lugar de inventar
// un tramo. Los umbrales se dibujan como líneas discontinuas con su propio color y texto.
// Alternativa textual: resumen en aria-label y tabla de datos en un <details>.
const LW = 600;
const LH = 140;

export function lineChart({ points, valueKey, label, unit, maxValue = null, thresholds = null, gapSeconds = 180, formatValue = (v) => String(v), formatTime }) {
  const valid = points.filter((p) => typeof p[valueKey] === "number");
  const values = valid.map((p) => p[valueKey]);
  const dataMax = values.length ? Math.max(...values) : 0;
  const top = maxValue ?? Math.max(1, dataMax, thresholds?.warning ?? 0) * 1.15;
  const t0 = points.length ? points[0].ts : 0;
  const t1 = points.length ? points[points.length - 1].ts : 1;
  const span = Math.max(1, t1 - t0);
  const x = (ts) => ((ts - t0) / span) * LW;
  const y = (v) => LH - (Math.min(v, top) / top) * (LH - 6);

  const segments = [];
  let current = [];
  let previous = null;
  for (const p of points) {
    const v = p[valueKey];
    if (typeof v !== "number" || (previous && p.ts - previous.ts > gapSeconds)) {
      if (current.length) segments.push(current);
      current = [];
    }
    if (typeof v === "number") current.push(`${x(p.ts).toFixed(1)},${y(v).toFixed(1)}`);
    previous = p;
  }
  if (current.length) segments.push(current);

  const marks = [];
  for (const [kind, value] of [["warning", thresholds?.warning], ["critical", thresholds?.critical]]) {
    if (typeof value !== "number" || value > top) continue;
    marks.push(svg("line", { class: `threshold ${kind}`, x1: 0, x2: LW, y1: y(value), y2: y(value) }, svg("title", {}, `Umbral ${kind === "warning" ? "de aviso" : "crítico"}: ${formatValue(value)} ${unit}`)));
  }
  const lines = segments.map((segment) =>
    segment.length === 1
      ? svg("circle", { class: "point", cx: segment[0].split(",")[0], cy: segment[0].split(",")[1], r: 2.5 })
      : svg("polyline", { class: "line", points: segment.join(" ") }),
  );
  const last = valid.length ? valid[valid.length - 1][valueKey] : null;
  const summary = values.length
    ? `${label}: último ${formatValue(last)} ${unit}, máximo ${formatValue(dataMax)} ${unit}, ${values.length} muestras.`
    : `${label}: sin muestras en el periodo.`;
  const chart = svg(
    "svg",
    { viewBox: `0 0 ${LW} ${LH}`, preserveAspectRatio: "none", role: "img", "aria-label": summary, class: "chart line-chart" },
    svg("line", { class: "baseline", x1: 0, x2: LW, y1: LH, y2: LH }),
    ...marks,
    ...lines,
  );
  const time = formatTime ?? ((ts) => new Date(ts * 1000).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }));
  const rows = valid.slice(-60).reverse().map((p) => h("tr", {}, h("td", {}, time(p.ts)), h("td", {}, formatValue(p[valueKey]))));
  return h(
    "figure",
    { class: "chart-figure line-figure" },
    h("figcaption", {}, h("span", {}, label), h("strong", { class: "mono" }, last === null ? "—" : `${formatValue(last)} ${unit}`)),
    values.length ? chart : h("p", { class: "hint chart-empty" }, "Sin muestras en el periodo."),
    points.length ? h("div", { class: "chart-axis", "aria-hidden": "true" }, h("span", {}, time(t0)), h("span", {}, time(t1))) : null,
    values.length ? h("details", { class: "chart-data" }, h("summary", {}, "Ver datos"), h("table", { class: "table compact" }, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Hora"), h("th", { scope: "col" }, unit))), h("tbody", {}, rows))) : null,
  );
}
