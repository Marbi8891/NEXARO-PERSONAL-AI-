// Historial de conversaciones de la barra lateral: búsqueda, grupos por fecha, renombrar y borrar.
// Vive en el marco (no en el chat) para estar disponible desde cualquier pantalla.
// La búsqueda filtra en el navegador la lista que ya devuelve GET /api/conversations (título y
// último mensaje); no consulta el contenido completo de las conversaciones.
import { api } from "../api.js";
import { clear, h, parseDate } from "../dom.js";
import { navigate } from "../router.js";
import { rememberConversation } from "../state.js";
import { confirmDialog, promptDialog } from "./dialog.js";
import { icon } from "./icons.js";
import { toast } from "./toast.js";

const fold = (text) => String(text ?? "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const DAY = 86_400_000;

// Grupo por antigüedad respecto al inicio del día local.
export function dateGroup(value, now = new Date()) {
  const date = parseDate(value);
  if (!date) return "Anteriores";
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const time = date.getTime();
  if (time >= today) return "Hoy";
  if (time >= today - DAY) return "Ayer";
  if (time >= today - 7 * DAY) return "Últimos 7 días";
  if (time >= today - 30 * DAY) return "Últimos 30 días";
  return "Anteriores";
}
const ORDER = ["Hoy", "Ayer", "Últimos 7 días", "Últimos 30 días", "Anteriores"];

export function conversationHistory() {
  let items = [];
  let active = null;
  let query = "";
  let failed = null;

  const search = h("input", {
    id: "history-search",
    class: "history-search",
    type: "search",
    placeholder: "Filtrar conversaciones",
    "aria-label": "Filtrar conversaciones",
    autocomplete: "off",
    oninput: (event) => {
      query = fold(event.target.value.trim());
      draw();
    },
  });
  const list = h("div", { class: "conversation-list" });
  const element = h("section", { class: "history", "aria-label": "Conversaciones" }, h("div", { class: "history-search-wrap" }, icon("search", { size: 16 }), search), list);

  function row(item) {
    const title = item.title || item.preview || "Conversación";
    const current = item.id === active;
    return h(
      "div",
      { class: "history-row" },
      h(
        "button",
        { class: `history-item${current ? " active" : ""}`, type: "button", title, "aria-current": current ? "true" : null, onclick: () => navigate(`/chat/${encodeURIComponent(item.id)}`) },
        h("span", { class: "history-title" }, title),
      ),
      h("button", { class: "history-action history-rename", type: "button", "aria-label": `Renombrar la conversación: ${title}`, title: "Renombrar", onclick: () => rename(item.id, title) }, icon("edit", { size: 15 })),
      h("button", { class: "history-action history-delete", type: "button", "aria-label": `Eliminar la conversación: ${title}`, title: "Eliminar", onclick: () => remove(item.id) }, icon("trash", { size: 15 })),
    );
  }

  function draw() {
    clear(list);
    if (failed) return list.append(h("p", { class: "history-empty" }, failed));
    const visible = query ? items.filter((item) => fold(`${item.title ?? ""} ${item.preview ?? ""}`).includes(query)) : items;
    if (!items.length) return list.append(h("p", { class: "history-empty" }, "Aún no hay conversaciones."));
    if (!visible.length) return list.append(h("p", { class: "history-empty" }, "Ninguna conversación coincide."));
    const groups = new Map();
    for (const item of visible) {
      const name = dateGroup(item.last_activity ?? item.created_at);
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(item);
    }
    for (const name of ORDER) {
      if (!groups.has(name)) continue;
      list.append(h("h2", { class: "history-heading" }, name), ...groups.get(name).map(row));
    }
  }

  async function refresh() {
    try {
      ({ conversations: items } = await api.conversations());
      failed = null;
    } catch (error) {
      failed = error.message;
    }
    draw();
  }

  async function rename(id, current) {
    const title = await promptDialog({ title: "Renombrar conversación", label: "Título", value: current, confirmLabel: "Renombrar", maxLength: 120 });
    if (title === null || title === current) return null;
    let saved;
    try {
      saved = await api.renameConversation(id, title);
    } catch (error) {
      toast(error.message, { error: true });
      return null;
    }
    toast("Conversación renombrada.");
    await refresh();
    return saved?.title ?? title.trim();
  }

  async function remove(id) {
    const confirmed = await confirmDialog({
      title: "Eliminar conversación",
      message: "Se borrarán la conversación y todos sus mensajes. No se puede deshacer.",
      confirmLabel: "Eliminar",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await api.deleteConversation(id);
    } catch (error) {
      if (error.status !== 404) {
        toast(error.message, { error: true });
        return;
      }
    }
    toast("Conversación eliminada.");
    if (id === active) {
      rememberConversation(null);
      active = null;
      navigate("/chat");
    }
    await refresh();
  }

  return {
    element,
    refresh,
    rename,
    remove,
    focusSearch: () => search.focus(),
    // Conversaciones ya cargadas (las usa la paleta de comandos sin pedir nada al servidor).
    items: () => [...items],
    setActive(id) {
      active = id;
      draw();
    },
  };
}
