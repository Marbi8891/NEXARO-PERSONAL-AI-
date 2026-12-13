// Proyectos (ADR-0027): agrupan conversaciones y aportan contexto controlado (instrucciones,
// organización de documentos propuesta, agente y modelo preferidos). Todo viene de /api/projects.
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { field } from "../components/form.js";
import { pageHeader } from "../components/page-header.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h, shortDate } from "../dom.js";
import { navigate } from "../router.js";
import { rememberConversation, setChatProject } from "../state.js";
import { ACCEPT, formatBytes, openInDatalab } from "./files.js";

const MAX_INSTRUCTIONS = 8000;

// Opciones reales para el formulario: agentes, modelos instalados y organizaciones con documentos.
async function formOptions() {
  const [agents, models, organizations] = await Promise.allSettled([api.agents(), api.models(), api.organizations()]);
  return {
    agents: agents.status === "fulfilled" ? agents.value.agents ?? [] : [],
    models: models.status === "fulfilled" && models.value.selectable ? models.value.models ?? [] : [],
    organizations: organizations.status === "fulfilled" ? organizations.value.organizations ?? [] : [],
  };
}

function projectForm({ project = null, options, onSaved, onCancel }) {
  const name = field({ id: "project-name", label: "Nombre", required: true, maxlength: "80", value: project?.name ?? "", autocomplete: "off" });
  const description = field({ id: "project-description", label: "Descripción", maxlength: "500", value: project?.description ?? "", hint: "Opcional. Solo para ti; no se envía al modelo." });
  const instructions = h("textarea", { id: "project-instructions", rows: "6", maxlength: String(MAX_INSTRUCTIONS), "aria-describedby": "project-instructions-hint" });
  instructions.value = project?.instructions ?? "";
  const agent = field({
    id: "project-agent",
    label: "Agente por defecto",
    options: [["", "El que elija en cada conversación"], ...options.agents.map((a) => [a.id, a.name])],
    value: project?.agent ?? "",
  });
  const model = field({
    id: "project-model",
    label: "Modelo por defecto",
    options: [["", "Automático"], ...options.models.map((m) => [m.name, m.name])],
    value: project?.model ?? "",
  });
  const documents = field({
    id: "project-documents",
    label: "Documentos de",
    options: [["", "Ninguna organización"], ...options.organizations.map((o) => [o.id, o.name])],
    value: project?.document_organization_id ?? "",
    hint: "Se propone en el chat; los documentos solo se consultan si lo marcas.",
  });
  const error = h("p", { class: "form-error", role: "alert" });
  const submit = h("button", { class: "button primary", type: "submit" }, project ? "Guardar cambios" : "Crear proyecto");

  async function save(event) {
    event.preventDefault();
    error.textContent = "";
    const body = {
      name: name.input.value,
      description: description.input.value,
      instructions: instructions.value,
      agent: agent.input.value || null,
      model: model.input.value || null,
      document_organization_id: documents.input.value || null,
    };
    submit.disabled = true;
    try {
      const saved = project ? await api.updateProject(project.id, body) : await api.createProject(body);
      onSaved(saved);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      submit.disabled = false;
    }
  }

  return h("form", { class: "project-form stack", onsubmit: save },
    name.element,
    description.element,
    h("div", { class: "field" },
      h("label", { for: "project-instructions" }, "Instrucciones"),
      instructions,
      h("span", { class: "hint", id: "project-instructions-hint" }, "Se añaden al contexto de cada conversación del proyecto, sin anular las reglas de NEXARO."),
    ),
    h("div", { class: "form-row" }, agent.element, model.element),
    documents.element,
    error,
    h("div", { class: "form-actions" }, onCancel ? h("button", { class: "button secondary", type: "button", onclick: onCancel }, "Cancelar") : null, submit),
  );
}

export async function projectsView({ container, shell }) {
  shell.setTitle("Proyectos");
  const body = h("div", { class: "page-body stack projects-page" });
  container.append(body);
  const header = pageHeader({
    description: "Agrupa conversaciones con sus instrucciones, documentos y agente.",
    actions: h("button", { class: "button primary", type: "button", onclick: () => showForm() }, "Nuevo proyecto"),
  });
  const formSlot = h("div", {});
  const list = h("div", {});
  body.append(header, formSlot, list);
  let options = null;

  async function showForm() {
    options ??= await formOptions();
    clear(formSlot).append(h("section", { class: "card" },
      h("h2", {}, "Nuevo proyecto"),
      projectForm({
        options,
        onSaved: (project) => {
          toast("Proyecto creado.");
          navigate(`/projects/${encodeURIComponent(project.id)}`);
        },
        onCancel: () => clear(formSlot),
      }),
    ));
    formSlot.querySelector("#project-name")?.focus();
  }

  async function load() {
    clear(list).append(loadingState("Cargando proyectos..."));
    try {
      const { projects } = await api.projects();
      clear(list);
      if (!projects.length) {
        list.append(emptyState({ title: "Aún no tienes proyectos", text: "Un proyecto reúne conversaciones sobre un mismo tema con instrucciones comunes.", action: h("button", { class: "button secondary", type: "button", onclick: () => showForm() }, "Crear el primero") }));
        return;
      }
      list.append(h("ul", { class: "project-list" }, projects.map((project) =>
        h("li", {}, h("a", { href: `#/projects/${encodeURIComponent(project.id)}`, class: "project-row" },
          h("span", { class: "project-copy" },
            h("strong", {}, project.name),
            project.description ? h("span", { class: "project-desc" }, project.description) : null,
          ),
          h("span", { class: "project-meta" },
            `${project.conversation_count} ${project.conversation_count === 1 ? "conversación" : "conversaciones"}`,
            project.last_activity ? h("time", { datetime: project.last_activity }, shortDate(project.last_activity)) : null,
          ),
        )))));
    } catch {
      clear(list).append(errorState("No se pudieron cargar los proyectos.", { onRetry: load }));
    }
  }
  await load();
}

