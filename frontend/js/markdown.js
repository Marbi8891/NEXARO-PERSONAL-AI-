// Markdown mínimo y seguro: se construye con nodos DOM (nunca innerHTML), de modo que el HTML que
// devuelva el modelo se ve como texto. Soporta bloques de código, listas, títulos, negrita,
// cursiva, código en línea y tablas. No genera enlaces ni imágenes a propósito.
import { h } from "./dom.js";
import { highlight } from "./highlight.js";

const INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*)/g;

export function renderInline(text) {
  const nodes = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("`")) nodes.push(h("code", { class: "inline-code" }, token.slice(1, -1)));
    else if (token.startsWith("**")) nodes.push(h("strong", {}, token.slice(2, -2)));
    else nodes.push(h("em", {}, token.slice(1, -1)));
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function paragraph(lines) {
  const children = [];
  lines.forEach((line, index) => {
    if (index) children.push(h("br"));
    children.push(...renderInline(line));
  });
  return h("p", {}, children);
}

// Bloque de código: cabecera con el lenguaje y «Copiar» (el texto original, no el resaltado).
function codeBlock(code, lang) {
  const label = h("span", {}, "Copiar");
  const copy = h("button", { class: "code-copy", type: "button", "aria-label": "Copiar código" }, label);
  copy.addEventListener("click", async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("sin portapapeles");
      await navigator.clipboard.writeText(code);
      label.textContent = "Copiado";
    } catch {
      label.textContent = "No se pudo copiar";
    }
    setTimeout(() => { label.textContent = "Copiar"; }, 1600);
  });
  const attrs = lang ? { "data-lang": lang } : {};
  return h("div", { class: "code" },
    h("div", { class: "code-head" }, h("span", { class: "code-lang" }, lang || "código"), copy),
    h("pre", { class: "code-block", ...attrs }, h("code", {}, highlight(code, lang))),
  );
}

// Tabla GFM: fila de cabecera, fila separadora (---, :--:, ...) y filas de datos.
const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
const isTableStart = (lines, index) =>
  /^\s*\|.*\|\s*$/.test(lines[index]) && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[index + 1] ?? "");

function table(lines) {
  const [head, , ...body] = lines;
  const align = cells(lines[1]).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : null));
  const cell = (tag, text, i) => h(tag, align[i] ? { class: `align-${align[i]}` } : {}, renderInline(text));
  return h("div", { class: "md-table" },
    h("table", {},
      h("thead", {}, h("tr", {}, cells(head).map((text, i) => cell("th", text, i)))),
      h("tbody", {}, body.map((line) => h("tr", {}, cells(line).map((text, i) => cell("td", text, i))))),
    ),
  );
}

// Apertura de bloque: «```», «```python» o «```python title=x». Sin expresiones regulares con
// repeticiones solapadas: una línea larga y malformada no debe costar tiempo cuadrático.
function fenceOpening(line) {
  const trimmed = line.trimStart();
  if (!trimmed.startsWith("```")) return null;
  const info = trimmed.slice(3);
  if (info.includes("`")) return null; // «```a``` suelto» no es una apertura
  const language = info.trim().split(/\s+/, 1)[0] ?? "";
  return [line, /^[\w+#.-]*$/.test(language) ? language : ""];
}

// Un bloque de código sin cerrar (streaming en curso) se muestra ya como código.
export function renderMarkdown(source) {
  const blocks = [];
  const lines = String(source).replace(/\r\n?/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const fence = fenceOpening(line);
    if (fence) {
      const body = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) body.push(lines[index++]);
      index += 1; // cierre
      blocks.push(codeBlock(body.join("\n"), fence[1]));
      continue;
    }
    if (!line.trim()) {
      index += 1;
      continue;
    }
    if (isTableStart(lines, index)) {
      const rows = [];
      while (index < lines.length && /^\s*\|.*\|\s*$/.test(lines[index])) rows.push(lines[index++]);
      blocks.push(table(rows));
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      blocks.push(h(`h${Math.min(heading[1].length + 2, 6)}`, { class: "md-heading" }, renderInline(heading[2])));
      index += 1;
      continue;
    }
    const item = line.match(/^\s*([-*]|\d+[.)])\s+(.*)$/);
    if (item) {
      const ordered = /\d/.test(item[1]);
      const items = [];
      while (index < lines.length) {
        const current = lines[index].match(/^\s*([-*]|\d+[.)])\s+(.*)$/);
        if (!current || /\d/.test(current[1]) !== ordered) break;
        items.push(h("li", {}, renderInline(current[2])));
        index += 1;
      }
      blocks.push(h(ordered ? "ol" : "ul", {}, items));
      continue;
    }
    const para = [];
    while (index < lines.length && lines[index].trim() && !/^\s*```/.test(lines[index]) && !/^(#{1,4}\s|\s*([-*]|\d+[.)])\s)/.test(lines[index]) && !isTableStart(lines, index)) {
      para.push(lines[index++]);
    }
    // Una línea que ninguna regla consume (p. ej. «```a```») se muestra como texto: sin esto el
    // bucle no avanzaría y la pestaña se quedaría colgada.
    if (!para.length) para.push(lines[index++]);
    blocks.push(paragraph(para));
  }
  return blocks;
}
