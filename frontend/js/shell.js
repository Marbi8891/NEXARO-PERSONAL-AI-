// Marco de la aplicación, centrado en la conversación:
// - Barra lateral: nueva conversación, Agentes, Biblioteca, búsqueda e historial por fechas; la
//   cuenta (y los módulos secundarios) abajo. Se contrae en escritorio y es un cajón en móvil.
// - Cabecera: título de la vista y, a la derecha, los controles que la vista registre (el chat
//   pone ahí el selector de modelo y su menú), la búsqueda global y los avisos.
// - Paleta de comandos (Ctrl/Cmd + K): ir a cualquier módulo, abrir una conversación o ejecutar
//   una acción desde el teclado.
import { api } from "./api.js";
import { brand } from "./components/brand.js";
import { commandPalette, shortcutLabel } from "./components/command-palette.js";
import { CONTROL_SECTIONS } from "./control-sections.js";
import { conversationHistory } from "./components/history.js";
import { icon } from "./components/icons.js";
import { notificationBell } from "./components/notifications.js";
import { userMenu } from "./components/user-menu.js";
import { clear, h } from "./dom.js";
import { availableExperiences, experiencePrefs } from "./experiences.js";
import { navigate } from "./router.js";
import { getUser, rememberConversation, rememberSidebar, rememberedSidebar, setNotice, setUser } from "./state.js";
import { LABELS as THEME_LABELS, getTheme, nextTheme, setTheme } from "./theme.js";