export async function projectView({ container, params, shell }) {
  const projectId = params[0];
  const body = h("div", { class: "page-body stack project-page" });
  container.append(body);
  shell.setTitle("Proyecto");

  function startChat(project) {
    // El proyecto viaja con el primer mensaje; el chat preselecciona su agente y su modelo.
    setChatProject(project);
    rememberConversation(null);
    navigate("/chat");
  }

  async function remove(project) {
    const confirmed = await confirmDialog({
      title: "Eliminar proyecto",
      message: `Se eliminará «${project.name}». Sus conversaciones no se borran: quedan sin proyecto.`,
      confirmLabel: "Eliminar",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await api.deleteProject(project.id);
    } catch (error) {
      toast(error.message, { error: true });
      return;
    }
    toast("Proyecto eliminado.");
    navigate("/projects");
  }

  async function newDocument(project) {
    try {
      const created = await api.createWriting({ title: "Documento sin título", kind: "document", project_id: project.id });
      navigate(`/writing/${encodeURIComponent(created.id)}`);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function uploadToProject(project, input) {
    for (const file of input.files) {
      try {
        await api.uploadFile(file, file.name, { projectId: project.id });
      } catch (error) {
        toast(`${file.name}: ${error.message}`, { error: true });
      }
    }
    await load();
  }

  // Conocimiento del proyecto (ADR-0059): un archivo del proyecto pasa a ser documento de la
  // organización marcado con el proyecto; el chat del proyecto busca solo en esos documentos.
  async function addToKnowledge(project, file, button) {
    button.disabled = true;
    try {
      await api.fileToKnowledge(project.document_organization_id, file.id, project.id);
      toast(`«${file.name}» añadido al conocimiento del proyecto.`);
      await load();
    } catch (error) {
      button.disabled = false;
      toast(error.message, { error: true });
    }
  }

  function knowledgeCard(project, organization) {
    let content;
    if (!project.document_organization_id) {
      content = h("p", { class: "hint" }, "Elige una organización de documentos en Contexto para que el proyecto tenga su propio conocimiento.");
    } else if (project.documents === null) {
      content = h("p", { class: "hint" }, "Ya no tienes acceso a los documentos de la organización de este proyecto.");
    } else {
      content = h("div", { class: "stack" },
        project.documents.length
          ? h("ul", { class: "recent-list project-knowledge" }, project.documents.map((d) =>
            h("li", {}, h("span", { class: "recent-copy" }, h("strong", {}, d.title), h("small", {}, `${d.chunk_count} ${d.chunk_count === 1 ? "fragmento" : "fragmentos"}`)))))
          : h("p", { class: "hint" }, "Sin documentos propios: con documentos activados, el chat busca en toda la organización. Añade archivos desde «Archivos»."),
        h("p", { class: "hint" }, `Con documentos, el chat de este proyecto solo busca en ellos. Son documentos de ${organization?.name ?? "la organización"}: los ven sus miembros con permiso de lectura.`),
      );
    }
    return h("section", { class: "card" }, h("h2", {}, "Conocimiento del proyecto"), content);
  }

  function render(project, options, documents, files) {
    shell.setTitle(project.name);
    const organization = options.organizations.find((o) => o.id === project.document_organization_id);
    const agent = options.agents.find((a) => a.id === project.agent);
    const contextRow = (label, value) => h("div", { class: "status-row" }, h("dt", {}, label), h("dd", {}, value));
    const contextCard = h("section", { class: "card project-context" },
      h("div", { class: "section-heading" }, h("h2", {}, "Contexto"), h("button", { class: "text-link link-button", type: "button", onclick: edit }, "Editar")),
      h("dl", { class: "status-list" },
        contextRow("Instrucciones", project.instructions ? "Sí" : "Ninguna"),
        contextRow("Documentos", organization ? organization.name : project.document_organization_id ? "Organización sin acceso" : "Ninguno"),
        contextRow("Agente", agent ? agent.name : project.agent ?? "El de cada conversación"),
        contextRow("Modelo", project.model ?? "Automático"),
      ),
      project.instructions ? h("details", { class: "project-instructions" }, h("summary", {}, "Ver instrucciones"), h("p", {}, project.instructions)) : null,
    );
    const conversations = project.conversations.length
      ? h("ul", { class: "recent-list" }, project.conversations.map((c) =>
        h("li", {}, h("a", { href: `#/chat/${encodeURIComponent(c.id)}` },
          h("span", { class: "recent-copy" }, h("strong", {}, c.title || "Conversación"), h("small", {}, `${c.message_count} ${c.message_count === 1 ? "mensaje" : "mensajes"}`)),
          h("time", { datetime: c.last_activity ?? c.created_at }, shortDate(c.last_activity ?? c.created_at)),
        ))))
      : emptyState({ title: "Sin conversaciones", text: "Las conversaciones que empieces aquí usarán el contexto del proyecto." });

    // Writing en el proyecto (ADR-0029): mismos documentos que en #/writing, filtrados aquí.
    const writing = documents.length
      ? h("ul", { class: "recent-list project-writing" }, documents.map((d) =>
        h("li", {}, h("a", { href: `#/writing/${encodeURIComponent(d.id)}` },
          h("span", { class: "recent-copy" }, h("strong", {}, d.title), h("small", {}, `${d.characters} caracteres`)),
          h("time", { datetime: d.updated_at }, shortDate(d.updated_at)),
        ))))
      : h("p", { class: "hint" }, "Los documentos de Writing que asignes a este proyecto aparecerán aquí y usarán sus instrucciones.");

    // Archivos del proyecto (ADR-0030): el almacenamiento común, filtrado aquí.
    const fileInput = h("input", { id: "project-files-input", type: "file", accept: ACCEPT, multiple: true, class: "visually-hidden", onchange: (e) => uploadToProject(project, e.target) });
    const filesList = files.length
      ? h("ul", { class: "recent-list project-files" }, files.map((f) =>
        h("li", { class: "project-file" },
          h("a", { href: api.fileUrl(f.id), download: f.name },
            h("span", { class: "recent-copy" }, h("strong", {}, f.name), h("small", {}, formatBytes(f.size_bytes))),
            h("time", { datetime: f.updated_at }, shortDate(f.updated_at))),
          f.kind === "data" ? h("button", { class: "text-link link-button", type: "button", onclick: () => openInDatalab(f.id) }, "Data Lab") : null,
          project.document_organization_id && project.documents !== null
            ? h("button", { class: "text-link link-button", type: "button", onclick: (e) => addToKnowledge(project, f, e.currentTarget) }, "Añadir al conocimiento")
            : null)))
      : h("p", { class: "hint" }, "Los archivos que subas aquí o guardes desde Data Lab y Writing en este proyecto aparecerán aquí.");

    clear(body).append(
      pageHeader({
        description: project.description || "Proyecto",
        actions: h("button", { class: "button primary", type: "button", onclick: () => startChat(project) }, "Nueva conversación"),
      }),
      h("div", { class: "project-grid" },
        h("div", { class: "stack" },
          h("section", { class: "card" }, h("h2", {}, "Conversaciones"), conversations),
          knowledgeCard(project, organization),
          h("section", { class: "card" },
            h("div", { class: "section-heading" }, h("h2", {}, "Documentos de Writing"), h("button", { class: "text-link link-button", type: "button", onclick: () => newDocument(project) }, "Nuevo documento")),
            writing),
          h("section", { class: "card" },
            h("div", { class: "section-heading" }, h("h2", {}, "Archivos"), fileInput, h("label", { class: "text-link link-button", for: "project-files-input" }, "Subir archivos")),
            filesList)),
        h("div", { class: "stack" }, contextCard,
          h("section", { class: "card" }, h("h2", {}, "Eliminar"), h("p", { class: "hint" }, "Las conversaciones se conservan, sin proyecto."), h("button", { class: "button danger", type: "button", onclick: () => remove(project) }, "Eliminar proyecto"))),
      ),
    );

    function edit() {
      clear(body).append(h("section", { class: "card" },
        h("h2", {}, "Editar proyecto"),
        projectForm({
          project,
          options,
          onSaved: async () => {
            toast("Proyecto actualizado.");
            await load();
          },
          onCancel: () => load(),
        }),
      ));
    }
  }

  async function load() {
    clear(body).append(loadingState("Cargando proyecto..."));
    try {
      const [project, options, writing, stored] = await Promise.all([
        api.project(projectId),
        formOptions(),
        api.writings(projectId).catch(() => ({ documents: [] })),
        api.files({ projectId }).catch(() => ({ files: [] })),
      ]);
      render(project, options, writing.documents, stored.files);
    } catch (error) {
      if (error.status === 404) {
        clear(body).append(emptyState({ title: "Proyecto no encontrado", text: "No existe o no es tuyo.", action: h("a", { class: "button secondary", href: "#/projects" }, "Ver proyectos") }));
        return;
      }
      clear(body).append(errorState("No se pudo cargar el proyecto.", { onRetry: load }));
    }
  }
  await load();
}
