import { api } from "../api.js";
import { confirmDialog, promptDialog } from "../components/dialog.js";
import { icon } from "../components/icons.js";
import { toast } from "../components/toast.js";
import { clear, h, shortDate } from "../dom.js";
import { renderMarkdown } from "../markdown.js";
import { navigate } from "../router.js";
import { rememberAgent, rememberConversation, rememberModel, rememberedAgent, rememberedConversation, rememberedModel, takeChatDraft } from "../state.js";

export async function chatView({ container, sidebar, params, shell }) {
  shell.setTitle("Chat");
  let conversationId = params[0] || null;
  let sending = false;
  let controller = null;

  const messages = h("div", { class: "messages", role: "log", "aria-live": "polite" });
  const PLACEHOLDERS = { tutor: "Cuéntame tu ejercicio o pega tu código..." };
  const DEFAULT_PLACEHOLDER = "Escribe un mensaje";
  const input = h("textarea", { id: "message", rows: "2", placeholder: DEFAULT_PLACEHOLDER, "aria-label": "Mensaje", "aria-describedby": "message-keys", title: "Intro envía. Mayús + Intro salta de línea.", maxlength: "8000" });
  // Agente especializado (ADR-0022): la lista llega de GET /api/agents; hasta entonces, el general.
  // Se recuerda entre visitas.
  let agents = [{ id: "general", name: "Asistente general", description: "", tools: ["documents"] }];
  const agentSelect = h("select", { id: "chat-agent", "aria-describedby": "chat-agent-hint" });
  // La descripción del agente va en el title del selector; aquí solo para lectores de pantalla.
  const agentHint = h("span", { class: "visually-hidden", id: "chat-agent-hint" });
  const agentBar = h("label", { class: "mode-toggle" }, h("span", {}, "Agente"), agentSelect, agentHint);
  const currentAgent = () => agents.find((a) => a.id === agentSelect.value) || agents[0];
  function renderAgents(selected) {
    // Los de organización llevan su nombre: dos organizaciones pueden tener un agente igual.
    agentSelect.replaceChildren(...agents.map((a) => h("option", { value: a.id, title: a.description }, a.scope === "organization" ? `${a.name} (${a.organization_name})` : a.name)));
    agentSelect.value = agents.some((a) => a.id === selected) ? selected : "general";
  }
  renderAgents("general");
  const send = h("button", { class: "button primary", type: "submit" }, "Enviar");
  // Documentos: opt-in. Solo se muestra si el usuario pertenece a alguna organización.
  const useDocuments = h("input", { id: "use-documents", type: "checkbox" });
  const documentsOrg = h("select", { id: "documents-org", "aria-label": "Organización de los documentos", hidden: true });
  const documentsBar = h("label", { class: "docs-toggle", hidden: true }, useDocuments, h("span", {}, "Consultar mis documentos"), documentsOrg);
  // Las herramientas dependen del agente: sin «documents», el interruptor se desactiva.
  function applyAgent() {
    const agent = currentAgent();
    input.placeholder = PLACEHOLDERS[agent.id] || DEFAULT_PLACEHOLDER;
    agentHint.textContent = agent.description;
    agentSelect.title = agent.description || agent.name;
    const canRead = agent.tools.includes("documents");
    useDocuments.disabled = !canRead;
    documentsOrg.disabled = !canRead;
    if (!canRead) useDocuments.checked = false;
    documentsBar.title = canRead ? "" : "Este agente no consulta documentos";
    rememberAgent(agent.id);
  }
  agentSelect.addEventListener("change", applyAgent);

  async function loadAgents() {
    try {
      const data = await api.agents();
      if (data.agents?.length) agents = data.agents;
    } catch {
      // Sin la lista: el chat sigue con el agente general.
    }
    renderAgents(rememberedAgent());
    applyAgent();
  }
  // En paralelo con la conversación: no retrasa ni pisa lo que el usuario ya esté escribiendo.
  const agentsReady = loadAgents();

  // Modelo: la lista se descubre en el proveedor (GET /api/models), nunca está fija aquí.
  // «auto» = el modelo configurado con sus respaldos. Un modelo elegido no se cambia por otro:
  // si deja de estar instalado, el servidor responde con un error claro.
  const modelSelect = h("select", { id: "chat-model" });
  const modelHint = h("span", { class: "hint", id: "chat-model-hint" });
  const modelBar = h("label", { class: "mode-toggle", hidden: true }, h("span", {}, "Modelo"), modelSelect, modelHint);
  let modelInfo = null;
  function renderModels(selected) {
    const installed = modelInfo?.models ?? [];
    const options = [h("option", { value: "auto" }, `Automático (${modelInfo?.default_model ?? "predeterminado"})`)];
    for (const m of installed) options.push(h("option", { value: m.name }, m.parameter_size ? `${m.name} (${m.parameter_size})` : m.name));
    if (selected && selected !== "auto" && !installed.some((m) => m.name === selected)) {
      options.push(h("option", { value: selected }, `${selected} (no instalado)`));
    }
    modelSelect.replaceChildren(...options);
    modelSelect.value = selected || "auto";
    applyModel();
  }
  function applyModel() {
    const value = modelSelect.value;
    if (modelInfo && modelInfo.available === false) modelHint.textContent = "El proveedor de modelos no responde.";
    else if (value === "auto") modelHint.textContent = `Activo: ${modelInfo?.default_model ?? "predeterminado"}${modelInfo?.fallback?.length ? " (con respaldo)" : ""}`;
    else if (!(modelInfo?.models ?? []).some((m) => m.name === value)) modelHint.textContent = `«${value}» no está instalado: elige otro.`;
    else modelHint.textContent = `Activo: ${value}`;
    // «Activo: …» repite lo que ya dice el selector: solo se muestra si hay un problema.
    modelHint.classList.toggle("is-warning", !/^Activo: /.test(modelHint.textContent));
  }
  modelSelect.addEventListener("change", () => {
    applyModel();
    if (!conversationId) rememberModel(modelSelect.value);
  });
  async function loadModels() {
    try {
      modelInfo = await api.models();
    } catch {
      modelInfo = null; // sin la lista, el chat sigue en automático
    }
    modelBar.hidden = !modelInfo?.selectable;
    renderModels(conversationId ? modelSelect.value || "auto" : rememberedModel());
  }
  const modelsReady = loadModels();
  const list = h("div", { class: "conversation-list" });
  const startNew = () => {
    rememberConversation(null);
    navigate("/chat");
  };
  const newChat = h("button", { class: "button secondary", type: "button", onclick: startNew }, icon("plus", { size: 16 }), "Nueva conversación");

  sidebar.append(newChat, h("h2", { class: "history-heading" }, "Historial"), list);

  function welcome() {
    clear(messages).append(
      h("div", { class: "welcome" }, h("h2", {}, "Nueva conversación"), h("p", {}, "Se guarda en tu cuenta y solo tú puedes verla.")),
    );
  }

  function addMessage(role, text, { copy = false } = {}) {
    messages.querySelector(".welcome")?.remove();
    const markdown = role === "assistant";
    const node = h("div", { class: `message ${role}${markdown ? " md" : ""}` });
    if (markdown) node.append(...renderMarkdown(text));
    else node.textContent = text;
    if (copy && text) addCopy(node, () => text);
    messages.append(node);
    messages.scrollTop = messages.scrollHeight;
    return node;
  }

  // Copia el texto original del mensaje (no el HTML pintado). Solo con la API del portapapeles:
  // si el navegador la bloquea (contexto no seguro, permisos), se avisa en lugar de fallar en silencio.
  function addCopy(node, getText) {
    const label = h("span", { class: "visually-hidden" }, "Copiar");
    const button = h("button", { class: "message-copy", type: "button", "aria-label": "Copiar mensaje", title: "Copiar mensaje" }, icon("copy", { size: 15 }), label);
    let timer = null;
    button.addEventListener("click", async () => {
      try {
        if (!navigator.clipboard?.writeText) throw new Error("sin portapapeles");
        await navigator.clipboard.writeText(getText());
      } catch {
        toast("No se pudo copiar. Selecciona el texto y cópialo manualmente.", { error: true });
        return;
      }
      button.replaceChildren(icon("check", { size: 15 }), label);
      label.textContent = "Copiado";
      button.setAttribute("aria-label", "Copiado");
      clearTimeout(timer);
      timer = setTimeout(() => {
        button.replaceChildren(icon("copy", { size: 15 }), label);
        label.textContent = "Copiar";
        button.setAttribute("aria-label", "Copiar mensaje");
      }, 1600);
    });
    node.append(h("div", { class: "message-actions" }, button));
  }

  function addNote(parent, text, kind = "note") {
    parent.append(h("div", { class: `message-note ${kind}` }, text));
  }

  function addSources(parent, sources) {
    if (!sources.length) return addNote(parent, "No hay fragmentos relevantes en tus documentos para este mensaje.");
    parent.append(
      h(
        "details",
        { class: "message-sources" },
        h("summary", {}, `Fuentes (${sources.length})`),
        h("ol", { class: "sources" }, sources.map((s) => h("li", {}, h("strong", {}, s.title), h("span", { class: "hint" }, `, fragmento ${s.ordinal + 1}`), h("p", {}, s.snippet)))),
      ),
    );
  }

  async function loadOrganizations() {
    try {
      const { organizations } = await api.organizations();
      if (!organizations.length) return;
      documentsOrg.replaceChildren(...organizations.map((o) => h("option", { value: o.id }, o.name)));
      documentsOrg.hidden = organizations.length < 2;
      documentsBar.hidden = false;
    } catch {
      // Sin organizaciones o sin permiso: el chat funciona igual, sin documentos.
    }
  }

  // Solo se repinta el mensaje en curso, como mucho cada ~60 ms, no todo el historial.
  function liveRenderer(node) {
    let text = "";
    let timer = null;
    const paint = () => {
      timer = null;
      node.replaceChildren(...renderMarkdown(text));
      messages.scrollTop = messages.scrollHeight;
    };
    return {
      push(piece) {
        text += piece;
        if (timer === null) timer = setTimeout(paint, 60);
      },
      flush() {
        if (timer !== null) clearTimeout(timer);
        if (text) paint();
      },
      get text() {
        return text;
      },
    };
  }

  function setSending(value) {
    sending = value;
    send.textContent = value ? "Detener" : "Enviar";
    send.type = value ? "button" : "submit";
    send.classList.toggle("danger", value);
    send.setAttribute("aria-label", value ? "Detener la respuesta" : "Enviar mensaje");
  }

  async function loadHistory() {
    try {
      const { conversations } = await api.conversations();
      clear(list);
      if (!conversations.length) list.append(h("div", { class: "history-empty" }, "Aún no hay conversaciones."));
      for (const item of conversations) {
        const active = item.id === conversationId;
        const title = item.title || item.preview || "Conversación";
        list.append(
          h(
            "div",
            { class: "history-row" },
            h(
              "button",
              { class: `history-item${active ? " active" : ""}`, type: "button", "aria-current": active ? "true" : null, onclick: () => navigate(`/chat/${encodeURIComponent(item.id)}`) },
              h("span", { class: "history-title" }, title),
              h("span", { class: "history-meta" }, `${item.message_count} ${item.message_count === 1 ? "mensaje" : "mensajes"}, ${shortDate(item.last_activity)}`),
            ),
            h("button", { class: "history-action history-rename", type: "button", "aria-label": `Renombrar la conversación: ${title}`, title: "Renombrar", onclick: () => renameConversation(item.id, title) }, icon("edit", { size: 15 })),
            h("button", { class: "history-action history-delete", type: "button", "aria-label": `Eliminar la conversación: ${title}`, title: "Eliminar", onclick: () => removeConversation(item.id) }, icon("trash", { size: 15 })),
          ),
        );
      }
    } catch (error) {
      clear(list).append(h("div", { class: "history-empty" }, error.message));
    }
  }

  async function renameConversation(id, current) {
    const title = await promptDialog({ title: "Renombrar conversación", label: "Título", value: current, confirmLabel: "Renombrar", maxLength: 120 });
    if (title === null || title === current) return;
    try {
      await api.renameConversation(id, title);
    } catch (error) {
      toast(error.message, { error: true });
      return;
    }
    toast("Conversación renombrada.");
    await loadHistory();
  }

  async function removeConversation(id) {
    const confirmed = await confirmDialog({
      title: "Eliminar conversación",
      message: "Se borrarán la conversación y todos sus mensajes. No se puede deshacer.",
      confirmLabel: "Eliminar",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await api.deleteConversation(id);
    } catch (error) {
      if (error.status !== 404) {
        toast(error.message, { error: true });
        return;
      }
    }
    toast("Conversación eliminada.");
    if (id === conversationId) startNew();
    else await loadHistory();
  }

  async function openConversation(id) {
    try {
      const data = await api.conversation(id);
      conversationId = id;
      rememberConversation(id);
      clear(messages);
      for (const message of data.messages) addMessage(message.role === "user" ? "user" : "assistant", message.content, { copy: true });
      // Al reabrir una conversación se continúa con su modelo y con el agente de la última respuesta.
      await modelsReady;
      renderModels(data.conversation.model || "auto");
      await agentsReady;
      const last = [...data.messages].reverse().find((m) => m.role === "assistant" && m.agent);
      if (last && agents.some((a) => a.id === last.agent)) {
        agentSelect.value = last.agent;
        applyAgent();
      }
    } catch (error) {
      if (error.status === 404) {
        rememberConversation(null);
        conversationId = null;
        welcome();
        navigate("/chat");
        return;
      }
      clear(messages);
      addMessage("assistant error", error.message);
    }
  }

  async function onSubmit(event) {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || sending) return;
    setSending(true);
    input.value = "";
    addMessage("user", text, { copy: true });
    const pending = addMessage("assistant", "Pensando...");
    pending.classList.add("generating");
    pending.setAttribute("aria-busy", "true");
    const live = liveRenderer(pending);
    let started = false;
    let failure = null;
    let truncated = false;
    let aborted = false;
    let sources = null;
    const documentOrganizationId = !documentsBar.hidden && !useDocuments.disabled && useDocuments.checked ? documentsOrg.value : null;
    controller = new AbortController();
    try {
      await api.chatStream(text, conversationId, {
        signal: controller.signal,
        documentOrganizationId,
        agent: agentSelect.value,
        model: modelBar.hidden ? null : modelSelect.value,
        onEvent(item) {
          if (item.event === "start") {
            const isNew = item.conversation_id !== conversationId;
            conversationId = item.conversation_id;
            rememberConversation(conversationId);
            if (isNew) history.replaceState(null, "", `#/chat/${encodeURIComponent(conversationId)}`);
          } else if (item.event === "sources") sources = item.sources;
          else if (item.event === "token") {
            if (!started) {
              started = true;
              pending.replaceChildren();
            }
            live.push(item.content);
          } else if (item.event === "done") truncated = Boolean(item.truncated);
          else if (item.event === "error") failure = item.message;
        },
      });
    } catch (error) {
      if (error?.name === "AbortError") aborted = true;
      else failure = error.message;
    } finally {
      live.flush();
      pending.classList.remove("generating");
      pending.removeAttribute("aria-busy");
      controller = null;
    }
    if (aborted) {
      if (!started) pending.replaceChildren();
      addNote(pending, "Respuesta detenida.");
    } else if (failure) {
      if (!started) {
        pending.className = "message assistant error";
        pending.textContent = failure;
      } else addNote(pending, failure, "error");
    } else if (truncated) addNote(pending, "Respuesta cortada por el límite de longitud. Pídeme que continúe.");
    if (sources && !failure) addSources(pending, sources);
    if (live.text) addCopy(pending, () => live.text);
    setSending(false);
    input.focus();
    await loadHistory();
    shell.refreshHealth();
  }

  send.addEventListener("click", () => {
    if (sending) controller?.abort();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!sending) send.click();
    }
  });

  container.append(
    h(
      "div",
      { class: "chat-main" },
      messages,
      h(
        "div",
        { class: "composer-wrap" },
        h("form", { class: "composer", onsubmit: onSubmit }, input, send),
        h("span", { class: "visually-hidden", id: "message-keys" }, "Intro envía. Mayús + Intro salta de línea."),
        h("div", { class: "chat-options" }, agentBar, modelBar, documentsBar),
      ),
    ),
  );

  // Restaurar la última conversación al entrar en /chat sin id.
  if (!conversationId) {
    const remembered = rememberedConversation();
    if (remembered) {
      await openConversation(remembered);
      if (conversationId) history.replaceState(null, "", `#/chat/${encodeURIComponent(conversationId)}`);
    } else welcome();
  } else await openConversation(conversationId);
  await loadHistory();
  await loadOrganizations();
  // Borrador preparado desde la biblioteca de prompts: se coloca en el cuadro, no se envía solo.
  const draft = takeChatDraft();
  if (draft) input.value = draft;
  input.focus();
}
