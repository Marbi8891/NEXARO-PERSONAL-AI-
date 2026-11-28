// Gestión de agentes personales y catálogo de agentes base disponibles en el chat.
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { field } from "../components/form.js";
import { errorState, loadingState } from "../components/states.js";
import { dataTable } from "../components/table.js";
import { toast } from "../components/toast.js";
import { append, clear, formatDate, h } from "../dom.js";

const TOOL_LABELS = { documents: "Consultar documentos" };

function intro() {
  return h("section", { class: "page-intro" },
    h("div", { class: "page-intro-copy" },
      h("p", { class: "eyebrow" }, "CONFIGURACIÓN DE ASISTENTES"),
      h("h2", {}, "Agentes"),
      h("p", {}, "Elige un agente en el chat o crea uno con instrucciones y herramientas propias."),
    ),
    h("a", { class: "button primary", href: "#/chat" }, "Abrir chat"),
  );
}

function builtInCatalogue(builtins) {
  return h("section", { class: "card agent-catalogue" },
    h("div", { class: "section-heading" },
      h("div", {}, h("p", { class: "eyebrow" }, "DISPONIBLES"), h("h2", {}, "Agentes integrados")),
      h("span", { class: "period-label" }, `${builtins.length} agentes`),
    ),
    h("div", { class: "agent-grid" }, builtins.map((agent) =>
      h("article", { class: "agent-card" },
        h("div", { class: "agent-card-top" },
          h("span", { class: "agent-mark", "aria-hidden": "true" }, (agent.name || agent.id).slice(0, 1).toUpperCase()),
          h("span", { class: "agent-id" }, agent.id),
        ),
        h("h3", {}, agent.name),
        h("p", {}, agent.description || "Agente integrado de NEXARO."),
        h("div", { class: "agent-tools" },
          ...(agent.tools || []).length
            ? agent.tools.map((tool) => h("span", { class: "agent-chip" }, TOOL_LABELS[tool] ?? tool))
            : [h("span", { class: "agent-chip muted-chip" }, "Sin herramientas adicionales")],
        ),
      ),
    )),
  );
}

