// Marco de la aplicación: barra lateral (navegación y estado del modelo), cabecera y contenido.
import { api } from "./api.js";
import { brand } from "./components/brand.js";
import { icon } from "./components/icons.js";
import { notificationBell } from "./components/notifications.js";
import { userMenu } from "./components/user-menu.js";
import { clear, h } from "./dom.js";
import { rememberConversation, rememberSidebar, rememberedSidebar, setNotice, setUser } from "./state.js";

const HEALTH_INTERVAL_MS = 60_000;

export function createShell({ user }) {
  const dot = h("span", { class: "dot", "aria-hidden": "true" });
  const statusText = h("span", {}, "Comprobando conexión...");

  // Navegación agrupada. Seguridad y Administración solo existen para administradores
  // (el router y el backend también lo exigen; ocultarlas aquí es solo orden visual).
  const groups = [
    ["Espacio de trabajo", [
      { nav: "dashboard", href: "#/dashboard", label: "Panel", icon: "dashboard" },
      { nav: "chat", href: "#/chat", label: "Chat", icon: "chat" },
      { nav: "agents", href: "#/agents", label: "Agentes", icon: "agents" },
      { nav: "models", href: "#/models", label: "Modelos", icon: "models" },
      { nav: "prompts", href: "#/prompts", label: "Biblioteca de prompts", icon: "prompts" },
      { nav: "documents", href: "#/documents", label: "Documentos", icon: "documents" },
    ]],
    ["Módulos", [
      ...(user.role === "admin" ? [{ nav: "security", href: "#/security", label: "Seguridad", icon: "security" }] : []),
      { nav: "finance", href: "#/finance", label: "Finanzas", icon: "finance" },
      { nav: "developer", href: "#/developer", label: "Desarrollador", icon: "developer" },
      { nav: "organizations", href: "#/organizations", label: "Organizaciones", icon: "organizations" },
    ]],
    ["Cuenta", [
      { nav: "settings", href: "#/settings", label: "Ajustes", icon: "settings" },
      ...(user.role === "admin" ? [{ nav: "admin", href: "#/admin", label: "Administración", icon: "admin" }] : []),
    ]],
  ];
  const links = [];
  const navGroups = groups.map(([heading, items]) => h("div", { class: "nav-group" },
    h("p", { class: "nav-heading" }, heading),
    items.map((item) => {
      const link = h("a", { href: item.href, "data-nav": item.nav, title: item.label, onclick: () => setDrawer(false) }, icon(item.icon), h("span", { class: "nav-label" }, item.label));
      links.push(link);
      return link;
    }),
  ));

  const sidebarSlot = h("div", { class: "sidebar-slot" });
  const main = h("main", { class: "main", id: "view", tabindex: "-1" });
  const title = h("h1", { id: "page-title" });
  const topbarActions = h("div", { class: "topbar-actions" });

  const menu = userMenu({ user, onLogout: logout });
  const bell = notificationBell();
  topbarActions.append(bell.element, menu.element);

  const menuButton = h("button", { class: "menu-button", type: "button", "aria-controls": "sidebar", "aria-expanded": "false", "aria-label": "Abrir navegación", onclick: () => setDrawer(app.dataset.navOpen !== "true") }, icon("menu", { size: 20 }));
  const scrim = h("div", { class: "scrim", onclick: () => setDrawer(false) });
  // Escritorio: barra lateral contraída (solo iconos). Preferencia de interfaz, por navegador.
  const collapseLabel = h("span", { class: "nav-label" });
  const collapseButton = h("button", { class: "collapse-button", type: "button", "aria-controls": "sidebar", onclick: () => setCollapsed(app.dataset.sidebar !== "collapsed") });
  const sidebar = h(
    "aside",
    { class: "sidebar", id: "sidebar", "aria-label": "Navegación" },
    h("div", { class: "sidebar-head" }, h("div", { class: "sidebar-brand" }, brand(), h("div", { class: "status", role: "status", title: "Estado del proveedor de modelos" }, dot, statusText)), h("button", { class: "drawer-close", type: "button", "aria-label": "Cerrar navegación", onclick: () => { setDrawer(false); menuButton.focus(); } }, icon("close"))),
    h("nav", { class: "nav", "aria-label": "Principal" }, navGroups),
    sidebarSlot,
    h("div", { class: "sidebar-foot" }, collapseButton),
  );
  const app = h("div", { class: "app" }, scrim, sidebar, h("div", { class: "content" }, h("header", { class: "topbar" }, menuButton, title, topbarActions), main));

  function setCollapsed(collapsed, { remember = true } = {}) {
    app.dataset.sidebar = collapsed ? "collapsed" : "expanded";
    collapseButton.setAttribute("aria-expanded", String(!collapsed));
    collapseButton.setAttribute("aria-label", collapsed ? "Expandir barra lateral" : "Contraer barra lateral");
    collapseButton.title = collapsed ? "Expandir barra lateral" : "Contraer barra lateral";
    collapseLabel.textContent = collapsed ? "Expandir" : "Contraer";
    collapseButton.replaceChildren(icon(collapsed ? "expand" : "collapse"), collapseLabel);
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

  checkHealth();
  const timer = setInterval(checkHealth, HEALTH_INTERVAL_MS);

  return {
    element: app,
    main,
    sidebarSlot,
    topbarActions,
    refreshHealth: checkHealth,
    logout,
    setTitle(text) {
      title.textContent = text;
      document.title = `${text} · NEXARO`;
    },
    setActive(nav) {
      setDrawer(false);
      menu.close();
      bell.refresh();
      for (const link of links) {
        if (link.dataset.nav === nav) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      }
    },
    destroy() {
      clearInterval(timer);
      document.removeEventListener("keydown", onEscape);
      menu.destroy();
      bell.destroy();
      clear(app);
    },
  };
}
