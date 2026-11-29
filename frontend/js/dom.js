// Construcción del DOM sin innerHTML: todo texto entra como nodo de texto (nunca se interpreta como HTML).
const PROPERTIES = new Set(["value", "checked", "disabled", "required", "selected", "hidden", "readOnly"]);

export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") element.className = value;
    else if (key.startsWith("on") && typeof value === "function") {
      element.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (PROPERTIES.has(key)) element[key] = value;
    else element.setAttribute(key, value === true ? "" : String(value));
  }
  append(element, children);
  return element;
}

export function append(parent, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    parent.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return parent;
}

export function clear(element) {
  element.replaceChildren();
  return element;
}

// El servidor guarda las fechas en UTC (SQLite CURRENT_TIMESTAMP: «2026-11-29 06:40:12», sin zona).
// Sin zona explícita se interpretan como UTC y se muestran en la hora local del navegador.
const NAIVE = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;
export function parseDate(value) {
  if (!value) return null;
  const text = String(value);
  const date = new Date(NAIVE.test(text) ? `${text.replace(" ", "T")}Z` : text);
  return Number.isNaN(date.getTime()) ? null : date;
}

const pad = (n) => String(n).padStart(2, "0");
export function formatDate(value) {
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(value ?? ""))) return String(value); // solo fecha: sin zona que convertir
  const date = parseDate(value);
  if (!date) return value ? String(value).replace("T", " ").replace("Z", "").slice(0, 16) : "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// Fecha breve para listas («hoy, 06:40», «29 nov, 06:40», «29 nov 2025»), en la hora local.
// Si el valor no es una fecha reconocible, se usa el formato completo.
const TIME = new Intl.DateTimeFormat("es-ES", { hour: "2-digit", minute: "2-digit" });
const DAY = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short" });
const DAY_YEAR = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short", year: "numeric" });
export function shortDate(value, now = new Date()) {
  const date = parseDate(value);
  if (!date) return formatDate(value);
  if (date.toDateString() === now.toDateString()) return `hoy, ${TIME.format(date)}`;
  if (date.getFullYear() === now.getFullYear()) return `${DAY.format(date).replace(".", "")}, ${TIME.format(date)}`;
  return DAY_YEAR.format(date).replace(".", "");
}
