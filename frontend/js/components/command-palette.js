// Paleta de comandos (Ctrl/Cmd + K): un único buscador para ir a cualquier módulo disponible,
// abrir una conversación o ejecutar una acción. Solo lista lo que existe para este usuario
// (availableExperiences filtra lo de administración) y las conversaciones que ya cargó el
// historial: no consulta nada nuevo al servidor.
// Accesible: <dialog> nativo (foco atrapado, Escape), patrón combobox + listbox con
// aria-activedescendant; flechas para moverse e Intro para abrir.
import { h } from "../dom.js";
import { icon } from "./icons.js";

const fold = (text) => String(text ?? "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const MAX_CONVERSATIONS = 8;
const MAX_MATCHES = 20;

export const isMac = () => /Mac|iPhone|iPad/.test(globalThis.navigator?.platform ?? "");
export const shortcutLabel = () => (isMac() ? "⌘K" : "Ctrl K");

/**
 * sources(): [{ group, items: [{ id, name, description?, icon, run }] }] en el orden en que se
 * muestran. Las conversaciones (grupo con `limit`) se recortan cuando no hay búsqueda.
 */
export function commandPalette({ sources }) {
  const input = h("input", {
    class: "palette-input",
    type: "text",
    role: "combobox",
    "aria-expanded": "true",
    "aria-controls": "palette-list",
    "aria-autocomplete": "list",
    "aria-label": "Buscar módulos, conversaciones y acciones",
    placeholder: "Buscar módulos, conversaciones y acciones",
    autocomplete: "off",
    spellcheck: "false",
  });
  const list = h("ul", { class: "palette-list", id: "palette-list", role: "listbox", "aria-label": "Resultados" });
  const dialog = h("dialog", { class: "palette", "aria-label": "Paleta de comandos" },
    h("div", { class: "palette-search" }, icon("search", { size: 18 }), input),
    list,
    h("div", { class: "palette-foot", "aria-hidden": "true" },
      h("span", {}, h("kbd", { class: "kbd" }, "↑"), h("kbd", { class: "kbd" }, "↓"), "moverse"),
      h("span", {}, h("kbd", { class: "kbd" }, "Intro"), "abrir"),
      h("span", {}, h("kbd", { class: "kbd" }, "Esc"), "cerrar"),
    ),
  );
  let options = [];
  let selected = 0;
  let returnFocus = null;

  // Relevancia: el nombre manda sobre la descripción (al escribir «ad», Administración antes que
  // un módulo que solo dice «adjuntos» en su descripción). Infinity = no coincide.
  function score(item, query) {
    const name = fold(item.name);
    if (name.startsWith(query)) return 0;
    if (name.split(/[\s:]+/).some((word) => word.startsWith(query))) return 1;
    if (name.includes(query)) return 2;
    if (fold(item.keywords).split(/\s+/).some((word) => word.startsWith(query))) return 3;
    if (fold(item.description).includes(query)) return 4;
    return Infinity;
  }

  function matches() {
    const query = fold(input.value.trim());
    const groups = [];
    for (const { group, items, limit } of sources()) {
      let found = items;
      if (query) {
        found = items
          .map((item, order) => ({ item, order, rank: score(item, query) }))
          .filter(({ rank }) => rank !== Infinity)
          .sort((a, b) => a.rank - b.rank || a.order - b.order)
          .map(({ item, rank }) => ({ ...item, rank }));
      }
      found = found.slice(0, query ? MAX_MATCHES : limit ?? MAX_MATCHES);
      if (found.length) groups.push({ group, items: found, best: Math.min(...found.map((item) => item.rank ?? 0)) });
    }
    // Con búsqueda, el grupo con la mejor coincidencia va primero.
    return query ? groups.sort((a, b) => a.best - b.best) : groups;
  }

  function draw() {
    const groups = matches();
    options = [];
    const nodes = [];
    for (const { group, items } of groups) {
      const groupId = `palette-group-${nodes.length}`;
      nodes.push(h("li", { class: "palette-group", id: groupId, role: "presentation" }, group));
      for (const item of items) {
        const index = options.length;
        const option = h("li", {
          class: "palette-option",
          id: `palette-option-${index}`,
          role: "option",
          "aria-selected": "false",
          "aria-describedby": groupId,
          onclick: () => choose(index),
          onmousemove: () => select(index),
        },
        icon(item.icon ?? "chat", { size: 16 }),
        h("span", { class: "palette-text" },
          h("span", { class: "palette-name" }, item.name),
          item.description ? h("span", { class: "palette-desc" }, item.description) : null,
        ));
        options.push({ node: option, item });
        nodes.push(option);
      }
    }
    if (!options.length) nodes.push(h("li", { class: "palette-empty", role: "presentation" }, "Nada coincide con la búsqueda."));
    list.replaceChildren(...nodes);
    select(0);
  }

  function select(index) {
    if (!options.length) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    selected = (index + options.length) % options.length;
    options.forEach(({ node }, i) => node.setAttribute("aria-selected", String(i === selected)));
    const node = options[selected].node;
    input.setAttribute("aria-activedescendant", node.id);
    node.scrollIntoView?.({ block: "nearest" });
  }

  function choose(index) {
    const option = options[index];
    if (!option) return;
    returnFocus = null; // la acción decide dónde queda el foco (normalmente, otra vista)
    close();
    option.item.run();
  }

  input.addEventListener("input", draw);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      select(selected + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      select(selected - 1);
    } else if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      choose(selected);
    } else if (event.key === "Escape" && typeof dialog.showModal !== "function") {
      close(); // sin <dialog> modal (navegadores antiguos, jsdom): Escape a mano
    }
  });
  // Clic en el fondo (fuera de la caja): cierra.
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) close();
  });
  dialog.addEventListener("close", () => {
    returnFocus?.focus?.();
    returnFocus = null;
  });

  function open() {
    if (dialog.open) return;
    returnFocus = document.activeElement;
    if (!dialog.isConnected) document.body.append(dialog);
    input.value = "";
    draw();
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    input.focus();
  }

  function close() {
    if (typeof dialog.close === "function" && dialog.open) dialog.close();
    else {
      dialog.removeAttribute("open");
      returnFocus?.focus?.();
      returnFocus = null;
    }
  }

  // Ctrl/Cmd + K desde cualquier sitio (también desde un campo de texto, como en los editores).
  const onKey = (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (dialog.open) close();
      else open();
    }
  };
  document.addEventListener("keydown", onKey);

  return {
    open,
    close,
    get isOpen() {
      return dialog.open || dialog.hasAttribute("open");
    },
    destroy() {
      document.removeEventListener("keydown", onKey);
      dialog.remove();
    },
  };
}
