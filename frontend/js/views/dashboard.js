// Panel: resumen real de actividad. Las métricas proceden de /api/dashboard; no se simulan datos.
import { api } from "../api.js";
import { barChart } from "../components/chart.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { clear, formatDate, h } from "../dom.js";
import { getUser } from "../state.js";

const stat = (label, value, hint) =>
  h("div", { class: "stat" },
    h("dt", {}, label),
    h("dd", {}, String(value)),
    hint ? h("small", {}, hint) : null,
  );

function pageIntro() {
  return h("section", { class: "page-intro" },
    h("div", { class: "page-intro-copy" },
      h("p", { class: "eyebrow" }, "PRIVATE INTELLIGENCE / 01"),
      h("h2", {}, "Tu centro de inteligencia."),
      h("p", {}, "Modelos locales, agentes y herramientas bajo tu control."),
    ),
    h("a", { class: "button primary", href: "#/chat" }, "Abrir conversación ↗"),
  );
}

function personalSection(activity, days) {
  const chart = activity.messages
    ? barChart({ data: activity.daily, valueKey: "messages", label: `Mensajes por día (últimos ${days} días)`, unit: "mensajes" })
    : emptyState({ title: "Todavía no hay actividad", text: "Cuando empieces a conversar, verás aquí la evolución de tus mensajes." });

  const recent = activity.recent.length
    ? h("ul", { class: "recent-list" }, activity.recent.map((conversation) =>
      h("li", {},
        h("a", { href: `#/chat/${encodeURIComponent(conversation.id)}` },
          h("span", { class: "recent-copy" },
            h("strong", {}, conversation.title ?? "Conversación vacía"),
            h("small", {}, `${conversation.message_count ?? 0} mensajes`),
          ),
          h("time", {}, formatDate(conversation.last_activity ?? conversation.created_at)),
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
      h("section", { class: "card activity-card" },
        h("div", { class: "section-heading" },
          h("div", {}, h("p", { class: "eyebrow" }, "RESUMEN"), h("h2", {}, "Tu actividad")),
          h("span", { class: "period-label" }, `Últimos ${days} días`),
        ),
        h("dl", { class: "stats" },
          stat("Conversaciones", activity.conversations),
          stat("Mensajes", activity.messages),
          stat("Última actividad", activity.last_activity ? formatDate(activity.last_activity) : "—"),
        ),
      ),
      h("section", { class: "card chart-card" },
        h("div", { class: "section-heading" },
          h("div", {}, h("p", { class: "eyebrow" }, "TENDENCIA"), h("h2", {}, "Actividad de mensajes")),
        ),
        chart,
      ),
    ),
    h("section", { class: "card recent-card" },
      h("div", { class: "section-heading" },
        h("div", {}, h("p", { class: "eyebrow" }, "HISTORIAL"), h("h2", {}, "Conversaciones recientes")),
        h("a", { class: "text-link", href: "#/chat" }, "Abrir chat"),
      ),
      recent,
    ),
  );
}

function adminSection(admin, days) {
  const { users, usage, security } = admin;
  return h("section", { class: "card admin-overview" },
    h("div", { class: "section-heading" },
      h("div", {}, h("p", { class: "eyebrow" }, "ADMINISTRACIÓN"), h("h2", {}, "Estado de la plataforma"), h("span", { class: "hint" }, "solo administradores")),
      h("a", { class: "text-link", href: "#/admin" }, "Abrir administración"),
    ),
    h("dl", { class: "stats admin-stats" },
      stat("Cuentas", users.total, `Pendientes: ${users.pending} · Inactivas: ${users.inactive}`),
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
      const data = await api.dashboard();
      clear(body).append(pageIntro(), personalSection(data.activity, data.days));
      if (data.admin && getUser().role === "admin") body.append(adminSection(data.admin, data.days));
    } catch {
      clear(body).append(pageIntro(), errorState("No se pudo cargar el resumen.", { onRetry: load }));
    }
  }
  await load();
}
