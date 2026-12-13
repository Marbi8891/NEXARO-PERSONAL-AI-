// Panel: resumen real de actividad. Las métricas proceden de /api/dashboard; no se simulan datos.
import { api } from "../api.js";
import { barChart } from "../components/chart.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { clear, h, shortDate } from "../dom.js";
import { getUser } from "../state.js";

// `text`: valor textual (fechas) en un cuerpo menor, para que no se parta en varias líneas.
const stat = (label, value, hint, { text = false } = {}) =>
  h("div", { class: "stat" },
    h("dt", {}, label),
    h("dd", { class: text ? "stat-text" : null }, String(value)),
    hint ? h("small", {}, hint) : null,
  );

// Cabecera de trabajo, no de portada: el periodo que se muestra y la acción principal.
function pageIntro(days = 14) {
  return h("section", { class: "page-intro page-intro-compact" },
    h("p", { class: "page-intro-meta" }, `Datos de los últimos ${days} días`),
    h("a", { class: "button primary", href: "#/chat" }, "Nueva conversación"),
  );
}

// Estado del sistema con datos reales: /api/health (proveedor), /api/models (modelo
// activo) y /api/agents. Cada fuente puede fallar sola; lo que no se sabe se dice, no se inventa.
function systemSection({ health, models, agents }) {
  const row = (label, value) => h("div", { class: "status-row" }, h("dt", {}, label), h("dd", {}, value));
  const badge = (text, kind) => h("span", { class: `badge ${kind}` }, text);
  const service = health.ok ? badge("Disponible", "ok") : badge(health.message || "No disponible", "bad");
  let model = "Sin datos";
  if (models) {
    const name = h("span", { class: "mono" }, models.default_model ?? "—");
    model = models.default_installed === false ? h("span", {}, name, " ", badge("no instalado", "warn")) : name;
  }
  const installed = models?.selectable && models.available !== false ? String(models.models?.length ?? 0) : "Sin datos";
  return h("section", { class: "card system-card", "aria-labelledby": "system-title" },
    h("div", { class: "section-heading" },
      h("h2", { id: "system-title" }, "Proveedor de modelos"),
      h("a", { class: "text-link", href: "#/models" }, "Ver modelos"),
    ),
    h("dl", { class: "status-list" },
      row("Estado", service),
      row("Proveedor", models?.provider ?? "Sin datos"),
      row("Modelo predeterminado", model),
      row("Modelos instalados", installed),
      row("Agentes", agents ? String(agents.length) : "Sin datos"),
    ),
  );
}

async function loadSystem() {
  const [health, models, agents] = await Promise.allSettled([api.health(), api.models(), api.agents()]);
  return {
    health: health.status === "fulfilled" ? { ok: true } : { ok: false, message: health.reason?.message },
    models: models.status === "fulfilled" ? models.value : null,
    agents: agents.status === "fulfilled" ? agents.value.agents ?? [] : null,
  };
}

function personalSection(activity, days, system) {
  const chart = activity.messages
    ? barChart({ data: activity.daily, valueKey: "messages", label: `Mensajes por día (últimos ${days} días)`, unit: "mensajes" })
    : emptyState({ title: "Todavía no hay actividad", text: "Cuando empieces a conversar, verás aquí la evolución de tus mensajes." });

  const recent = activity.recent.length
    ? h("ul", { class: "recent-list" }, activity.recent.map((conversation) =>
      h("li", {},
        h("a", { href: `#/chat/${encodeURIComponent(conversation.id)}` },
          h("span", { class: "recent-copy" },
            h("strong", {}, conversation.title ?? "Conversación vacía"),
            h("small", {}, `${conversation.message_count ?? 0} ${conversation.message_count === 1 ? "mensaje" : "mensajes"}`),
          ),
          h("time", { datetime: conversation.last_activity ?? conversation.created_at }, shortDate(conversation.last_activity ?? conversation.created_at)),
        ),
      ),
    ))
    : emptyState({
      title: "Aún no hay conversaciones",
      text: "Empieza una conversación para que aparezca en este apartado.",
      action: h("a", { class: "button secondary", href: "#/chat" }, "Ir al chat"),
    });

  return h("section", { class: "dashboard-grid" },
    h("div", { class: "dashboard-main-column" },
      // Una sola tarjeta: las cifras y su evolución son la misma información.
      h("section", { class: "card activity-card" },
        h("h2", {}, "Tu actividad"),
        h("dl", { class: "stats" },
          stat("Conversaciones", activity.conversations),
          stat("Mensajes", activity.messages),
          stat("Última actividad", activity.last_activity ? shortDate(activity.last_activity) : "—", null, { text: true }),
        ),
        chart,
      ),
    ),
    h("div", { class: "dashboard-side-column" },
      systemSection(system),
      h("section", { class: "card recent-card" },
        h("div", { class: "section-heading" },
          h("h2", {}, "Conversaciones recientes"),
          h("a", { class: "text-link", href: "#/chat" }, "Abrir chat"),
        ),
        recent,
      ),
    ),
  );
}

function adminSection(admin, days) {
  const { users, usage, security } = admin;
  return h("section", { class: "card admin-overview" },
    h("div", { class: "section-heading" },
      h("div", {}, h("h2", {}, "Instalación"), h("p", { class: "hint" }, "Datos de todas las cuentas, solo administradores.")),
      h("a", { class: "text-link", href: "#/control" }, "Abrir el Control Center"),
    ),
    h("dl", { class: "stats admin-stats" },
      stat("Cuentas", users.total, `Pendientes: ${users.pending}, inactivas: ${users.inactive}`),
      stat(`Peticiones al modelo (${days} d)`, usage.requests_period),
      stat("Coste del mes (USD)", usage.month_cost_usd.toFixed(4)),
      stat("Accesos fallidos (24 h)", security.failed_logins_24h),
      stat("Acciones denegadas (24 h)", security.denied_24h),
    ),
    usage.requests_period
      ? barChart({ data: usage.daily, valueKey: "requests", label: `Peticiones al modelo por día (últimos ${days} días)`, unit: "peticiones" })
      : h("p", { class: "hint" }, "Aún no se han registrado peticiones al modelo en este periodo."),
  );
}

export async function dashboardView({ container, shell }) {
  shell.setTitle("Panel");
  const body = h("div", { class: "page-body dashboard-page stack" });
  container.append(body);

  async function load() {
    clear(body).append(pageIntro(), loadingState("Cargando resumen..."));
    try {
      const [data, system] = await Promise.all([api.dashboard(), loadSystem()]);
      clear(body).append(pageIntro(data.days), personalSection(data.activity, data.days, system));
      if (data.admin && getUser().role === "admin") body.append(adminSection(data.admin, data.days));
    } catch {
      clear(body).append(pageIntro(), errorState("No se pudo cargar el resumen.", { onRetry: load }));
    }
  }
  await load();
}
