// Paneles de administración. Desde ADR-0052 no tienen vista propia: el Control Center
// (views/control.js) los monta como secciones (Usuarios, Auditoría, IA y modelos, Infraestructura).
import { api, pullModel } from "../api.js";
import { confirmDialog, passwordDialog, promptDialog } from "../components/dialog.js";
import { field } from "../components/form.js";

import { dataTable } from "../components/table.js";
import { toast } from "../components/toast.js";
import { getUser } from "../state.js";
import { clear, formatDate, h, shortDate } from "../dom.js";

const getUserId = () => getUser()?.id;
const STATUS = { approved: ["ok", "Aprobado"], pending: ["warn", "Pendiente"], rejected: ["bad", "Rechazado"] };

export async function usersPanel(panel) {
  const registrationCard = h("section", { class: "card" });
  let registrationOpen = false;

  async function guarded(action, success) {
    try {
      await action();
      toast(success);
      await refresh();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  const act = (label, run, success, confirm) =>
    h("button", { class: "button secondary small", type: "button", onclick: async () => { if (confirm && !(await confirmDialog(confirm))) return; guarded(run, success); } }, label);

  function renderRegistration() {
    clear(registrationCard).append(
      h(
        "div",
        { class: "switch-row" },
        h("div", {}, h("h2", {}, "Registro público"), h("p", {}, registrationOpen ? "Abierto: cualquiera puede solicitar acceso (requiere aprobación)." : "Cerrado: solo los administradores crean cuentas.")),
        h("button", { class: "button secondary", type: "button", onclick: () => guarded(() => api.adminSetRegistration(!registrationOpen), registrationOpen ? "Registro público desactivado." : "Registro público activado.") }, registrationOpen ? "Cerrar registro" : "Abrir registro"),
      ),
    );
  }

  const email = field({ id: "new-email", label: "Correo", type: "email", required: true, autocomplete: "off" });
  const password = field({ id: "new-password", label: "Contraseña", type: "password", required: true, minlength: "12", autocomplete: "new-password", hint: "Mínimo 12 caracteres." });
  const create = h(
    "form",
    {
      class: "inline-form",
      onsubmit: (event) => {
        event.preventDefault();
        guarded(async () => {
          await api.adminCreateUser(email.input.value.trim(), password.input.value);
          email.input.value = "";
          password.input.value = "";
        }, "Usuario creado.");
      },
    },
    email.element,
    password.element,
    h("button", { class: "button", type: "submit" }, "Crear usuario"),
  );

  const table = dataTable({
    caption: "Usuarios",
    initialSort: { key: "created_at", dir: -1 },
    filters: [
      { key: "role", label: "Rol", options: [["admin", "Administrador"], ["user", "Usuario"]] },
      { key: "approval_status", label: "Estado", options: [["approved", "Aprobado"], ["pending", "Pendiente"], ["rejected", "Rechazado"]] },
    ],
    empty: { title: "Sin usuarios", text: "Crea el primero con el formulario de arriba." },
    columns: [
      { key: "email", label: "Correo" },
      { key: "role", label: "Rol" },
      {
        key: "approval_status",
        label: "Estado",
        value: (u) => `${STATUS[u.approval_status]?.[1] ?? u.approval_status} ${u.is_active ? "Activo" : "Inactivo"}`,
        render: (u) => {
          const [tone, label] = STATUS[u.approval_status] ?? ["warn", u.approval_status];
          return [h("span", { class: `badge ${tone}` }, label), " ", h("span", { class: `badge ${u.is_active ? "ok" : "bad"}` }, u.is_active ? "Activo" : "Inactivo")];
        },
      },
      {
        key: "mfa",
        label: "Segundo factor",
        value: (u) => (u.mfa ? `Sí ${u.totp ? "TOTP" : ""} ${u.passkeys ? "passkey" : ""}` : "No"),
        render: (u) =>
          u.mfa
            ? h("span", { class: "badge ok" }, [u.totp ? "App" : null, u.passkeys ? `${u.passkeys} passkey${u.passkeys > 1 ? "s" : ""}` : null].filter(Boolean).join(" + "))
            : h("span", { class: `badge ${u.role === "admin" ? "bad" : "warn"}` }, "Sin MFA"),
      },
      { key: "last_login_at", label: "Último acceso", value: (u) => u.last_login_at ?? "", render: (u) => (u.last_login_at ? shortDate(u.last_login_at) : "Nunca") },
      { key: "active_sessions", label: "Sesiones" },
      { key: "created_at", label: "Alta", value: (u) => formatDate(u.created_at) },
      {
        key: "actions",
        label: "Acciones",
        sortable: false,
        search: false,
        className: "actions",
        render: (u) => {
          const buttons = [];
          if (u.approval_status === "pending") {
            buttons.push(
              act("Aprobar", () => api.adminApprove(u.id), "Usuario aprobado."),
              act("Rechazar", () => api.adminReject(u.id), "Usuario rechazado.", { title: "¿Rechazar solicitud?", message: `Se rechazará la solicitud de ${u.email}.`, confirmLabel: "Rechazar", danger: true }),
            );
          }
          if (u.approval_status === "approved") {
            buttons.push(
              u.is_active
                ? act("Desactivar", () => api.adminSetActive(u.id, false), "Usuario desactivado.", { title: "¿Desactivar usuario?", message: `${u.email} no podrá iniciar sesión y sus sesiones se cerrarán.`, confirmLabel: "Desactivar", danger: true })
                : act("Activar", () => api.adminSetActive(u.id, true), "Usuario activado."),
            );
          }
          if (u.active_sessions > 0 && u.id !== getUserId()) {
            buttons.push(
              h("button", { class: "button secondary small", type: "button", onclick: () => revokeSessions(u) }, "Cerrar sesiones"),
            );
          }
          if (u.mfa && u.id !== getUserId()) {
            buttons.push(h("button", { class: "button danger small", type: "button", onclick: () => resetMfa(u) }, "Restablecer MFA"));
          }
          return buttons;
        },
      },
    ],
  });

  async function revokeSessions(u) {
    const reason = await promptDialog({ title: `Cerrar las sesiones de ${u.email}`, label: "Motivo (queda en la auditoría)", value: "", confirmLabel: "Cerrar sesiones", maxLength: 500 });
    if (reason === null) return;
    guarded(() => api.adminRevokeUserSessions(u.id, reason), "Sesiones cerradas.");
  }

  // Recuperación asistida: el usuario perdió sus factores. Motivo obligatorio y reautenticación.
  async function resetMfa(u) {
    const reason = await promptDialog({ title: `Restablecer el MFA de ${u.email}`, label: "Motivo y cómo has comprobado su identidad (mín. 10 caracteres)", value: "", confirmLabel: "Continuar", maxLength: 500 });
    if (reason === null) return;
    if (reason.length < 10) return toast("Explica el motivo (al menos 10 caracteres).", { error: true });
    const sure = await confirmDialog({ title: "¿Restablecer el MFA?", message: `Se quitarán la app autenticadora, las passkeys y los códigos de ${u.email}, y se cerrarán sus sesiones. Tendrá que activarlo de nuevo.`, confirmLabel: "Restablecer", danger: true });
    if (!sure) return;
    guarded(async () => {
      try {
        await api.adminResetMfa(u.id, reason);
      } catch (error) {
        if (error.detail?.code !== "reauth_required") throw error;
        const password = await passwordDialog();
        if (password === null) throw new Error("Operación cancelada.");
        await api.reauth(password);
        await api.adminResetMfa(u.id, reason);
      }
    }, "MFA restablecido.");
  }

  async function refresh() {
    const data = await api.adminUsers();
    registrationOpen = data.public_registration_enabled;
    renderRegistration();
    table.setRows(data.users);
  }

  clear(panel).append(registrationCard, h("section", { class: "card" }, h("h2", {}, "Crear usuario"), create), table.element);
  await refresh();
}

// Seguridad de cuentas (ADR-0056): cifras de IAM y política MFA. Solo recuentos, nunca secretos.
export async function iamPanel(panel) {
  const data = await api.adminIam(14);
  const stat = (label, value, hint) => h("div", { class: "stat" }, h("dt", {}, label), h("dd", {}, String(value)), hint ? h("small", {}, hint) : null);
  const u = data.users;
  const e = data.events;
  const toggle = h("button", { class: "button secondary", type: "button" }, data.mfa_required_all ? "Dejar de exigirlo a todos" : "Exigirlo a todos");
  toggle.addEventListener("click", async () => {
    const next = !data.mfa_required_all;
    const sure = await confirmDialog({
      title: next ? "¿Exigir MFA a todos?" : "¿Dejar de exigir MFA a todos?",
      message: next ? "Quien no lo tenga deberá activarlo en su próximo acceso." : "Los usuarios podrán entrar solo con contraseña si no lo han activado. Los administradores siguen necesitándolo.",
      confirmLabel: next ? "Exigir" : "Dejar de exigir",
      danger: !next,
    });
    if (!sure) return;
    try {
      try {
        await api.adminSetMfaPolicy(next);
      } catch (error) {
        if (error.detail?.code !== "reauth_required") throw error;
        const password = await passwordDialog();
        if (password === null) return;
        await api.reauth(password);
        await api.adminSetMfaPolicy(next);
      }
      toast(next ? "MFA obligatorio para todos." : "MFA ya no es obligatorio para usuarios.");
      await iamPanel(panel);
    } catch (error) {
      toast(error.message, { error: true });
    }
  });
  const policy = data.policy;
  clear(panel).append(
    h(
      "section",
      { class: "card" },
      h("h2", {}, "Cuentas y segundo factor"),
      h(
        "dl",
        { class: "stats" },
        stat("Usuarios", u.total, `${u.active} activos · ${u.blocked} bloqueados · ${u.pending} pendientes`),
        stat("Con MFA", u.with_mfa, `${data.without_mfa} sin MFA`),
        stat("Administradores protegidos", `${u.admins_with_mfa}/${u.admins}`, u.admins_with_mfa < u.admins ? "Hay administradores sin MFA" : "Todos con MFA"),
        stat("App autenticadora", data.totp_users),
        stat("Passkeys", data.passkeys),
        stat("Sesiones activas", data.active_sessions),
      ),
    ),
    h(
      "section",
      { class: "card" },
      h("h2", {}, `Eventos de seguridad (${data.days} días)`),
      h(
        "dl",
        { class: "stats" },
        stat("Accesos fallidos", e.failed_logins),
        stat("Bloqueos temporales", e.lockouts),
        stat("Segundo factor fallido", e.failed_mfa),
        stat("Dispositivos nuevos", e.new_devices),
        stat("Solicitudes de recuperación", e.recovery_requests),
        stat("Contraseñas restablecidas", e.password_resets),
        stat("Cambios de contraseña", e.password_changes),
        stat("Códigos de recuperación usados", e.recovery_codes_used),
        stat("Cambios de MFA", e.mfa_changes),
      ),
      h("p", { class: "hint" }, "El detalle de cada evento está en la pestaña Auditoría (filtra por auth., mfa., passkey. o admin.)."),
    ),
    h(
      "section",
      { class: "card" },
      h("h2", {}, "Política"),
      h(
        "dl",
        { class: "details" },
        h("dt", {}, "MFA para administradores"), h("dd", {}, policy.mfa_required_for_admins ? "Obligatorio" : "Desactivado (IAM_MFA_REQUIRED_FOR_ADMINS)"),
        h("dt", {}, "MFA para todos"), h("dd", {}, data.mfa_required_all ? "Obligatorio" : "Opcional"),
        h("dt", {}, "Cierre por inactividad"), h("dd", {}, `${Math.round(policy.session_idle_timeout_seconds / 3600)} h`),
        h("dt", {}, "Clave de los secretos TOTP"), h("dd", {}, policy.totp_key_source === "env" ? "Variable de entorno" : "Archivo junto a la base (inclúyelo en las copias)"),
        h("dt", {}, "Correo"), h("dd", {}, { disabled: "Desactivado: sin recuperación por correo", file: "A disco (desarrollo)", smtp: "SMTP" }[policy.mail_backend]),
        h("dt", {}, "Contraseñas filtradas (HIBP)"), h("dd", {}, policy.password_breach_check ? "Se comprueban" : "No se comprueban"),
        h("dt", {}, "Dominio de las passkeys"), h("dd", {}, policy.webauthn_rp_id),
      ),
      toggle,
    ),
  );
}

export async function auditPanel(panel) {
  const action = field({ id: "audit-filter", label: "Filtrar por acción (servidor)", type: "text", placeholder: "p. ej. auth.login", maxlength: "64" });
  const table = dataTable({
    caption: "Eventos recientes",
    initialSort: { key: "occurred_at", dir: -1 },
    filters: [{ key: "outcome", label: "Resultado", options: [["success", "Correcto"], ["failure", "Fallo"], ["denied", "Denegado"]] }],
    empty: { title: "Sin eventos", text: "No hay eventos que coincidan." },
    columns: [
      { key: "occurred_at", label: "Fecha", value: (e) => e.occurred_at, render: (e) => formatDate(e.occurred_at) },
      { key: "action", label: "Acción", className: "mono" },
      { key: "outcome", label: "Resultado", render: (e) => h("span", { class: `badge ${e.outcome === "success" ? "ok" : "bad"}` }, e.outcome) },
      { key: "target", label: "Objetivo", className: "mono", value: (e) => [e.target_type, e.target_id].filter(Boolean).join(":") },
      { key: "ip", label: "IP", className: "mono", value: (e) => e.ip ?? "" },
    ],
  });

  async function load() {
    const { events } = await api.adminAudit(action.input.value.trim());
    table.setRows(events);
  }
  const form = h(
    "form",
    { class: "inline-form", onsubmit: (event) => { event.preventDefault(); load().catch((error) => toast(error.message, { error: true })); } },
    action.element,
    h("button", { class: "button secondary", type: "submit" }, "Buscar"),
  );
  clear(panel).append(h("section", { class: "card" }, form), table.element);
  await load();
}

export async function usagePanel(panel) {
  const { usage, month_cost_usd: cost, inference = [], by_experience: byExperience = [] } = await api.adminUsage();
  const ms = (value) => (value === null || value === undefined ? "—" : `${Math.round(value)} ms`);
  const speed = dataTable({
    caption: "Rendimiento de inferencia (medias de los últimos días)",
    empty: { title: "Sin métricas todavía", text: "Se registran con las respuestas en streaming." },
    search: false,
    columns: [
      { key: "model", label: "Modelo", className: "mono" },
      { key: "requests", label: "Peticiones" },
      { key: "avg_ttft_ms", label: "Primer token", render: (r) => ms(r.avg_ttft_ms) },
      { key: "avg_load_ms", label: "Carga del modelo", render: (r) => ms(r.avg_load_ms) },
      { key: "avg_prompt_eval_ms", label: "Lectura del prompt", render: (r) => ms(r.avg_prompt_eval_ms) },
      { key: "avg_total_ms", label: "Total", render: (r) => ms(r.avg_total_ms) },
      { key: "avg_tokens_per_second", label: "Tokens/s", render: (r) => (r.avg_tokens_per_second ?? "—") },
      { key: "cold_loads", label: "Cargas en frío" },
    ],
    rows: inference,
  });
  const table = dataTable({
    caption: "Uso por modelo",
    empty: { title: "Sin uso registrado", text: "Aparecerá aquí cuando se use el modelo." },
    columns: [
      { key: "provider", label: "Proveedor" },
      { key: "model", label: "Modelo", className: "mono" },
      { key: "status", label: "Estado" },
      { key: "requests", label: "Peticiones" },
      { key: "input_tokens", label: "Tokens entrada" },
      { key: "output_tokens", label: "Tokens salida" },
      { key: "cost_usd", label: "Coste (USD)", className: "mono", render: (u) => Number(u.cost_usd).toFixed(4) },
    ],
    rows: usage,
  });
  // ADR-0029: desde qué experiencia y con qué agente se usa el modelo (sin contenido).
  const experiences = dataTable({
    caption: "Uso por experiencia y agente",
    empty: { title: "Sin uso atribuido", text: "Se registra desde Chat, la API, Writing, Data Lab y Conocimiento." },
    search: false,
    columns: [
      { key: "experience", label: "Experiencia" },
      { key: "agent", label: "Agente", render: (r) => r.agent || "—" },
      { key: "requests", label: "Peticiones" },
      { key: "errors", label: "Errores" },
      { key: "output_tokens", label: "Tokens salida" },
      { key: "avg_latency_ms", label: "Latencia media", render: (r) => ms(r.avg_latency_ms) },
    ],
    rows: byExperience,
  });
  clear(panel).append(h("section", { class: "card" }, h("h2", {}, "Coste del mes (USD)"), h("p", { class: "metric mono" }, Number(cost ?? 0).toFixed(4))), table.element, experiences.element, speed.element);
}

const CIRCUIT = { closed: "Normal", open: "En pausa", half_open: "Probando" };

// Instalar y desinstalar modelos de Ollama (ADR-0033). La descarga se sigue en directo y se puede
// cancelar; los modelos de la configuración no se pueden desinstalar desde aquí.
const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$/;
const PULL_STATUS = { "pulling manifest": "Consultando la biblioteca", "verifying sha256 digest": "Verificando", "writing manifest": "Guardando", success: "Instalado" };
let pulling = null; // { model, controller, onEnd } de la descarga en curso (sobrevive a cambiar de pestaña)

function installCard(onInstalled) {
  const { input, element } = field({ id: "model-pull-name", label: "Modelo de la biblioteca de Ollama", placeholder: "phi4-mini o qwen2.5:3b", autocomplete: "off", spellcheck: "false", hint: "Nombre exacto de ollama.com/library, con su etiqueta si no es la predeterminada. Ocupa varios GB en disco." });
  const install = h("button", { class: "button", type: "submit" }, "Instalar");
  const cancel = h("button", { class: "button secondary", type: "button", hidden: true, onclick: () => pulling?.controller.abort() }, "Cancelar descarga");
  const progress = h("progress", { max: "100", hidden: true, "aria-label": "Progreso de la descarga" });
  const status = h("p", { class: "hint", role: "status", "aria-live": "polite" });
  const gbText = (n) => `${(n / 1e9).toFixed(2)} GB`;

  function busy(on) {
    install.disabled = on;
    input.disabled = on;
    cancel.hidden = !on;
    progress.hidden = !on;
  }

  async function submit(event) {
    event.preventDefault();
    const model = input.value.trim();
    if (!MODEL_NAME.test(model)) return void (status.textContent = "Escribe un nombre válido, por ejemplo phi4-mini o qwen2.5:3b.");
    const ok = await confirmDialog({ title: `¿Instalar ${model}?`, message: "Se descarga en Ollama y ocupa varios GB de disco. Mientras dura, Ollama responde más despacio.", confirmLabel: "Instalar" });
    if (!ok) return;
    const controller = new AbortController();
    pulling = { model, controller, onEnd: null };
    busy(true);
    progress.removeAttribute("value");
    status.textContent = `Instalando ${model}...`;
    let failure = null;
    let finished = false;
    try {
      await pullModel(model, {
        signal: controller.signal,
        onEvent(item) {
          if (item.event === "progress") {
            if (item.total && item.completed != null) {
              progress.value = Math.round((item.completed / item.total) * 100);
              status.textContent = `Descargando ${model}: ${gbText(item.completed)} de ${gbText(item.total)}`;
            } else status.textContent = `${PULL_STATUS[item.status] ?? "Preparando"}...`;
          } else if (item.event === "done") finished = true;
          else if (item.event === "error") failure = item.message;
        },
      });
    } catch (error) {
      failure = error?.name === "AbortError" ? "Descarga cancelada. Si vuelves a instalarlo, Ollama aprovecha lo ya descargado." : error.message;
    } finally {
      const onEnd = pulling?.onEnd; // pestaña vuelta a abrir durante la descarga: se repinta
      pulling = null;
      busy(false);
      onEnd?.();
    }
    if (finished && !failure) {
      status.textContent = `${model} instalado.`;
      input.value = "";
      toast(`${model} instalado.`);
      onInstalled();
    } else status.textContent = failure ?? "La descarga terminó sin confirmar la instalación.";
  }

  if (pulling) {
    busy(true);
    status.textContent = `Instalando ${pulling.model}: la descarga sigue en curso.`;
    pulling.onEnd = onInstalled;
  }
  return h("form", { class: "card stack model-install", onsubmit: submit }, h("h2", {}, "Instalar un modelo"), element, h("div", { class: "actions" }, install, cancel), progress, status);
}

// Registro de modelos (APEX A3): uso medido sumado entre proveedores. La latencia es la media de
// las peticiones correctas, ponderada por cuántas hubo en cada proveedor.
function measured(usage) {
  if (!usage.length) return null;
  const sum = (key) => usage.reduce((total, u) => total + (u[key] ?? 0), 0);
  const ok = sum("ok");
  const errors = sum("errors");
  // Cada media pesa por las muestras que la forman, no por todas las correctas.
  const weighted = (key, samples) => {
    const rows = usage.filter((u) => typeof u[key] === "number" && u[samples] > 0);
    const n = rows.reduce((total, u) => total + u[samples], 0);
    return n ? rows.reduce((total, u) => total + u[key] * u[samples], 0) / n : null;
  };
  return {
    requests: sum("requests"),
    errorRate: ok + errors ? (errors * 100) / (ok + errors) : null,
    latency: weighted("avg_latency_ms", "latency_samples"),
    tokensPerSecond: weighted("avg_tokens_per_second", "tps_samples"),
    lastUsed: usage.map((u) => u.last_used_at).filter(Boolean).sort().at(-1) ?? null,
  };
}
const CAPABILITY = { completion: "Texto", tools: "Herramientas", vision: "Imágenes", embedding: "Embeddings", insert: "Completar código", thinking: "Razonamiento" };
const REGISTRY_DAYS = 7;

export async function modelsPanel(panel) {
  const [{ routes }, registry] = await Promise.all([api.adminModels(), api.adminModelRegistry(REGISTRY_DAYS)]);
  const protectedModels = new Set(routes.map((r) => (r.model.includes(":") ? r.model : `${r.model}:latest`)));
  const remove = async (m) => {
    const ok = await confirmDialog({ title: `¿Desinstalar ${m.name}?`, message: "Se borra de Ollama y deja de estar disponible en el chat. Para usarlo de nuevo habrá que volver a descargarlo.", confirmLabel: "Desinstalar", danger: true });
    if (!ok) return;
    try {
      await api.adminDeleteModel(m.name);
      toast(`${m.name} desinstalado.`);
      await modelsPanel(panel);
    } catch (error) {
      toast(error.message, { error: true });
    }
  };
  const gb = (bytes) => (typeof bytes === "number" ? `${(bytes / 1e9).toFixed(1)} GB` : "—");
  const status = dataTable({
    caption: "Rutas del gateway",
    empty: { title: "Sin rutas", text: "El gateway no está configurado." },
    search: false,
    columns: [
      { key: "provider", label: "Proveedor" },
      { key: "model", label: "Modelo", className: "mono" },
      { key: "cloud", label: "Ubicación", value: (r) => (r.cloud ? "Nube" : "Local") },
      { key: "healthy", label: "Estado", render: (r) => h("span", { class: `badge ${r.healthy ? "ok" : "bad"}` }, r.healthy ? "Disponible" : "No disponible") },
      { key: "model_installed", label: "Modelo instalado", value: (r) => (r.model_installed === null ? "—" : r.model_installed ? "Sí" : "No") },
      { key: "circuit", label: "Cortacircuitos", value: (r) => CIRCUIT[r.circuit] ?? r.circuit },
      { key: "consecutive_failures", label: "Fallos seguidos" },
    ],
    rows: routes,
  });
  const rows = registry.models
    .filter((m) => m.installed !== false || m.configured || m.usage.length)
    .map((m) => ({ ...m, measured: measured(m.usage) }));
  const ms = (value) => (typeof value === "number" ? `${(value / 1000).toFixed(1)} s` : "—");
  const installed = dataTable({
    caption: `Registro de modelos (uso de los últimos ${registry.days} días)`,
    empty: { title: "Sin datos", text: "Ollama no responde o no hay modelos instalados." },
    search: false,
    columns: [
      { key: "name", label: "Modelo", render: (m) => h("div", {}, h("span", { class: "mono" }, m.name), m.loaded ? h("div", { class: "hint" }, "En memoria") : null, m.installed === false ? h("div", { class: "hint" }, m.configured ? "Configurado, no instalado" : "Ya no está instalado") : null) },
      { key: "parameter_size", label: "Parámetros", value: (m) => [m.parameter_size, typeof m.size_bytes === "number" ? gb(m.size_bytes) : null].filter(Boolean).join(", ") || "—" },
      { key: "context_length", label: "Contexto (tokens)", value: (m) => (typeof m.context_length === "number" ? m.context_length.toLocaleString("es-ES") : "—") },
      { key: "capabilities", label: "Capacidades", value: (m) => (m.capabilities ? m.capabilities.map((c) => CAPABILITY[c] ?? c).join(", ") : "—") },
      { key: "requests", label: "Peticiones", value: (m) => m.measured?.requests ?? 0, render: (m) => h("div", {}, String(m.measured?.requests ?? 0), h("div", { class: "hint" }, m.measured?.lastUsed ? `Último uso: ${formatDate(m.measured.lastUsed)}` : "Sin uso")) },
      { key: "error_rate", label: "Fallos", value: (m) => (typeof m.measured?.errorRate === "number" ? `${m.measured.errorRate.toFixed(1)} %` : "—") },
      { key: "latency", label: "Respuesta media", value: (m) => ms(m.measured?.latency) },
      { key: "tps", label: "Tokens/s", value: (m) => (typeof m.measured?.tokensPerSecond === "number" ? m.measured.tokensPerSecond.toFixed(1) : "—") },
      { key: "actions", label: "Acciones", sortable: false, search: false, render: (m) => (m.installed !== true ? h("span", { class: "hint" }, "—") : protectedModels.has(m.name) ? h("span", { class: "hint" }, "En uso por la configuración") : h("button", { class: "button danger small", type: "button", "aria-label": `Desinstalar ${m.name}`, onclick: () => remove(m) }, "Desinstalar")) },
    ],
    rows,
  });
  const note = h("p", { class: "hint" }, "Contexto y capacidades los declara Ollama para cada modelo; peticiones, fallos y tiempos se miden al usarlo en NEXARO. «—» significa que no se sabe. Los rechazos por política o presupuesto no cuentan como fallos.");
  clear(panel).append(installCard(() => modelsPanel(panel)), status.element, installed.element, note);
}

// Panel de operaciones (OPERATIONS.md): estado real de cada componente; "—" si un dato no existe.
const opsStat = (label, value, hint) => h("div", { class: "stat" }, h("dt", {}, label), h("dd", {}, value ?? "—"), hint ? h("small", {}, hint) : null);
const opsBadge = (good, text, warn = false) => h("span", { class: `badge ${good ? "ok" : warn ? "warn" : "bad"}` }, text);
const bytes = (n) => (typeof n === "number" ? (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${(n / 1e6).toFixed(1)} MB`) : "—");
const BACKUP = { ok: [true, "Al día"], stale: [false, "Antigua", true], failed: [false, "Falló"], never: [false, "Ninguna", true], not_configured: [false, "Sin configurar", true], unreadable: [false, "Ilegible"] };

// Integración con Python Learning Dashboard (ADR-0054, ADR-0055): Milo atiende a sus alumnos.
// Todo es agregado: NEXARO no guarda las conversaciones de PLD (store=false).
const PLD_DAYS = 7;
const PLD_CONNECTION = {
  ok: [true, "Funciona", "La última petición se respondió bien."],
  failing: [false, "Con fallos", "La última petición falló: mira los motivos y Operaciones."],
  idle: [false, "Sin uso", "Hay clave, pero PLD no ha llamado en el periodo.", true],
  no_key: [false, "Sin clave", "Crea una clave de PLD en Developer.", true],
};
const KEY_STATUS = { active: ["ok", "Activa"], revoked: ["bad", "Revocada"], expired: ["warn", "Caducada"] };

export async function integrationsPanel(panel) {
  const data = await api.adminPldIntegration(PLD_DAYS);
  const t = data.totals;
  const ms = (value) => (value === null || value === undefined ? "—" : `${Math.round(value)} ms`);
  const [good, label, hint, warn] = PLD_CONNECTION[data.connection] ?? [false, data.connection, ""];
  const toggle = h(
    "button",
    {
      class: data.enabled ? "button secondary" : "button",
      type: "button",
      onclick: async () => {
        const next = !data.enabled;
        if (!next) {
          const ok = await confirmDialog({ title: "¿Desactivar la integración?", message: "Los alumnos de Python Learning Dashboard verán que Milo no está disponible hasta que la vuelvas a activar. El resto de PLD sigue funcionando.", confirmLabel: "Desactivar", danger: true });
          if (!ok) return;
        }
        toggle.disabled = true;
        try {
          await api.adminSetPldIntegration(next);
          toast(next ? "Integración con PLD activada." : "Integración con PLD desactivada.");
          await integrationsPanel(panel);
        } catch (error) {
          toggle.disabled = false;
          toast(error.message, { error: true });
        }
      },
    },
    data.enabled ? "Desactivar integración" : "Activar integración",
  );
  const summary = h(
    "section",
    { class: "card" },
    h("div", { class: "switch-row" }, h("div", {}, h("h2", {}, data.name), h("p", {}, "Milo, el tutor de sus alumnos, usa el agente milo (y developer para revisar código) con el NEXARO Router. NEXARO no guarda sus conversaciones.")), toggle),
    h(
      "dl",
      { class: "stats" },
      opsStat("Estado", opsBadge(data.enabled && good, data.enabled ? label : "Desactivada", data.enabled && warn), data.enabled ? hint : "Los alumnos ven que Milo no está disponible."),
      opsStat(`Peticiones (${data.days} d)`, String(t.requests), `${t.ok} correctas · ${t.errors} fallos · ${t.denied} rechazadas`),
      opsStat("Tasa de error", t.error_rate === null ? "—" : `${t.error_rate} %`, "Fallos del modelo"),
      opsStat("Latencia media", ms(t.avg_latency_ms), t.max_latency_ms === null ? null : `Máxima: ${ms(t.max_latency_ms)}`),
      opsStat("Tokens", String((t.input_tokens ?? 0) + (t.output_tokens ?? 0)), `${t.input_tokens} entrada · ${t.output_tokens} salida`),
      opsStat("Bloqueos SENTINEL", String(t.prompts_blocked), "Posible inyección"),
    ),
    h("p", { class: "hint" }, t.last_ok_at ? `Última respuesta correcta: ${formatDate(t.last_ok_at)}.` : "Aún no hay respuestas correctas en el periodo.", t.last_error_at ? ` Último fallo: ${formatDate(t.last_error_at)}.` : ""),
  );
  const keys = dataTable({
    caption: "Claves de API de PLD",
    empty: { title: "Ninguna clave de PLD", text: "Créala en Developer, solo con chat:write, y marca «Python Learning Dashboard»." },
    search: false,
    columns: [
      { key: "name", label: "Nombre" },
      { key: "prefix", label: "Prefijo", className: "mono" },
      { key: "organization", label: "Organización" },
      { key: "status", label: "Estado", render: (k) => { const [tone, text] = KEY_STATUS[k.status] ?? ["warn", k.status]; return h("span", { class: `badge ${tone}` }, text); } },
      { key: "last_used_at", label: "Último uso", render: (k) => (k.last_used_at ? formatDate(k.last_used_at) : "—") },
      { key: "expires_at", label: "Caduca", render: (k) => (k.expires_at ? formatDate(k.expires_at) : "Nunca") },
    ],
    rows: data.keys,
  });
  const models = dataTable({
    caption: `Modelos usados por PLD (${data.days} días)`,
    empty: { title: "Sin uso en el periodo", text: "Aparecerá cuando los alumnos pregunten a Milo." },
    search: false,
    columns: [
      { key: "model", label: "Modelo", className: "mono" },
      { key: "requests", label: "Peticiones" },
      { key: "ok", label: "Correctas" },
      { key: "failures", label: "Fallos y rechazos" },
      { key: "avg_latency_ms", label: "Latencia media", render: (r) => ms(r.avg_latency_ms) },
      { key: "tokens", label: "Tokens" },
    ],
    rows: data.models,
  });
  const failures = dataTable({
    caption: "Fallos y respaldos por motivo",
    empty: { title: "Sin fallos en el periodo", text: "Cada modelo que falla antes de que responda el de respaldo aparece aquí." },
    search: false,
    columns: [
      { key: "kind", label: "Motivo", className: "mono" },
      { key: "status", label: "Tipo", render: (r) => (r.status === "denied" ? "Rechazada (pausa o política)" : "Fallo del modelo") },
      { key: "count", label: "Veces" },
    ],
    rows: data.failures,
  });
  const daily = dataTable({
    caption: "Peticiones por día",
    empty: { title: "Sin peticiones", text: "No hay uso de PLD en el periodo." },
    search: false,
    columns: [
      { key: "day", label: "Día", className: "mono" },
      { key: "requests", label: "Peticiones" },
      { key: "failures", label: "Fallos y rechazos" },
    ],
    rows: data.daily,
  });
  clear(panel).append(summary, keys.element, models.element, failures.element, daily.element);
}

export async function opsPanel(panel) {
  const s = await api.adminStatus();
  const { cpu, memory, disk } = s.system;
  const backup = BACKUP[s.backups.status] ?? [false, s.backups.status];
  const lat = s.requests.latency_ms;
  const summary = h(
    "section",
    { class: "card" },
    h("h2", {}, "Estado de los servicios"),
    h(
      "dl",
      { class: "stats" },
      opsStat("Backend", opsBadge(true, "En marcha"), `Activo ${Math.round(s.requests.uptime_seconds / 60)} min`),
      opsStat("Ollama", opsBadge(s.ollama.status === "ok", s.ollama.status === "ok" ? "Conectado" : "Sin conexión"), s.ollama.model),
      opsStat("Modelo", opsBadge(s.ollama.model_ready === true, s.ollama.model_ready === false ? "No instalado" : s.ollama.model_ready ? "Listo" : "Desconocido", s.ollama.model_ready === null)),
      opsStat("Base de datos", opsBadge(s.database.status === "ok", s.database.status === "ok" ? "Íntegra" : s.database.status), `Esquema v${s.database.schema_version ?? "?"}, ${bytes(s.database.size_bytes)}`),
      opsStat("Agentes", String(s.agents.length), s.agents.map((a) => a.id).join(", ")),
      opsStat("Copia de seguridad", opsBadge(backup[0], backup[1], backup[2]), s.backups.finished_at ? `${formatDate(s.backups.finished_at)} (hace ${s.backups.age_hours ?? "?"} h)` : "Programa scripts/backup_nexaro.ps1"),
    ),
  );
  const resources = h(
    "section",
    { class: "card" },
    h("h2", {}, "Recursos y peticiones"),
    h(
      "dl",
      { class: "stats" },
      opsStat("CPU (carga 1 min)", cpu.load_1m === null ? "—" : String(cpu.load_1m), cpu.cpu_quota ? `Límite: ${cpu.cpu_quota} CPU` : `${cpu.cpus_visible ?? "?"} CPU visibles`),
      opsStat("Memoria del backend", memory.percent === null ? bytes(memory.process_rss_bytes) : `${memory.percent} %`, memory.container_limit_bytes ? `de ${bytes(memory.container_limit_bytes)}` : null),
      opsStat("Disco de datos", disk.percent_used === null ? "—" : `${disk.percent_used} %`, `Libre: ${bytes(disk.free_bytes)}`),
      opsStat("Peticiones", String(s.requests.requests_total), `5xx: ${s.requests.requests_by_class["5xx"]}, 4xx: ${s.requests.requests_by_class["4xx"]}`),
      opsStat("Latencia API p50 / p95", lat.p50 === null ? "—" : `${lat.p50} / ${lat.p95} ms`, `${lat.samples} muestras`),
      s.generations ? opsStat("Generaciones en curso", `${s.generations.active} de ${s.generations.limit}`, `Por encima, el modelo responde «ocupado». Máximo por usuario: ${s.generations.per_user_limit}`) : null,
    ),
  );
  const LOADED_EMPTY = {
    ok: { title: "Ningún modelo cargado", text: "Ollama carga un modelo al usarlo y lo descarga tras un rato sin uso." },
    unreachable: { title: "Ollama no responde", text: "No se puede saber qué modelos hay en memoria." },
    unsupported: { title: "No disponible", text: "El proveedor configurado no informa de los modelos en memoria." },
  };
  const loaded = dataTable({
    caption: "Modelos en memoria ahora",
    empty: LOADED_EMPTY[s.ollama.loaded?.status] ?? LOADED_EMPTY.unsupported,
    search: false,
    columns: [
      { key: "name", label: "Modelo", className: "mono" },
      { key: "size_bytes", label: "Memoria", value: (m) => bytes(m.size_bytes) },
      { key: "vram_bytes", label: "En GPU", value: (m) => (typeof m.vram_bytes !== "number" ? "—" : m.vram_bytes > 0 ? bytes(m.vram_bytes) : "No (CPU)") },
      { key: "expires_at", label: "Se descarga", value: (m) => (m.expires_at ? formatDate(m.expires_at) : "—") },
    ],
    rows: s.ollama.loaded?.models ?? [],
  });
  const generation = dataTable({
    caption: "Generación (últimas 24 h)",
    empty: { title: "Sin generaciones", text: "Aparecerán cuando se use el modelo." },
    search: false,
    columns: [
      { key: "model", label: "Modelo", className: "mono" },
      { key: "requests", label: "Peticiones" },
      { key: "avg_ttft_ms", label: "Primer token (ms)", value: (r) => r.avg_ttft_ms ?? "—" },
      { key: "avg_total_ms", label: "Total (ms)", value: (r) => r.avg_total_ms ?? "—" },
      { key: "avg_tokens_per_second", label: "Tokens/s", value: (r) => r.avg_tokens_per_second ?? "—" },
    ],
    rows: s.generation_last_24h,
  });
  const errors = dataTable({
    caption: "Errores recientes del servidor (5xx)",
    empty: { title: "Sin errores", text: "No ha habido errores 5xx desde el último arranque." },
    search: false,
    columns: [
      { key: "ts", label: "Hora", value: (e) => formatDate(e.ts) },
      { key: "method", label: "Método" },
      { key: "path", label: "Ruta", className: "mono" },
      { key: "status", label: "Estado" },
      { key: "request_id", label: "ID de petición", className: "mono" },
    ],
    rows: s.requests.recent_errors,
  });
  const refresh = h("button", { class: "button secondary small", type: "button", onclick: () => opsPanel(panel).catch((e) => toast(e.message, { error: true })) }, "Actualizar");
  clear(panel).append(h("div", { class: "stack" }, refresh, summary, resources, loaded.element, generation.element, errors.element));
}
