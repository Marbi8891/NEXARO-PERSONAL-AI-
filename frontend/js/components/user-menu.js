// Cuenta, en la parte inferior de la barra lateral. Reúne los ajustes y los módulos que no son la
// conversación (Modelos, Documentos, Finanzas...): siguen todos disponibles, pero fuera de la
// navegación principal. Seguridad y Administración solo aparecen para administradores.
import { h } from "../dom.js";
import { icon } from "./icons.js";
import { popover } from "./popover.js";

export function userMenu({ user, onLogout }) {
  const initials = user.email.slice(0, 2).toUpperCase();
  const admin = user.role === "admin";
  const groups = [
    [["#/settings", "Ajustes", "settings"], ["#/models", "Modelos", "models"], ["#/documents", "Documentos", "documents"]],
    [["#/dashboard", "Actividad", "dashboard"], ["#/organizations", "Organizaciones", "organizations"], ["#/finance", "Finanzas", "finance"], ["#/developer", "Desarrollador", "developer"]],
    admin ? [["#/security", "Seguridad", "security"], ["#/admin", "Administración", "admin"]] : [],
  ].filter((group) => group.length);

  const menu = popover({
    trigger: {
      class: "user-trigger",
      // Sin aria-label: el nombre accesible incluye el correo visible (WCAG 2.5.3).
      content: [h("span", { class: "avatar", "aria-hidden": "true" }, initials), h("span", { class: "user-email" }, user.email), h("span", { class: "visually-hidden" }, ", menú de la cuenta")],
    },
    panelClass: "menu account-menu",
    panelLabel: "Cuenta",
    placement: "up-start",
  });
  menu.panel.append(
    h("div", { class: "menu-who" }, h("strong", {}, user.email), h("span", { class: "badge" }, admin ? "Administrador" : "Usuario")),
    ...groups.map((group) => h("div", { class: "menu-group" }, group.map(([href, label, name]) =>
      h("a", { class: "menu-item", href, "data-nav": href.slice(2), onclick: () => menu.close() }, icon(name, { size: 16 }), label)))),
    h("div", { class: "menu-group" }, h("button", { class: "menu-item", type: "button", onclick: onLogout }, "Cerrar sesión")),
  );

  return {
    element: h("div", { class: "user-menu" }, menu.element),
    close: menu.close,
    destroy: menu.destroy,
  };
}