const HEALTH_INTERVAL_MS = 60_000;
// Vista previa sin marcas de Markdown (el último mensaje se guarda tal cual lo escribió el modelo).
const plainPreview = (text) => String(text ?? "").replace(/```[\w-]*|[`*_#>]+/g, "").replace(/\s+/g, " ").trim();

export function createShell({ user }) {
  const dot = h("span", { class: "dot", "aria-hidden": "true" });
  const statusText = h("span", { class: "status-text" }, "Comprobando conexión...");

  // Navegación compacta: Proyectos, Experiencias (launcher) y las experiencias que el usuario fija.
  const navLink = (item) => h("a", { href: item.href, "data-nav": item.nav, title: item.label, onclick: () => setDrawer(false) }, icon(item.icon), h("span", { class: "nav-label" }, item.label));
  const links = [
    { nav: "projects", href: "#/projects", label: "Proyectos", icon: "projects" },
    { nav: "code", href: "#/code", label: "Code", icon: "developer" },
    { nav: "experiences", href: "#/experiences", label: "Experiencias", icon: "grid" },
  ].map(navLink);
  const pinned = h("div", { class: "nav-pinned", role: "group", "aria-label": "Fijadas" });
  let currentNav = null;
  function renderPinned() {
    const prefs = experiencePrefs();
    const items = prefs.favorites
      .map((id) => availableExperiences().find((e) => e.id === id))
      .filter((e) => e && !["projects"].includes(e.id));
    pinned.replaceChildren(...items.map((e) => navLink({ nav: e.id, href: e.href, label: e.name, icon: e.icon })));
    markActive();
  }
  window.addEventListener("experiences-changed", renderPinned);

  const history = conversationHistory();
  const newChat = h("button", {
    class: "new-chat",
    type: "button",
    title: "Nueva conversación",
    onclick: () => {
      rememberConversation(null);
      setDrawer(false);
      navigate("/chat");
    },
  }, icon("plus", { size: 18 }), h("span", { class: "nav-label" }, "Nueva conversación"));

  const main = h("main", { class: "main", id: "view", tabindex: "-1" });
  const title = h("h1", { id: "page-title" });
  const viewControls = h("div", { class: "view-controls" });
  const bell = notificationBell();
  const topbarActions = h("div", { class: "topbar-actions" }, viewControls, bell.element);

  const menu = userMenu({ user, onLogout: logout });

  const menuButton = h("button", { class: "menu-button", type: "button", "aria-controls": "sidebar", "aria-expanded": "false", "aria-label": "Abrir navegación", onclick: () => setDrawer(app.dataset.navOpen !== "true") }, icon("menu", { size: 20 }));
  const scrim = h("div", { class: "scrim", onclick: () => setDrawer(false) });
  const collapseButton = h("button", { class: "collapse-button", type: "button", "aria-controls": "sidebar", onclick: () => setCollapsed(app.dataset.sidebar !== "collapsed") });
  // Búsqueda global: abre la paleta de comandos (módulos, conversaciones y acciones).
  const palette = commandPalette({ sources: paletteSources });
  const openPalette = () => {
    setDrawer(false);
    palette.open();
  };
  const searchButton = h("button", {
    class: "nav-search",
    type: "button",
    title: `Buscar (${shortcutLabel()})`,
    "aria-label": "Buscar módulos, conversaciones y acciones",
    "aria-keyshortcuts": "Control+K Meta+K",
    onclick: openPalette,
  }, icon("search", { size: 18 }), h("span", { class: "nav-label" }, "Buscar"), h("kbd", { class: "kbd", "aria-hidden": "true" }, shortcutLabel()));
  const paletteButton = h("button", {
    class: "chip palette-trigger",
    type: "button",
    title: `Buscar (${shortcutLabel()})`,
    "aria-label": "Buscar módulos, conversaciones y acciones",
    onclick: openPalette,
  }, icon("search", { size: 16 }), h("span", { class: "chip-label" }, "Buscar"), h("kbd", { class: "kbd", "aria-hidden": "true" }, shortcutLabel()));

  function paletteSources() {
    const theme = getTheme();
    const upcoming = nextTheme(theme);
    const actions = [
      { id: "new", name: "Nueva conversación", icon: "plus", keywords: "chat nuevo empezar", run: () => newChat.click() },
      { id: "theme", name: `Tema: ${THEME_LABELS[upcoming].toLowerCase()}`, description: `Ahora: ${THEME_LABELS[theme].toLowerCase()}`, icon: "settings", keywords: "tema claro oscuro sistema apariencia", run: () => setTheme(upcoming) },
      { id: "sidebar", name: app.dataset.sidebar === "collapsed" ? "Expandir la barra lateral" : "Contraer la barra lateral", icon: app.dataset.sidebar === "collapsed" ? "expand" : "collapse", keywords: "barra lateral menú", run: () => setCollapsed(app.dataset.sidebar !== "collapsed") },
    ];
    const go = (href) => () => {
      location.hash = href;
    };
    const destinations = [
      ...availableExperiences().map((e) => ({ id: e.id, name: e.name, description: e.description, icon: e.icon, keywords: e.category, run: go(e.href) })),
      { id: "settings", name: "Ajustes", description: "Cuenta, tema y contraseña.", icon: "settings", keywords: "perfil cuenta contraseña tema", run: go("#/settings") },
      { id: "account-security", name: "Seguridad de la cuenta", description: "Segundo factor, passkeys, códigos de recuperación y sesiones.", icon: "security", keywords: "mfa totp passkey sesiones recuperación", run: go("#/settings/security") },
      // Secciones del Control Center: solo administradores (el servidor lo exige igualmente).
      ...(getUser()?.role === "admin"
        ? CONTROL_SECTIONS.flatMap(([group, items]) => items.map(([id, label]) => ({ id: `control-${id}`, name: label, description: `Control Center, ${group.toLowerCase()}`, icon: "admin", keywords: "control administración admin", run: go(`#/control/${id}`) })))
        : []),
    ];
    const conversations = history.items().map((item) => ({
      id: item.id,
      name: item.title || item.preview || "Conversación",
      description: item.title && item.preview ? plainPreview(item.preview) : null,
      icon: "chat",
      run: () => navigate(`/chat/${encodeURIComponent(item.id)}`),
    }));
    return [
      { group: "Acciones", items: actions },
      { group: "Conversaciones", items: conversations, limit: 6 },
      { group: "Ir a", items: destinations },
    ];
  }
  const sidebar = h(
    "aside",
    { class: "sidebar", id: "sidebar", "aria-label": "Navegación" },
    h("div", { class: "sidebar-head" },
      brand(),
      collapseButton,
      h("button", { class: "drawer-close", type: "button", "aria-label": "Cerrar navegación", onclick: () => { setDrawer(false); menuButton.focus(); } }, icon("close")),
    ),
    h("nav", { class: "nav", "aria-label": "Principal" }, newChat, searchButton, links, pinned),
    h("div", { class: "sidebar-history" }, history.element),
    h("div", { class: "sidebar-foot" }, menu.element, h("div", { class: "status", role: "status", title: "Estado del proveedor de modelos" }, dot, statusText)),
  );
  topbarActions.insertBefore(paletteButton, bell.element);
  const app = h("div", { class: "app" }, scrim, sidebar, h("div", { class: "content" }, h("header", { class: "topbar" }, menuButton, title, topbarActions), main));

  // Escritorio: barra contraída (solo iconos). Preferencia de interfaz, por navegador.
  function setCollapsed(collapsed, { remember = true } = {}) {
    app.dataset.sidebar = collapsed ? "collapsed" : "expanded";
    const label = collapsed ? "Expandir barra lateral" : "Contraer barra lateral";
    collapseButton.setAttribute("aria-expanded", String(!collapsed));
    collapseButton.setAttribute("aria-label", label);
    collapseButton.title = label;
    collapseButton.replaceChildren(icon(collapsed ? "expand" : "collapse"));
    if (remember) rememberSidebar(collapsed);
  }
  setCollapsed(rememberedSidebar(), { remember: false });

  function setDrawer(open) {
    app.dataset.navOpen = String(open);
    menuButton.setAttribute("aria-expanded", String(open));
    menuButton.setAttribute("aria-label", open ? "Cerrar navegación" : "Abrir navegación");
  }
  const onEscape = (event) => {
    if (event.key === "Escape" && app.dataset.navOpen === "true") {
      setDrawer(false);
      menuButton.focus();
    }
  };
  document.addEventListener("keydown", onEscape);
  // Cualquier enlace o conversación elegida en el cajón lo cierra (móvil).
  sidebar.addEventListener("click", (event) => {
    if (event.target.closest(".history-item, .menu-item[href]")) setDrawer(false);
  });
  setDrawer(false);

  async function checkHealth() {
    try {
      const data = await api.health();
      dot.className = "dot online";
      statusText.textContent = data.ollama === "connected" ? "Ollama conectado" : "Modelo disponible";
    } catch {
      dot.className = "dot offline";
      statusText.textContent = "Modelo no disponible";
    }
  }

  async function logout() {
    try {
      await api.logout();
    } catch (error) {
      if (error.status !== 401) {
        const { toast } = await import("./components/toast.js");
        toast("No se pudo cerrar la sesión. Inténtalo de nuevo.", { error: true });
        return;
      }
    }
    rememberConversation(null);
    setUser(null);
    setNotice("");
    location.hash = "#/login";
  }

  function markActive() {
    for (const link of [...links, ...pinned.querySelectorAll("a"), ...sidebar.querySelectorAll(".menu-item[data-nav]")]) {
      if (link.dataset.nav === currentNav) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
  }
  renderPinned();
  checkHealth();
  history.refresh();
  const timer = setInterval(checkHealth, HEALTH_INTERVAL_MS);

  return {
    element: app,
    main,
    topbarActions,
    history,
    refreshHealth: checkHealth,
    logout,
    palette,
    setTitle(text) {
      title.textContent = text;
      document.title = `${text} · NEXARO`;
    },
    // Controles de la vista en la cabecera; se vacían al cambiar de vista.
    setControls(...nodes) {
      viewControls.replaceChildren(...nodes.filter(Boolean));
    },
    setActive(nav) {
      setDrawer(false);
      palette.close();
      menu.close();
      bell.refresh();
      viewControls.replaceChildren();
      app.dataset.view = nav ?? "";
      if (nav !== "chat") history.setActive(null);
      currentNav = nav;
      markActive();
    },
    destroy() {
      clearInterval(timer);
      document.removeEventListener("keydown", onEscape);
      window.removeEventListener("experiences-changed", renderPinned);
      menu.destroy();
      bell.destroy();
      palette.destroy();
      clear(app);
    },
  };
}
