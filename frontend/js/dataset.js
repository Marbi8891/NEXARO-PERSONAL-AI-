// Data Lab (ADR-0028): lectura, tipos, estadísticas, limpieza y exportación EN EL NAVEGADOR.
// Los datos no se suben ni se guardan. Sin DOM: funciones puras, probadas en tests/frontend/e2e.mjs.

export const MAX_BYTES = 10 * 1024 * 1024;
export const MAX_ROWS = 100_000;
export const MAX_COLUMNS = 200;
const DELIMITERS = [",", ";", "\t", "|"];

export class DatasetError extends Error {}

// ---------- Lectura ----------

// Separador más frecuente y constante fuera de comillas en las primeras líneas.
export function detectDelimiter(text) {
  const lines = [];
  let line = "";
  let quoted = false;
  for (const char of text.slice(0, 20_000)) {
    if (char === '"') quoted = !quoted;
    if ((char === "\n" || char === "\r") && !quoted) {
      if (line) lines.push(line);
      line = "";
      if (lines.length >= 10) break;
    } else line += char;
  }
  if (line && lines.length < 10) lines.push(line);
  let best = ",";
  let bestScore = 0;
  for (const delimiter of DELIMITERS) {
    const counts = lines.map((l) => {
      let count = 0;
      let inQuotes = false;
      for (const char of l) {
        if (char === '"') inQuotes = !inQuotes;
        else if (char === delimiter && !inQuotes) count += 1;
      }
      return count;
    });
    const first = counts[0] ?? 0;
    const consistent = counts.filter((c) => c === first).length;
    const score = first > 0 ? consistent * 1000 + first : 0;
    if (score > bestScore) {
      best = delimiter;
      bestScore = score;
    }
  }
  return best;
}

// CSV (RFC 4180): comillas, comillas dobles escapadas, saltos de línea dentro de comillas, CRLF.
export function parseDelimited(text, delimiter = detectDelimiter(text)) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (quoted) {
      if (char === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else quoted = false;
      } else cell += char;
    } else if (char === '"' && cell === "") quoted = true;
    else if (char === delimiter) {
      row.push(cell);
      cell = "";
    } else if (char === "\n" || char === "\r") {
      if (char === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      if (rows.length > MAX_ROWS + 1) throw new DatasetError(`Más de ${MAX_ROWS.toLocaleString("es-ES")} filas: divide el archivo.`);
    } else cell += char;
  }
  if (cell !== "" || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => !(r.length === 1 && r[0] === ""));
}

function uniqueHeaders(header) {
  const seen = new Map();
  return header.map((raw, index) => {
    const base = String(raw ?? "").trim() || `columna_${index + 1}`;
    const count = seen.get(base) ?? 0;
    seen.set(base, count + 1);
    return count ? `${base} (${count + 1})` : base;
  });
}

function fromTable(name, table) {
  if (!table.length) throw new DatasetError("El archivo está vacío.");
  const [header, ...body] = table;
  if (header.length > MAX_COLUMNS) throw new DatasetError(`Más de ${MAX_COLUMNS} columnas.`);
  if (body.length > MAX_ROWS) throw new DatasetError(`Más de ${MAX_ROWS.toLocaleString("es-ES")} filas: divide el archivo.`);
  const names = uniqueHeaders(header);
  const rows = body.map((r) => names.map((_, i) => (r[i] === undefined || r[i] === null ? "" : String(r[i]))));
  return withTypes({ name, columns: names.map((n) => ({ name: n, type: "text" })), rows });
}

const cellText = (value) => (value === null || value === undefined ? "" : typeof value === "object" ? JSON.stringify(value) : String(value));

