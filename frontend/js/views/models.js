// Modelos: lo que el proveedor configurado tiene instalado (GET /api/models) y, para
// administradores, el estado de cada ruta del gateway (GET /api/admin/models). Nada fijo en
// código: si el proveedor no responde se dice así, no se inventa una lista.
import { api } from "../api.js";
import { pageHeader } from "../components/page-header.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { clear, h } from "../dom.js";
import { getUser } from "../state.js";

const CIRCUIT = { closed: ["Cerrado", "ok"], open: ["Abierto", "bad"], half_open: ["Semiabierto", "warn"] };

export function formatBytes(bytes) {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value.toFixed(value >= 10 || exponent === 0 ? 0 : 1)} ${units[exponent]}`;
}

const badge = (text, kind = "") => h("span", { class: `badge ${kind}`.trim() }, text);

function providerStatus(info) {
  if (info.available === false) return badge("Sin respuesta", "bad");
  if (info.default_installed === false) return badge("Modelo predeterminado no instalado", "warn");
  if (info.available) return badge("Disponible", "ok");
  return badge("Desconocido");
}

function table(caption, headers, rows) {
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("caption", { class: "visually-hidden" }, caption),
      h("thead", {}, h("tr", {}, headers.map((label) => h("th", { scope: "col" }, label)))),
      h("tbody", {}, rows),
    ),
  );
}

function summaryCard(info) {
  const fallback = info.fallback?.length ? info.fallback.join(", ") : "Sin respaldo configurado";
  return h("section", { class: "card" },
    h("div", { class: "section-heading" }, h("div", {}, h("p", { class: "eyebrow" }, "CONFIGURACIÓN"), h("h2", {}, "Modelo activo"))),
    h("dl", { class: "details" },
      h("dt", {}, "Proveedor"), h("dd", {}, info.provider ?? "No configurado"),
      h("dt", {}, "Modelo predeterminado"), h("dd", { class: "mono" }, info.default_model ?? "—"),
      h("dt", {}, "Estado"), h("dd", {}, providerStatus(info)),
      h("dt", {}, "Proveedores de respaldo"), h("dd", {}, fallback),
      h("dt", {}, "Elegir modelo en el chat"), h("dd", {}, info.selectable ? "Permitido" : "No admitido por el proveedor"),
    ),
  );
}

function installedCard(info) {
  let content;
  if (info.available === false) {
    content = emptyState({ title: "El proveedor no responde", text: "No se puede consultar qué modelos hay instalados. Comprueba que Ollama esté en marcha." });
  } else if (!info.selectable) {
    content = emptyState({ title: "Lista no disponible", text: "El proveedor configurado no permite listar sus modelos." });
  } else if (!info.models?.length) {
    content = emptyState({ title: "No hay modelos instalados", text: "Descarga uno en Ollama (por ejemplo, con «ollama pull») y vuelve a cargar esta página." });
  } else {
    content = table("Modelos instalados", ["Modelo", "Parámetros", "Cuantización", "Tamaño"], info.models.map((model) =>
      h("tr", {},
        h("td", {}, h("span", { class: "mono" }, model.name), model.name === info.default_model ? h("span", { class: "badge ok model-default" }, "Predeterminado") : null),
        h("td", {}, model.parameter_size ?? "—"),
        h("td", {}, model.quantization ?? "—"),
        h("td", { class: "numeric" }, formatBytes(model.size_bytes)),
      ),
    ));
  }
  return h("section", { class: "card" },
    h("div", { class: "section-heading" },
      h("div", {}, h("p", { class: "eyebrow" }, "PROVEEDOR"), h("h2", {}, "Modelos instalados")),
      info.models?.length ? h("span", { class: "period-label" }, `${info.models.length} ${info.models.length === 1 ? "modelo" : "modelos"}`) : null,
    ),
    content,
  );
}

function routesCard(routes) {
  const rows = routes.map((route) => {
    const [circuitText, circuitKind] = CIRCUIT[route.circuit] ?? [route.circuit ?? "—", ""];
    const installed = route.model_installed === null || route.model_installed === undefined ? badge("Sin datos") : route.model_installed ? badge("Sí", "ok") : badge("No", "bad");
    return h("tr", {},
      h("td", {}, route.provider),
      h("td", { class: "mono" }, route.model),
      h("td", {}, route.cloud ? "Nube" : "Local"),
      h("td", {}, route.healthy ? badge("Responde", "ok") : badge("Sin respuesta", "bad")),
      h("td", {}, installed),
      h("td", {}, badge(circuitText, circuitKind)),
      h("td", { class: "numeric" }, String(route.consecutive_failures ?? 0)),
    );
  });
  return h("section", { class: "card" },
    h("div", { class: "section-heading" },
      h("div", {}, h("p", { class: "eyebrow" }, "ADMINISTRACIÓN"), h("h2", {}, "Rutas del gateway"), h("span", { class: "hint" }, "Orden de uso: la primera es la principal; las siguientes, respaldo.")),
    ),
    rows.length ? table("Rutas del gateway", ["Proveedor", "Modelo", "Ubicación", "Salud", "Instalado", "Cortacircuitos", "Fallos seguidos"], rows) : emptyState({ title: "Sin rutas", text: "El gateway no tiene rutas configuradas." }),
  );
}

export async function modelsView({ container, shell }) {
  shell.setTitle("Modelos");
  const header = pageHeader({ eyebrow: "INFERENCIA", title: "Modelos", description: "Modelos disponibles en el proveedor configurado. Se consultan al abrir esta página; no se guardan." });
  const body = h("div", { class: "page-body stack models-page" });
  container.append(body);
  const isAdmin = getUser()?.role === "admin";

  async function load() {
    clear(body).append(header, loadingState("Consultando el proveedor..."));
    try {
      // La parte de administración es independiente: si falla, la vista de usuario sigue.
      const [info, admin] = await Promise.all([api.models(), isAdmin ? api.adminModels().catch(() => null) : null]);
      clear(body).append(header, h("div", { class: "models-grid" }, summaryCard(info), installedCard(info)));
      if (isAdmin) body.append(admin ? routesCard(admin.routes ?? []) : errorState("No se pudo cargar el estado de las rutas.", { onRetry: load }));
    } catch {
      clear(body).append(header, errorState("No se pudo consultar los modelos.", { onRetry: load }));
    }
  }
  await load();
}
