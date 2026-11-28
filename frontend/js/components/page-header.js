// Encabezado común para vistas del espacio de trabajo.
import { h } from "../dom.js";

export function pageHeader({ eyebrow = "NEXARO WORKSPACE", title, description }) {
  return h(
    "header",
    { class: "page-intro" },
    h(
      "div",
      { class: "page-intro-copy" },
      h("p", { class: "eyebrow" }, eyebrow),
      h("h2", {}, title),
      description ? h("p", {}, description) : null,
    ),
  );
}
