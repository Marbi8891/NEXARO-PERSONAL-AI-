// Menú desplegable accesible (patrón de divulgación): un botón que abre un panel.
// Escape lo cierra y devuelve el foco al botón; un clic fuera también lo cierra.
// Sin Popover API a propósito: el E2E corre en jsdom, que no la implementa.
import { h } from "../dom.js";

let sequence = 0;

/**
 * trigger: props del botón (class, aria-label...) y `content` (nodos del botón).
 * panelClass: clase del panel. placement: "down-start" | "down-end" | "up-start" | "up-end".
 * onOpen: se llama al abrir (para cargar o enfocar algo dentro del panel).
 */
export function popover({ trigger: { content = [], ...triggerProps } = {}, panelClass = "", placement = "down-start", panelLabel, onOpen } = {}) {
  const id = `popover-${++sequence}`;
  const panel = h("div", { class: `popover ${panelClass}`.trim(), id, "data-placement": placement, hidden: true, role: "dialog", "aria-label": panelLabel ?? triggerProps["aria-label"] ?? null });
  const button = h("button", { type: "button", "aria-expanded": "false", "aria-controls": id, "aria-haspopup": "true", ...triggerProps, onclick: () => setOpen(panel.hidden) }, content);
  const element = h("div", { class: "popover-anchor" }, button, panel);

  function setOpen(open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) onOpen?.(panel);
  }
  // Abrir desde otro control (p. ej. una sugerencia) llega en un clic que después alcanza al
  // documento: ese mismo clic no debe contar como «clic fuera».
  let ignoreClick = false;
  const outside = (event) => {
    if (ignoreClick) return;
    if (!panel.hidden && !element.contains(event.target)) setOpen(false);
  };
  const escape = (event) => {
    if (event.key === "Escape" && !panel.hidden) {
      setOpen(false);
      button.focus();
    }
  };
  document.addEventListener("click", outside);
  document.addEventListener("keydown", escape);

  return {
    element,
    button,
    panel,
    open() {
      ignoreClick = true;
      setTimeout(() => { ignoreClick = false; });
      setOpen(true);
    },
    close: () => setOpen(false),
    destroy() {
      document.removeEventListener("click", outside);
      document.removeEventListener("keydown", escape);
    },
  };
}