export function parseJson(name, text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new DatasetError("El JSON no es válido.");
  }
  if (data && !Array.isArray(data) && typeof data === "object") {
    const list = Object.values(data).find(Array.isArray); // { "datos": [...] }
    if (list) data = list;
  }
  if (!Array.isArray(data) || !data.length) throw new DatasetError("El JSON debe ser una lista de objetos o de filas.");
  if (Array.isArray(data[0])) return fromTable(name, data.map((r) => (Array.isArray(r) ? r.map(cellText) : [cellText(r)])));
  if (typeof data[0] !== "object" || data[0] === null) throw new DatasetError("El JSON debe ser una lista de objetos o de filas.");
  const keys = [];
  const known = new Set();
  for (const item of data.slice(0, 1000)) {
    for (const key of Object.keys(item ?? {})) {
      if (!known.has(key)) {
        known.add(key);
        keys.push(key);
      }
    }
  }
  return fromTable(name, [keys, ...data.map((item) => keys.map((key) => cellText(item?.[key])))]);
}

export function readDataset(name, text) {
  if (text.length > MAX_BYTES) throw new DatasetError("El archivo supera 10 MB.");
  const clean = text.replace(/^﻿/, "");
  return /\.json$/i.test(name) || /^\s*[[{]/.test(clean) ? parseJson(name, clean) : fromTable(name, parseDelimited(clean));
}

// ---------- Tipos ----------

// Números en formato internacional («1234.5») y español («1.234,5», «12,5»).
export function parseNumber(raw) {
  const text = String(raw).trim().replace(/\s/g, "");
  if (!text) return null;
  if (/^-?\d+(\.\d+)?([eE][-+]?\d+)?$/.test(text)) return Number(text);
  if (/^-?\d{1,3}(\.\d{3})+(,\d+)?$/.test(text)) return Number(text.replace(/\./g, "").replace(",", "."));
  if (/^-?\d+,\d+$/.test(text)) return Number(text.replace(",", "."));
  return null;
}
const BOOLEANS = new Set(["true", "false", "sí", "si", "no", "yes"]);
const isDate = (text) => /^\d{4}-\d{2}-\d{2}([T ][\d:.]+Z?)?$/.test(text) || /^\d{1,2}\/\d{1,2}\/\d{4}$/.test(text);

function inferType(values) {
  const filled = values.filter((v) => v.trim() !== "");
  if (!filled.length) return "empty";
  if (filled.every((v) => parseNumber(v) !== null)) return "number";
  if (filled.every((v) => BOOLEANS.has(v.trim().toLowerCase()))) return "boolean";
  if (filled.every((v) => isDate(v.trim()))) return "date";
  return "text";
}

export function withTypes(dataset) {
  return {
    ...dataset,
    columns: dataset.columns.map((column, index) => ({ name: column.name, type: inferType(dataset.rows.map((r) => r[index])) })),
  };
}

// ---------- Estadísticas ----------

const round = (n) => (Number.isFinite(n) ? Math.round(n * 1000) / 1000 : null);

export function columnStats(dataset, index) {
  const { type, name } = dataset.columns[index];
  const values = dataset.rows.map((r) => r[index]);
  const filled = values.filter((v) => v.trim() !== "");
  const stats = { name, type, missing: values.length - filled.length, unique: new Set(filled).size, min: null, max: null, mean: null, median: null, top: [] };
  if (type === "number") {
    const numbers = filled.map(parseNumber).sort((a, b) => a - b);
    if (numbers.length) {
      const middle = Math.floor(numbers.length / 2);
      stats.min = round(numbers[0]);
      stats.max = round(numbers[numbers.length - 1]);
      stats.mean = round(numbers.reduce((sum, n) => sum + n, 0) / numbers.length);
      stats.median = round(numbers.length % 2 ? numbers[middle] : (numbers[middle - 1] + numbers[middle]) / 2);
    }
  } else {
    const counts = new Map();
    for (const value of filled) counts.set(value, (counts.get(value) ?? 0) + 1);
    stats.top = [...counts].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0]))).slice(0, 5);
    if (type === "date" && filled.length) {
      const sorted = [...filled].sort();
      stats.min = sorted[0];
      stats.max = sorted[sorted.length - 1];
    }
  }
  return stats;
}

