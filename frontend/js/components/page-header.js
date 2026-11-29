// Contexto de la vista: una línea que explica qué hay en ella. El título es el h1 de la barra
// superior (shell.setTitle); repetirlo aquí solo añadiría ruido.
import { h } from "../dom.js";

export function pageHeader({ description, actions = null }) {
  return h(
    "header",
    { class: "page-intro page-intro-compact" },
    description ? h("p", { class: "page-intro-meta" }, description) : null,
    actions,
  );
}
