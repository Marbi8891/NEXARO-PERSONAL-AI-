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
    h("h2", {}, "Configuración"),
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
      h("h2", {}, "Instalados"),
      info.models?.length ? h("span", { class: "period-label" }, String(info.models.length)) : null,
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
      h("div", {}, h("h2", {}, "Rutas del gateway"), h("p", { class: "hint" }, "Se prueban en este orden: la primera es la principal.")),
    ),
    rows.length ? table("Rutas del gateway", ["Proveedor", "Modelo", "Ubicación", "Salud", "Instalado", "Cortacircuitos", "Fallos seguidos"], rows) : emptyState({ title: "Sin rutas", text: "El gateway no tiene rutas configuradas." }),
  );
}

// NEXARO Router (ADR-0049): qué sabe el router de cada modelo. «Declarado» viene de la ficha del
// fabricante; «medido», del proveedor y del uso real. Lo que no se sabe se muestra como «—».
const TASKS = { cybersecurity: "ciberseguridad", coding: "programación", data: "datos", science: "ciencias", research: "investigación", writing: "redacción", reasoning: "razonamiento" };

function specialtiesText(declared) {
  const specialist = Object.entries(declared.specialties ?? {}).filter(([, level]) => level === "specialist").map(([task]) => TASKS[task] ?? task);
  if (specialist.length) return `Especialista: ${specialist.join(", ")}${declared.general === "limited" ? " (uso general limitado)" : ""}`;
  return declared.known ? "Generalista" : "Generalista (no declarado)";
}

function routerStatus(model) {
  if (!model.available) return badge("En pausa tras fallos", "bad");
  if (model.excluded) return badge(model.excluded, "warn");
  return badge("Disponible", "ok");
}

function routerCard(status) {
  if (!status?.available) {
    return h("section", { class: "card" }, h("h2", {}, "NEXARO Router"), emptyState({ title: "Router no disponible", text: "El proveedor no responde o no permite elegir modelo." }));
  }
  const yesNo = (value) => (value === null || value === undefined ? "—" : value ? "Sí" : "No");
  const rows = status.models.map((model) => h("tr", {},
    h("td", {}, h("span", { class: "mono" }, model.name)),
    h("td", {}, specialtiesText(model.declared)),
    h("td", {}, yesNo(model.measured.loaded)),
    h("td", { class: "numeric" }, model.measured.tokens_per_second ? `${model.measured.tokens_per_second} tok/s` : "—"),
    h("td", { class: "numeric" }, model.measured.context_window ? model.measured.context_window.toLocaleString("es-ES") : "—"),
    h("td", {}, routerStatus(model)),
  ));
  const weights = Object.entries(status.config.weights).map(([k, v]) => `${k} ${v}`).join(", ");
  return h("section", { class: "card" },
    h("div", { class: "section-heading" },
      h("div", {},
        h("h2", {}, "NEXARO Router"),
        h("p", { class: "hint" }, "Con «Según la tarea» elige en cada mensaje por temática entre estos modelos, y solo cambia de modelo si compensa releer la conversación."),
      ),
    ),
    rows.length ? table("Modelos para el router", ["Modelo", "Capacidad declarada", "Cargado", "Velocidad observada", "Contexto", "Estado"], rows) : emptyState({ title: "Sin modelos", text: "No hay modelos instalados." }),
    h("dl", { class: "details router-config" },
      h("dt", {}, "Pesos"), h("dd", { class: "mono" }, weights),
      h("dt", {}, "Confianza mínima"), h("dd", {}, String(status.config.confidence_threshold)),
      h("dt", {}, "Tamaño máximo"), h("dd", {}, `${status.config.max_params_b} B parámetros`),
      h("dt", {}, "Respaldo en la nube"), h("dd", {}, status.config.cloud_fallback.length ? status.config.cloud_fallback.join(", ") : "Desactivado"),
    ),
  );
}

// NEXARO Intelligence (ADR-0052): valoraciones de las personas por modelo y agente. Sin un mínimo
// de valoraciones el porcentaje se muestra, pero marcado como no concluyente.
const REASON_LABELS = { incorrect: "incorrecta", incomplete: "incompleta", ignored_instructions: "no siguió instrucciones", unsafe: "insegura", too_slow: "lenta", other: "otro" };
function qualityCard(report) {
  const rows = report.groups.map((g) => h("tr", {},
    h("td", {}, h("span", { class: "mono" }, g.model ?? "Sin modelo registrado")),
    h("td", {}, g.agent ?? "—"),
    h("td", { class: "numeric" }, String(g.up)),
    h("td", { class: "numeric" }, String(g.down)),
    h("td", { class: "numeric" }, g.approval_rate === null ? "—" : `${Math.round(g.approval_rate * 100)} %`),
    h("td", {}, g.enough_data ? badge("Suficiente", "ok") : badge(`Menos de ${report.min_sample}`, "warn")),
    h("td", {}, Object.entries(g.reasons).map(([k, n]) => `${REASON_LABELS[k] ?? k} ${n}`).join(", ") || "—"),
  ));
  return h("section", { class: "card" },
    h("div", { class: "section-heading" },
      h("div", {},
        h("h2", {}, "Calidad percibida"),
        h("p", { class: "hint" }, `Valoraciones de respuestas en los últimos ${report.days} días. No cambian el router por sí solas: sirven para decidir.`),
      ),
    ),
    rows.length ? table("Valoraciones por modelo y agente", ["Modelo", "Agente", "Útiles", "No útiles", "Aprobación", "Muestra", "Motivos"], rows)
      : emptyState({ title: "Sin valoraciones", text: "Aparecerán cuando alguien valore respuestas en el chat." }),
  );
}

export async function modelsView({ container, shell }) {
  shell.setTitle("Modelos");
  const header = pageHeader({ description: "Lo que hay instalado en el proveedor ahora mismo." });
  const body = h("div", { class: "page-body stack models-page" });
  container.append(body);
  const isAdmin = getUser()?.role === "admin";

  async function load() {
    clear(body).append(header, loadingState("Consultando el proveedor..."));
    try {
      // La parte de administración es independiente: si falla, la vista de usuario sigue.
      const [info, admin, router] = await Promise.all([api.models(), isAdmin ? api.adminModels().catch(() => null) : null, api.routerModels().catch(() => null)]);
      clear(body).append(header, h("div", { class: "models-grid" }, summaryCard(info), installedCard(info)));
      if (info.router?.available) body.append(routerCard(router));
      if (isAdmin) body.append(admin ? routesCard(admin.routes ?? []) : errorState("No se pudo cargar el estado de las rutas.", { onRetry: load }));
      if (isAdmin) {
        const quality = await api.feedbackReport(30).catch(() => null);
        body.append(quality ? qualityCard(quality) : errorState("No se pudieron cargar las valoraciones.", { onRetry: load }));
      }
    } catch {
      clear(body).append(header, errorState("No se pudo consultar los modelos.", { onRetry: load }));
    }
  }
  await load();
}
