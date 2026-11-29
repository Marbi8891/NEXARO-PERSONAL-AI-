// Encabezado común de las vistas: título y, si aporta algo, una línea de contexto.
import { h } from "../dom.js";

export function pageHeader({ title, description }) {
  return h(
    "header",
    { class: "page-intro" },
    h("div", { class: "page-intro-copy" }, h("h2", {}, title), description ? h("p", {}, description) : null),
  );
}
