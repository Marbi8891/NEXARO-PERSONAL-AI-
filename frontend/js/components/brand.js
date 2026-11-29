// Logotipo de NEXARO: símbolo + nombre. Sin descriptor: el nombre basta.
import { h } from "../dom.js";

export function brand() {
  return h(
    "span",
    { class: "logo", "aria-label": "NEXARO" },
    h("img", { src: "/icons/symbol.svg", alt: "", width: "34", height: "34" }),
    h("span", { class: "brand-lockup" }, h("span", { class: "wordmark" }, "NEXARO")),
  );
}
