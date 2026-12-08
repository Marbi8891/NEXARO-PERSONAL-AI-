// Códigos de recuperación recién generados (ADR-0056). Se muestran una sola vez: el servidor solo
// guarda su hash. Copiar y descargar son locales (no salen del navegador).
import { h } from "../dom.js";
import { toast } from "./toast.js";

export function recoveryCodesBlock(codes) {
  const text = `Códigos de recuperación de NEXARO\nCada código sirve una sola vez.\n\n${codes.join("\n")}\n`;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast("Códigos copiados.");
    } catch {
      toast("No se han podido copiar. Selecciónalos y cópialos a mano.", { error: true });
    }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = h("a", { href: url, download: "nexaro-codigos-recuperacion.txt" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return h(
    "div",
    { class: "recovery-codes" },
    h("p", {}, "Guárdalos en tu gestor de contraseñas o imprímelos. Cada código sirve una sola vez y no volverás a verlos."),
    h("ol", { class: "recovery-codes-list", "aria-label": "Códigos de recuperación" }, codes.map((code) => h("li", {}, h("code", {}, code)))),
    h(
      "div",
      { class: "row-actions" },
      h("button", { class: "button secondary small", type: "button", onclick: copy }, "Copiar"),
      h("button", { class: "button secondary small", type: "button", onclick: download }, "Descargar .txt"),
    ),
  );
}
