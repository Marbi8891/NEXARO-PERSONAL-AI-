// Iconos de línea (24×24) construidos con createElementNS: sin innerHTML, sin estilos en línea
// (la CSP los bloquea) y sin dependencias. Heredan el color del texto (stroke="currentColor").
const SVG_NS = "http://www.w3.org/2000/svg";

const p = (d) => ["path", { d }];
const ICONS = {
  dashboard: [["rect", { x: 3.5, y: 3.5, width: 7, height: 7, rx: 1.5 }], ["rect", { x: 13.5, y: 3.5, width: 7, height: 4.5, rx: 1.5 }], ["rect", { x: 13.5, y: 11, width: 7, height: 9.5, rx: 1.5 }], ["rect", { x: 3.5, y: 13.5, width: 7, height: 7, rx: 1.5 }]],
  chat: [p("M20.5 11.5a8 8 0 0 1-11.7 7.1L3.5 20l1.4-4.9A8 8 0 1 1 20.5 11.5z")],
  agents: [["rect", { x: 4, y: 8, width: 16, height: 12, rx: 3 }], p("M12 4v4"), p("M9 13.5v1.5"), p("M15 13.5v1.5")],
  models: [["rect", { x: 7, y: 7, width: 10, height: 10, rx: 1.5 }], p("M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4")],
  prompts: [p("M5 5.5A2.5 2.5 0 0 1 7.5 3H19v15H7.5A2.5 2.5 0 0 0 5 20.5z"), p("M5 20.5A2.5 2.5 0 0 0 7.5 21H19"), p("M9 8h6M9 11.5h4")],
  documents: [p("M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"), p("M14 3v5h5"), p("M9 13h6M9 17h4")],
  security: [p("M12 3l7.5 3v5.5c0 4.6-3.1 8-7.5 9.5-4.4-1.5-7.5-4.9-7.5-9.5V6z"), p("M9 12l2 2 4-4")],
  finance: [p("M4 20h16"), p("M5 16l4.5-4.5 3.5 3.5L19 9"), p("M15 9h4v4")],
  organizations: [["circle", { cx: 9, cy: 8.5, r: 3.5 }], p("M3 20a6 6 0 0 1 12 0"), p("M16 5.2a3.5 3.5 0 0 1 0 6.6"), p("M18 14.5a6 6 0 0 1 3 5.5")],
  developer: [p("M9 7.5L4.5 12 9 16.5"), p("M15 7.5l4.5 4.5-4.5 4.5")],
  settings: [p("M4 7h9M17 7h3M4 17h3M11 17h9"), ["circle", { cx: 15, cy: 7, r: 2 }], ["circle", { cx: 9, cy: 17, r: 2 }]],
  admin: [["rect", { x: 3.5, y: 4, width: 17, height: 7, rx: 1.5 }], ["rect", { x: 3.5, y: 13, width: 17, height: 7, rx: 1.5 }], p("M7 7.5h.01M7 16.5h.01")],
  menu: [p("M4 7h16M4 12h16M4 17h16")],
  close: [p("M6 6l12 12M18 6L6 18")],
  collapse: [["rect", { x: 3.5, y: 4, width: 17, height: 16, rx: 2 }], p("M9 4v16"), p("M15.5 10l-2 2 2 2")],
  expand: [["rect", { x: 3.5, y: 4, width: 17, height: 16, rx: 2 }], p("M9 4v16"), p("M13.5 10l2 2-2 2")],
  copy: [["rect", { x: 8.5, y: 8.5, width: 12, height: 12, rx: 2 }], p("M15.5 8.5V5.5a2 2 0 0 0-2-2h-8a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h3")],
  check: [p("M5 12.5l4.5 4.5L19 7.5")],
  plus: [p("M12 5v14M5 12h14")],
  edit: [p("M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z"), p("M13.5 6.5l4 4")],
  search: [["circle", { cx: 11, cy: 11, r: 6.5 }], p("M20 20l-4.2-4.2")],
  send: [p("M12 19V5"), p("M6 11l6-6 6 6")],
  stop: [["rect", { x: 7, y: 7, width: 10, height: 10, rx: 1.5 }]],
  attach: [p("M20 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9")],
  chevron: [p("M7 10l5 5 5-5")],
  more: [["circle", { cx: 6, cy: 12, r: 1 }], ["circle", { cx: 12, cy: 12, r: 1 }], ["circle", { cx: 18, cy: 12, r: 1 }]],
  projects: [p("M3.5 7.5A2 2 0 0 1 5.5 5.5h4l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z")],
  context: [p("M12 3.5l8.5 4.5-8.5 4.5L3.5 8z"), p("M3.5 12l8.5 4.5 8.5-4.5"), p("M3.5 16l8.5 4.5 8.5-4.5")],
  grid: [["rect", { x: 4, y: 4, width: 6, height: 6, rx: 1.5 }], ["rect", { x: 14, y: 4, width: 6, height: 6, rx: 1.5 }], ["rect", { x: 4, y: 14, width: 6, height: 6, rx: 1.5 }], ["rect", { x: 14, y: 14, width: 6, height: 6, rx: 1.5 }]],
  star: [p("M12 4l2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z")],
  library: [p("M5 4v16M10 4v16"), p("M14.5 4.8l4.6 14.4")],
  writing: [p("M4 19.5h16"), p("M6 15.5l8.5-8.5a2.1 2.1 0 0 1 3 3L9 18.5H6z")],
  datalab: [["rect", { x: 3.5, y: 4, width: 17, height: 16, rx: 2 }], p("M3.5 9h17M9 9v11")],
  files: [p("M6 3.5h8l4 4V20a.5.5 0 0 1-.5.5h-11.5a.5.5 0 0 1-.5-.5V4a.5.5 0 0 1 .5-.5z"), p("M14 3.5v4h4"), p("M9 13h6M9 16.5h6")],
  career: [["rect", { x: 3.5, y: 7, width: 17, height: 13, rx: 2 }], p("M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7"), p("M3.5 12.5h17")],
  factory: [p("M3.5 20h17"), p("M5 20V10l5 3V10l5 3V5h4v15")],
  learning: [p("M12 6.5C10 5 7 4.5 3.5 5v13c3.5-.5 6.5 0 8.5 1.5 2-1.5 5-2 8.5-1.5V5C17 4.5 14 5 12 6.5z"), p("M12 6.5v13")],
  trash: [p("M4 7h16"), p("M9 7V4.5h6V7"), p("M6.5 7l1 13h9l1-13")],
  thumbUp: [p("M7 10.5v9.5H4.5v-9.5z"), p("M7 10.5l3.5-7a2 2 0 0 1 2.5 2.2l-.7 3.8h5.4a2 2 0 0 1 2 2.4l-1.3 6.5a2 2 0 0 1-2 1.6H7")],
  thumbDown: [p("M17 13.5V4h2.5v9.5z"), p("M17 13.5l-3.5 7a2 2 0 0 1-2.5-2.2l.7-3.8H6.3a2 2 0 0 1-2-2.4l1.3-6.5A2 2 0 0 1 7.6 4H17")],
};

/** Icono decorativo (aria-hidden). El nombre accesible lo pone siempre el control que lo contiene. */
export function icon(name, { size = 18 } = {}) {
  const svg = document.createElementNS(SVG_NS, "svg");
  for (const [key, value] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": "1.75", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false", class: "icon" })) {
    svg.setAttribute(key, String(value));
  }
  for (const [tag, attrs] of ICONS[name] ?? []) {
    const child = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) child.setAttribute(key, String(value));
    svg.append(child);
  }
  return svg;
}