/** Lo que se envía al modelo (y se enseña antes): esquema, estadísticas y unas filas de muestra. */
export function summarize(dataset, { sampleRows = 10 } = {}) {
  return {
    name: dataset.name,
    rows: dataset.rows.length,
    columns: dataset.columns.map((_, i) => columnStats(dataset, i)),
    sample: dataset.rows.slice(0, sampleRows).map((row) => row.map((value, i) => (dataset.columns[i].type === "number" ? parseNumber(value) : value))),
  };
}

// ---------- Filtros ----------

export function filterRows(dataset, { query = "", column = null, operator = "contains", value = "" } = {}) {
  const needle = query.trim().toLowerCase();
  let rows = needle ? dataset.rows.filter((r) => r.some((cell) => cell.toLowerCase().includes(needle))) : dataset.rows;
  if (column !== null && value !== "") {
    const numeric = dataset.columns[column]?.type === "number";
    const target = numeric ? parseNumber(value) : value.toLowerCase();
    rows = rows.filter((r) => {
      const raw = r[column];
      if (numeric && target !== null && operator !== "contains") {
        const n = parseNumber(raw);
        if (n === null) return false;
        return operator === "eq" ? n === target : operator === "gt" ? n > target : n < target;
      }
      const text = raw.toLowerCase();
      return operator === "eq" ? text === String(target) : text.includes(String(target));
    });
  }
  return rows;
}

// ---------- Limpieza (cada operación devuelve un conjunto nuevo) ----------

export const CLEANERS = {
  trim: { label: "Quitar espacios sobrantes", run: (d) => ({ ...d, rows: d.rows.map((r) => r.map((c) => c.trim().replace(/\s+/g, " "))) }) },
  emptyRows: { label: "Eliminar filas vacías", run: (d) => ({ ...d, rows: d.rows.filter((r) => r.some((c) => c.trim() !== "")) }) },
  duplicates: {
    label: "Eliminar filas duplicadas",
    run: (d) => {
      const seen = new Set();
      return { ...d, rows: d.rows.filter((r) => { const key = JSON.stringify(r); if (seen.has(key)) return false; seen.add(key); return true; }) };
    },
  },
};

export function clean(dataset, operation) {
  return withTypes(CLEANERS[operation].run(dataset));
}

export function dropColumn(dataset, index) {
  return { ...dataset, columns: dataset.columns.filter((_, i) => i !== index), rows: dataset.rows.map((r) => r.filter((_, i) => i !== index)) };
}

// ---------- Gráfico ----------

/** Barras para una columna: histograma (10 tramos) si es numérica; si no, los 10 valores más frecuentes. */
export function chartSeries(dataset, index, { bins = 10 } = {}) {
  const column = dataset.columns[index];
  const filled = dataset.rows.map((r) => r[index]).filter((v) => v.trim() !== "");
  if (column.type === "number") {
    const numbers = filled.map(parseNumber);
    if (!numbers.length) return [];
    // Sin Math.min(...numbers): con 100 000 filas el spread desborda la pila.
    const min = numbers.reduce((a, b) => (b < a ? b : a), Infinity);
    const max = numbers.reduce((a, b) => (b > a ? b : a), -Infinity);
    const width = (max - min) / bins || 1;
    const series = Array.from({ length: max === min ? 1 : bins }, (_, i) => ({ label: `${round(min + i * width)}–${round(min + (i + 1) * width)}`, count: 0 }));
    for (const n of numbers) series[Math.min(series.length - 1, Math.floor((n - min) / width))].count += 1;
    return series;
  }
  const counts = new Map();
  for (const value of filled) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([label, count]) => ({ label, count }));
}

// ---------- Exportación ----------

const csvCell = (value) => (/[",\n\r;]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value);
export function toCsv(dataset, rows = dataset.rows) {
  return [dataset.columns.map((c) => csvCell(c.name)), ...rows.map((r) => r.map(csvCell))].map((r) => r.join(",")).join("\r\n");
}
export function toJson(dataset, rows = dataset.rows) {
  const typed = (value, i) => (dataset.columns[i].type === "number" ? parseNumber(value) : value);
  return JSON.stringify(rows.map((r) => Object.fromEntries(dataset.columns.map((c, i) => [c.name, typed(r[i], i)]))), null, 2);
}
