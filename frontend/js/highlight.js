// Resaltado de sintaxis mínimo y seguro: divide el código en fragmentos (comentarios, cadenas,
// números, palabras clave) y devuelve nodos DOM. Nunca interpreta el código ni usa innerHTML.
// Cubre los lenguajes habituales en el chat; con un lenguaje desconocido solo marca cadenas y números.
import { h } from "./dom.js";

const words = (list) => new Set(list.split(" "));
const C_LIKE = "if else for while do switch case break continue return function class new this super extends implements interface import export from default const let var try catch finally throw typeof instanceof in of async await yield static public private protected void null undefined true false enum package";
const KEYWORDS = {
  python: words("def class return if elif else for while in not and or is None True False import from as with try except finally raise lambda yield global nonlocal pass break continue async await match case self print"),
  js: words(C_LIKE),
  java: words(`${C_LIKE} int long double float boolean char byte short final abstract synchronized throws`),
  c: words("int long double float char void short unsigned signed struct union enum typedef const static extern return if else for while do switch case break continue sizeof goto NULL include define"),
  go: words("func package import return if else for range switch case break continue type struct interface map chan go defer var const nil true false"),
  rust: words("fn let mut pub struct enum impl trait use mod return if else for while loop match in as ref self Self true false None Some Ok Err"),
  bash: words("if then else elif fi for in do done while case esac function return export local echo exit sudo"),
  sql: words("select from where insert into values update set delete create table drop alter join left right inner outer on group by order having limit as and or not null is in distinct primary key foreign references index"),
};
const ALIASES = { py: "python", python3: "python", javascript: "js", ts: "js", typescript: "js", jsx: "js", tsx: "js", node: "js", json: "json", kotlin: "java", cpp: "c", "c++": "c", h: "c", cs: "java", csharp: "java", sh: "bash", shell: "bash", zsh: "bash", console: "bash", rs: "rust", golang: "go", postgres: "sql", sqlite: "sql" };
const HASH_COMMENT = new Set(["python", "bash"]);
const SLASH_COMMENT = new Set(["js", "java", "c", "go", "rust"]);

function tokenizer(lang) {
  const parts = [];
  if (HASH_COMMENT.has(lang)) parts.push(String.raw`(?<com>#[^\n]*)`);
  if (SLASH_COMMENT.has(lang)) parts.push(String.raw`(?<com>\/\/[^\n]*|\/\*[\s\S]*?\*\/)`);
  if (lang === "sql") parts.push(String.raw`(?<com>--[^\n]*)`);
  parts.push(String.raw`(?<str>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\x60(?:\\.|[^\x60\\])*\x60)`);
  parts.push(String.raw`(?<num>\b\d+(?:\.\d+)?\b)`);
  parts.push(String.raw`(?<word>\b[A-Za-z_][\w]*\b)`);
  return new RegExp(parts.join("|"), "g");
}

/** Nodos de texto y <span class="tok-*"> para el código dado. */
export function highlight(code, language = "") {
  const lang = ALIASES[language.toLowerCase()] ?? language.toLowerCase();
  const keywords = KEYWORDS[lang];
  const known = keywords || lang === "json";
  if (!known) return [code];
  const nodes = [];
  let last = 0;
  for (const match of code.matchAll(tokenizer(lang))) {
    const { com, str, num, word } = match.groups;
    let kind = null;
    if (com) kind = "com";
    else if (str) kind = "str";
    else if (num) kind = "num";
    else if (word && keywords?.has(lang === "sql" ? word.toLowerCase() : word)) kind = "kw";
    if (!kind) continue;
    if (match.index > last) nodes.push(code.slice(last, match.index));
    nodes.push(h("span", { class: `tok-${kind}` }, match[0]));
    last = match.index + match[0].length;
  }
  if (last < code.length) nodes.push(code.slice(last));
  return nodes;
}
