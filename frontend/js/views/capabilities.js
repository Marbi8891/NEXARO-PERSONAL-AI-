// Panel de identidad y capacidades declaradas por el backend.
import { api } from "../api.js";
import { errorState, loadingState } from "../components/states.js";
import { pageHeader } from "../components/page-header.js";
import { append, clear, h } from "../dom.js";

const STATUS = {
  available: ["ok", "Disponible"],
  conditional: ["warn", "Condicional"],
  unavailable: ["muted", "No disponible"],
};

const TOOL_LABELS = { documents: "Consulta documental" };

function statusBadge(status) {
  const [kind, label] = STATUS[status] ?? ["muted", "Desconocido"];
  return h("span", { class: `badge ${kind}` }, label);
}

function capabilityCard(item) {
  return h(
    "article",
    { class: "card capability-card" },
    h(
      "div",
      { class: "section-heading" },
      h("h3", {}, item.name),
      statusBadge(item.status),
    ),
    h("p", {}, item.description),
  );
}

function agentCard(agent) {
  return h(
    "article",
    { class: "card capability-agent" },
    h(
      "div",
      { class: "section-heading" },
      h("h3", {}, agent.name),
      h("span", { class: "period-label mono" }, agent.id),
    ),
    h("p", {}, agent.description),
    h(
      "div",
      { class: "agent-tools" },
      ...(agent.tools?.length
        ? agent.tools.map((tool) => h("span", { class: "agent-chip" }, TOOL_LABELS[tool] ?? tool))
        : [h("span", { class: "agent-chip muted-chip" }, "Sin herramientas adicionales")]),
    ),
  );
}

export async function capabilitiesView({ container, shell }) {
  shell.setTitle("Capacidades de NEXARO");
  const body = h("div", { class: "page-body stack capabilities-page" });
  const content = h("div", { class: "stack" });
  const refresh = h(
    "button",
    { class: "button secondary small", type: "button", onclick: load },
    "Actualizar",
  );
  container.append(body);
  append(body, [
    pageHeader({
      description: "Consulta qué puede hacer NEXARO, qué depende de permisos y qué funciones no están disponibles.",
      actions: refresh,
    }),
    content,
  ]);

  async function load() {
    clear(content).append(loadingState("Consultando el registro de capacidades..."));
    try {
      const [data, health] = await Promise.all([
        api.capabilities(),
        api.health().then(
          () => ({ available: true }),
          () => ({ available: false }),
        ),
      ]);
      const summary = data.summary;
      const totals = h(
        "section",
        { class: "card" },
        h("h2", {}, data.identity.name),
        h("p", {}, data.identity.description),
        h("dl", { class: "stats" },
          h("div", { class: "stat" }, h("dt", {}, "Disponibles"), h("dd", {}, String(summary.available))),
          h("div", { class: "stat" }, h("dt", {}, "Condicionales"), h("dd", {}, String(summary.conditional))),
          h("div", { class: "stat" }, h("dt", {}, "No disponibles"), h("dd", {}, String(summary.unavailable))),
          h("div", { class: "stat" }, h("dt", {}, "Servicio de IA"), h("dd", {}, health.available ? "Disponible" : "No disponible")),
        ),
      );
      const capabilities = h(
        "section",
        { class: "stack" },
        h("div", { class: "section-heading" }, h("h2", {}, "Capacidades")),
        h("div", { class: "capability-grid" }, ...data.capabilities.map(capabilityCard)),
      );
      const agents = h(
        "section",
        { class: "stack" },
        h("div", { class: "section-heading" }, h("h2", {}, "Agentes integrados"), h("span", { class: "period-label" }, `${data.agents.length} agentes`)),
        h("div", { class: "capability-grid" }, ...data.agents.map(agentCard)),
      );
      const disclaimer = h(
        "p",
        { class: "hint" },
        "Este panel refleja el registro funcional de la aplicación y el estado de salud del servicio en el momento de la consulta. No representa una auditoría de seguridad ni garantiza disponibilidad futura.",
      );
      clear(content).append(totals, capabilities, agents, disclaimer);
    } catch (error) {
      clear(content).append(errorState(error.message, { onRetry: load }));
    }
  }

  await load();
}
