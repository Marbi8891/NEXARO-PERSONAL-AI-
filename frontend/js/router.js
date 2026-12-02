// Enrutador por hash (#/ruta): no necesita configuración en el servidor.
import { clear } from "./dom.js";
import { getUser } from "./state.js";
import { recordVisit } from "./experiences.js";
import { createShell } from "./shell.js";

const routes = [];
let root = null;
let shell = null;
let cleanup = null;

export function defineRoutes(list) {
  routes.length = 0;
  routes.push(...list);
}

export function navigate(path) {
  const target = `#${path}`;
  if (location.hash === target) render();
  else location.hash = target;
}

function currentPath() {
  return location.hash.slice(1) || "/";
}

function match(path) {
  for (const route of routes) {
    const found = route.pattern.exec(path);
    if (found) return { route, params: found.slice(1).map((part) => (part ? decodeURIComponent(part) : part)) };
  }
  return null;
}

function leave() {
  if (typeof cleanup === "function") cleanup();
  cleanup = null;
}

export function dropShell() {
  leave();
  shell?.destroy();
  shell = null;
}

export async function render() {
  const user = getUser();
  const found = match(currentPath());
  const route = found?.route;

  // Conserva una solicitud de aprobación si el usuario debe iniciar sesión primero.
  if (!user && !route?.guest) {
    const requestedPath = currentPath();
    if (/^\/desktop-pairing\/[A-Za-z0-9_-]{32,128}$/.test(requestedPath)) {
      try {
        sessionStorage.setItem("nexaro:post-login-path", requestedPath);
      } catch {
        // Si el almacenamiento está bloqueado, se mantiene el acceso normal al login.
      }
    }
    return navigate("/login");
  }
  // La conversación es la pantalla principal: la raíz y las rutas desconocidas abren el chat.
  if (user && route?.guest) return navigate("/chat");
  if (user && !route) return navigate("/chat");
  if (route?.admin && user.role !== "admin") return navigate("/chat");

  leave();
  if (route.guest) {
    dropShell();
    clear(root);
    cleanup = await route.view({ container: root, params: found.params });
    return;
  }

  if (!shell) {
    shell = createShell({ user });
    clear(root).append(shell.element);
  }
  shell.setActive(route.nav);
  recordVisit(route.nav);
  clear(shell.main);
  cleanup = await route.view({ container: shell.main, params: found.params, shell });
}

export function startRouter(container) {
  root = container;
  window.addEventListener("hashchange", render);
  return render();
}
