// Enrutador por hash (#/ruta): no necesita configuración en el servidor.
import { clear } from "./dom.js";
import { getMfa, getUser } from "./state.js";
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

  // Guardas: invitados solo ven acceso/registro; usuarios ven la app; administración exige rol.
  if (!user && !route?.guest) return navigate("/login");
  // Sesión a medias (falta el segundo factor): solo las pantallas de MFA. El servidor bloquea
  // igualmente el resto de la API; esto solo evita mostrar pantallas que fallarían.
  const mfa = getMfa();
  if (user && mfa !== "ok" && !route?.mfa) return navigate(mfa === "enrollment_required" ? "/mfa/setup" : "/mfa");
  if (user && mfa === "ok" && route?.mfa) return navigate("/chat");
  // La conversación es la pantalla principal: la raíz y las rutas desconocidas abren el chat.
  if (user && route?.guest) return navigate("/chat");
  if (user && !route) return navigate("/chat");
  if (route?.admin && user.role !== "admin") return navigate("/chat");
  // Rutas antiguas que ahora viven en otra (p. ej. #/admin y #/security en el Control Center).
  if (route?.redirect) return navigate(route.redirect);

  leave();
  if (route.guest || route.mfa) {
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

// Un hashchange que llega cuando la dirección ya ha vuelto a cambiar está obsoleto: dos navegaciones
// seguidas encolan dos eventos y ambos leían la dirección ACTUAL, así que el rezagado volvía a montar
// la vista final y se perdía lo que el usuario ya estaba haciendo (p. ej. un mensaje en curso). Si la
// dirección cambió con location.hash, su propio evento la pinta; si fue con replaceState, la vista
// que ya está montada es quien lo hizo.
function onHashChange(event) {
  if (event.newURL && event.newURL !== location.href) return;
  render();
}

export function startRouter(container) {
  root = container;
  window.addEventListener("hashchange", onHashChange);
  return render();
}
