// Historial de conversaciones de la barra lateral.
// Mantiene la API existente y añade favoritos locales, filtros, búsqueda más clara y grupos mensuales.
import { api } from "../api.js";
import { clear, h, parseDate } from "../dom.js";
import { navigate } from "../router.js";
import { getUser, rememberConversation } from "../state.js";
import { confirmDialog, promptDialog } from "./dialog.js";
import { icon } from "./icons.js";
import { toast } from "./toast.js";

const fold = (text) => String(text ?? "").normalize("NFD").replace(/\\p{Diacritic}/gu, "").toLowerCase();
const DAY = 86_400_000;
const favoriteKey = () => `nexaro_history_favorites:${getUser()?.id ?? "anonymous"}`;

function readFavorites() {
  try {
    const value = JSON.parse(localStorage.getItem(favoriteKey()) ?? "[]");
    return new Set(Array.isArray(value) ? value.filter((id) => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

function saveFavorites(favorites) {
  try {
    localStorage.setItem(favoriteKey(), JSON.stringify([...favorites]));
  } catch {
    toast("No se pudieron guardar los favoritos en este navegador.", { error: true });
  }
}

// Agrupa por fecha local, evitando asumir que todos los meses antiguos son iguales.
export function dateGroup(value, now = new Date()) {
  const date = parseDate(value);
  if (!date) return "Anteriores";
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const time = date.getTime();
  if (time >= today) return "Hoy";
  if (time >= today - DAY) return "Ayer";
  if (time >= today - 7 * DAY) return "Últimos 7 días";
  if (time >= today - 30 * DAY) return "Últimos 30 días";
  if (date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth()) return "Este mes";
  return new Intl.DateTimeFormat("es-ES", { month: "long", year: "numeric" }).format(date);
}

const dateRank = (label) => {
  const fixed = ["Hoy", "Ayer", "Últimos 7 días", "Últimos 30 días", "Este mes"];
  const index = fixed.indexOf(label);
  return index < 0 ? 5 : index;
};

export function conversationHistory() {
  let items = [];
  let active = null;
  let query = "";
  let failed = null;
  let filter = "all";
  let favorites = readFavorites();

  const search = h("input", {
    id: "history-search",
    class: "history-search",
    type: "search",
    placeholder: "Buscar conversaciones",
    "aria-label": "Buscar conversaciones por título o último mensaje",
    autocomplete: "off",
    oninput: (event) => {
      query = fold(event.target.value.trim());
      clearButton.hidden = !event.target.value;
      draw();
    },
  });
  const clearButton = h("button", {
    class: "history-clear",
    type: "button",
    "aria-label": "Limpiar búsqueda",
    title: "Limpiar búsqueda",
    hidden: true,
    onclick: () => { search.value = ""; query = ""; clearButton.hidden = true; search.focus(); draw(); },
  }, icon("close", { size: 14 }));
  const searchWrap = h("div", { class: "history-search-wrap" }, icon("search", { size: 16 }), search, clearButton);
  const filters = h("div", { class: "history-filters", role: "group", "aria-label": "Filtrar conversaciones" });
  const list = h("div", { class: "conversation-list", "aria-live": "polite" });
  const count = h("span", { class: "history-count", role: "status" });
  const element = h("section", { class: "history", "aria-label": "Conversaciones" }, searchWrap, filters, count, list);

  function setFilter(next) {
    filter = next;
    draw();
  }

  function renderFilters() {
    filters.replaceChildren(
      h("button", { class: `history-filter${filter === "all" ? " active" : ""}`, type: "button", "aria-pressed": String(filter === "all"), onclick: () => setFilter("all") }, "Todas"),
      h("button", { class: `history-filter${filter === "favorites" ? " active" : ""}`, type: "button", "aria-pressed": String(filter === "favorites"), onclick: () => setFilter("favorites") }, icon("star", { size: 13 }), "Favoritas"),
    );
  }

  function row(item) {
    const title = item.title || item.preview || "Conversación";
    const current = item.id === active;
    const favorite = favorites.has(item.id);
    const preview = item.preview && item.preview !== title ? item.preview : "";
    const date = parseDate(item.last_activity ?? item.created_at);
    const timeLabel = date ? new Intl.DateTimeFormat("es-ES", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" }).format(date) : "";
    return h("div", { class: `history-row${current ? " is-active" : ""}` },
      h("button", {
        class: `history-item${current ? " active" : ""}`,
        type: "button",
        title,
        "aria-current": current ? "page" : null,
        onclick: () => navigate(`/chat/${encodeURIComponent(item.id)}`),
      },
      h("span", { class: "history-title" }, title),
      preview ? h("span", { class: "history-preview" }, preview) : null,
      h("span", { class: "history-meta" }, timeLabel),
      ),
      h("button", {
        class: `history-action history-favorite${favorite ? " is-favorite" : ""}`,
        type: "button",
        "aria-label": favorite ? `Quitar de favoritos: ${title}` : `Añadir a favoritos: ${title}`,
        "aria-pressed": String(favorite),
        title: favorite ? "Quitar de favoritos" : "Añadir a favoritos",
        onclick: () => toggleFavorite(item.id),
      }, icon("star", { size: 14 })),
      h("button", { class: "history-action history-rename", type: "button", "aria-label": `Renombrar la conversación: ${title}`, title: "Renombrar", onclick: () => rename(item.id, title) }, icon("edit", { size: 14 })),
      h("button", { class: "history-action history-delete", type: "button", "aria-label": `Eliminar la conversación: ${title}`, title: "Eliminar", onclick: () => remove(item.id) }, icon("trash", { size: 14 })),
    );
  }

  function toggleFavorite(id) {
    favorites = readFavorites();
    if (favorites.has(id)) favorites.delete(id);
    else favorites.add(id);
    saveFavorites(favorites);
    renderFilters();
    draw();
  }

  function draw() {
    clear(list);
    favorites = readFavorites();
    if (failed) {
      count.textContent = "";
      list.append(h("p", { class: "history-empty" }, failed));
      return;
    }
    const matching = items.filter((item) => {
      const matchesQuery = !query || fold(`${item.title ?? ""} ${item.preview ?? ""}`).includes(query);
      const matchesFilter = filter !== "favorites" || favorites.has(item.id);
      return matchesQuery && matchesFilter;
    });
    count.textContent = query || filter === "favorites" ? `${matching.length} de ${items.length} conversaciones` : `${items.length} conversaciones`;
    if (!items.length) {
      list.append(h("div", { class: "history-empty-state" }, icon("chat", { size: 20 }), h("p", {}, "Aún no hay conversaciones."), h("span", {}, "Cuando empieces un chat, aparecerá aquí.")));
      return;
    }
    if (!matching.length) {
      list.append(h("p", { class: "history-empty" }, filter === "favorites" && !query ? "Todavía no tienes conversaciones favoritas." : "Ninguna conversación coincide con la búsqueda."));
      return;
    }

    const pinned = matching.filter((item) => favorites.has(item.id));
    if (pinned.length && filter === "all" && !query) {
      list.append(h("h2", { class: "history-heading history-heading-pinned" }, "Favoritas"), ...pinned.map(row));
    }
    const regular = matching.filter((item) => !(filter === "all" && !query && favorites.has(item.id)));
    const groups = new Map();
    for (const item of regular) {
      const name = dateGroup(item.last_activity ?? item.created_at);
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(item);
    }
    const names = [...groups.keys()].sort((a, b) => dateRank(a) - dateRank(b) || b.localeCompare(a, "es"));
    for (const name of names) {
      list.append(h("h2", { class: "history-heading" }, name), ...groups.get(name).map(row));
    }
  }

  async function refresh() {
    try {
      const data = await api.conversations();
      items = Array.isArray(data.conversations) ? data.conversations : [];
      failed = null;
    } catch (error) {
      failed = error.message || "No se pudo cargar el historial.";
    }
    draw();
  }

  async function rename(id, current) {
    const title = await promptDialog({ title: "Renombrar conversación", label: "Título", value: current, confirmLabel: "Renombrar", maxLength: 120 });
    if (title === null || title.trim() === current) return null;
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
    favorites.delete(id);
    saveFavorites(favorites);
    toast("Conversación eliminada.");
    if (id === active) {
      rememberConversation(null);
      active = null;
      navigate("/chat");
    }
    await refresh();
  }

  const onShortcut = (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      search.focus();
      search.select();
    }
  };
  document.addEventListener("keydown", onShortcut);
  renderFilters();

  return {
    element,
    refresh,
    rename,
    remove,
    focusSearch: () => search.focus(),
    destroy: () => document.removeEventListener("keydown", onShortcut),
    setActive(id) {
      active = id;
      draw();
    },
  };
}