export async function agentsView({ container, shell }) {
  shell.setTitle("Agentes");
  const body = h("div", { class: "page-body agents-page stack" });
  container.append(body);

  let builtins = [];
  let models = [];
  try {
    const [agentList, modelInfo] = await Promise.all([api.agents(), api.models().catch(() => null)]);
    builtins = agentList.agents.filter((agent) => !agent.custom);
    models = modelInfo?.selectable ? modelInfo.models.map((model) => model.name) : [];
  } catch (error) {
    body.append(intro(), errorState(error.message));
    return;
  }

  const catalogue = builtInCatalogue(builtins);
  const formCard = h("section", { class: "card agent-form-card" });
  const listArea = h("section", { class: "card custom-agents-panel" },
    h("div", { class: "section-heading" },
      h("div", {}, h("p", { class: "eyebrow" }, "PERSONALIZADOS"), h("h2", {}, "Tus agentes")),
      h("span", { class: "period-label" }, "Acciones y permisos"),
    ),
  );
  append(body, [intro(), catalogue, formCard, listArea]);
  showForm(null);
  await reload();

  async function reload() {
    const status = h("div", { class: "custom-agent-table" });
    const heading = listArea.querySelector(".custom-agent-table");
    heading?.remove();
    listArea.append(status);
    clear(status).append(loadingState());
    try {
      const { agents } = await api.customAgents();
      const table = dataTable({
        caption: "Tus agentes personalizados",
        rows: agents,
        empty: { title: "Aún no tienes agentes", text: "Crea el primero con el formulario de arriba." },
        columns: [
          { key: "name", label: "Nombre" },
          { key: "category", label: "Categoría" },
          { key: "base_agent", label: "Basado en", value: (agent) => builtins.find((base) => base.id === agent.base_agent)?.name ?? agent.base_agent },
          { key: "status", label: "Estado", value: (agent) => (agent.status === "active" ? "Activo" : "Desactivado") },
          { key: "updated_at", label: "Actualizado", value: (agent) => formatDate(agent.updated_at) },
          {
            key: "actions",
            label: "Acciones",
            sortable: false,
            search: false,
            className: "actions",
            render: (agent) =>
              h("div", { class: "row-actions" },
                h("button", { class: "button secondary small", type: "button", "aria-label": `Editar ${agent.name}`, onclick: () => showForm(agent) }, "Editar"),
                h("button", { class: "button secondary small", type: "button", "aria-label": `Duplicar ${agent.name}`, onclick: () => run(() => api.duplicateCustomAgent(agent.id), "Copia creada (desactivada).") }, "Duplicar"),
                h("button", { class: "button secondary small", type: "button", "aria-label": `${agent.status === "active" ? "Desactivar" : "Activar"} ${agent.name}`, onclick: () => run(() => api.updateCustomAgent(agent.id, { status: agent.status === "active" ? "disabled" : "active" }), agent.status === "active" ? "Agente desactivado." : "Agente activado.") }, agent.status === "active" ? "Desactivar" : "Activar"),
                h("button", { class: "button danger small", type: "button", "aria-label": `Borrar ${agent.name}`, onclick: async () => {
                  if (!(await confirmDialog({ title: "¿Borrar agente?", message: `«${agent.name}» dejará de estar disponible en el chat. Las conversaciones se conservan.`, confirmLabel: "Borrar", danger: true }))) return;
                  await run(() => api.deleteCustomAgent(agent.id), "Agente borrado.");
                } }, "Borrar"),
              ),
          },
        ],
      });
      clear(status).append(table.element);
    } catch (error) {
      clear(status).append(errorState(error.message, { onRetry: reload }));
    }
  }

  async function run(action, message) {
    try {
      await action();
      toast(message);
      showForm(null);
      await reload();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  function showForm(agent) {
    const editing = Boolean(agent);
    const name = field({ id: "agent-name", label: "Nombre", required: true, maxlength: "80", value: agent?.name ?? "" });
    const description = field({ id: "agent-description", label: "Descripción", maxlength: "300", value: agent?.description ?? "" });
    const category = field({ id: "agent-category", label: "Categoría", maxlength: "40", value: agent?.category ?? "general" });
    const base = field({ id: "agent-base", label: "Basado en", options: builtins.map((item) => [item.id, item.name]), value: agent?.base_agent ?? "general", hint: "Hereda sus reglas de seguridad y, como máximo, sus herramientas." });
    const instructions = h("textarea", { id: "agent-instructions", rows: "5", maxlength: "4000", "aria-describedby": "agent-instructions-hint" });
    instructions.value = agent?.instructions ?? "";
    const modelOptions = [["auto", "Automático"], ...models.map((model) => [model, model])];
    if (agent?.model && !models.includes(agent.model)) modelOptions.push([agent.model, `${agent.model} (no instalado)`]);
    const model = field({ id: "agent-model", label: "Modelo", options: modelOptions, value: agent?.model ?? "auto" });
    const toolsBox = h("fieldset", { class: "choices" }, h("legend", {}, "Herramientas"));
    function drawTools() {
      const allowed = builtins.find((item) => item.id === base.input.value)?.tools ?? [];
      const selected = agent && agent.base_agent === base.input.value ? agent.tools : allowed;
      toolsBox.replaceChildren(
        h("legend", {}, "Herramientas"),
        ...(allowed.length
          ? allowed.map((tool) => h("label", { class: "choice" }, h("input", { type: "checkbox", name: "agent-tool", value: tool, checked: selected.includes(tool) }), h("span", {}, TOOL_LABELS[tool] ?? tool)))
          : [h("span", { class: "hint" }, "Este agente base no tiene herramientas.")]),
      );
    }
    base.input.addEventListener("change", drawTools);
    drawTools();

    const form = h("form", {
      id: "agent-form",
      class: "stack",
      onsubmit: async (event) => {
        event.preventDefault();
        const payload = {
          name: name.input.value.trim(),
          description: description.input.value.trim(),
          category: category.input.value.trim() || "general",
          base_agent: base.input.value,
          instructions: instructions.value,
          tools: [...toolsBox.querySelectorAll("input[name=agent-tool]:checked")].map((item) => item.value),
          model: model.input.value,
        };
        if (!payload.name) return toast("Ponle un nombre al agente.", { error: true });
        await run(() => (editing ? api.updateCustomAgent(agent.id, payload) : api.createCustomAgent(payload)), editing ? "Agente guardado." : "Agente creado. Ya puedes elegirlo en el chat.");
      },
    },
    name.element,
    description.element,
    category.element,
    base.element,
    h("div", { class: "field" },
      h("label", { for: "agent-instructions" }, "Instrucciones"),
      instructions,
      h("span", { class: "hint", id: "agent-instructions-hint" }, "Cómo debe trabajar este agente. No pueden saltarse las reglas de seguridad de NEXARO."),
    ),
    toolsBox,
    model.element,
    h("div", { class: "dialog-actions" },
      editing ? h("button", { class: "button secondary", type: "button", onclick: () => showForm(null) }, "Cancelar edición") : null,
      h("button", { class: "button primary", type: "submit" }, editing ? "Guardar cambios" : "Crear agente"),
    ),
    );
    clear(formCard).append(
      h("div", { class: "section-heading" },
        h("div", {}, h("p", { class: "eyebrow" }, editing ? "PERSONALIZACIÓN" : "CREAR"), h("h2", {}, editing ? `Editar «${agent.name}»` : "Crear un agente personal")),
      ),
      form,
    );
  }
}
