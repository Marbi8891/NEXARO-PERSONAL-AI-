// NEXARO Control Center (ADR-0052): una sola vista de administración con navegación interna.
// Sustituye a #/admin y #/security, que redirigen aquí. Ocultar botones no protege nada: cada
// endpoint /api/control/* exige rol de administrador y las acciones de sistema, además, Origin,
// confirmación escrita y el controller (el único componente con acceso a Docker).
import { api } from "../api.js";
import { lineChart } from "../components/chart.js";
import { confirmDialog, promptDialog } from "../components/dialog.js";
import { field } from "../components/form.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { dataTable } from "../components/table.js";
import { toast } from "../components/toast.js";
import { navigate } from "../router.js";
import { clear, formatDate, h } from "../dom.js";
import { auditPanel, iamPanel, integrationsPanel, modelsPanel, opsPanel, usagePanel, usersPanel } from "./admin.js";
import { securityPanel } from "./security.js";

// [id, etiqueta, render, ¿se refresca solo?]. Las secciones con formularios no se refrescan solas
// para no borrar lo que se está escribiendo.
const GROUPS = [
  ["Estado", [
    ["resumen", "Resumen", overviewSection, true],
    ["alertas", "Alertas", alertsSection, true],
    ["infraestructura", "Infraestructura", infraSection, true],
    ["rendimiento", "Rendimiento", performanceSection, true],
    ["logs", "Logs", logsSection, false],
  ]],
  ["Plataforma", [
    ["ia", "IA y modelos", aiSection, false],
    ["agentes", "Agentes", agentsSection, true],
    ["backups", "Backups", backupsSection, false],
    ["sistema", "Sistema", systemSection, true],
    ["red", "Red privada", networkSection, true],
  ]],
  ["Gobierno", [
    ["seguridad", "Seguridad", securitySection, false],
    ["usuarios", "Usuarios", usersPanel, false],
    // NEXARO IAM (ADR-0056): MFA, sesiones y política de cuentas.
    ["cuentas", "Seguridad de cuentas", iamPanel, false],
    ["auditoria", "Auditoría", auditPanel, false],
  ]],
];
const SECTIONS = new Map(GROUPS.flatMap(([, items]) => items.map((item) => [item[0], item])));
const REFRESH = [["0", "Sin actualizar"], ["15", "Cada 15 s"], ["30", "Cada 30 s"], ["60", "Cada minuto"]];
const REFRESH_KEY = "nexaro_control_refresh";

// Estado de la interfaz que sobrevive a los refrescos (no a recargar la página).
const ui = { range: "1h", alertFilter: "active", logs: { source: "backend", level: "", q: "", request_id: "", since: "", limit: "200" }, aiTab: "estado", netTab: "resumen" };

function storedRefresh() {
  try {
    return localStorage.getItem(REFRESH_KEY) ?? "30";
  } catch {
    return "30";
  }
}

export function controlView({ container, shell, params }) {
  const id = params[0] ?? "resumen";
  if (!SECTIONS.has(id)) {
    navigate("/control");
    return undefined;
  }
  const [, label, render, live] = SECTIONS.get(id);
  shell.setTitle("Control Center");

  const nav = h("nav", { class: "control-nav", "aria-label": "Secciones del Control Center" },
    GROUPS.map(([group, items]) => h("div", { class: "control-nav-group" },
      h("p", { class: "control-nav-title" }, group),
      items.map(([key, text]) => h("a", { href: `#/control/${key}`, class: "control-nav-link", "aria-current": key === id ? "page" : null }, text)),
    )),
  );
  const panel = h("div", { id: "admin-panel", class: "control-panel stack" });
  const updated = h("span", { class: "hint", role: "status", "aria-live": "polite" });
  const refresh = field({ id: "control-refresh", label: "Actualización automática", options: REFRESH, value: storedRefresh() });
  const reload = h("button", { class: "button secondary small", type: "button", onclick: () => load(true) }, "Actualizar");

  let busy = false;
  let timer = null;
  async function load(manual = false) {
    if (busy) return;
    busy = true;
    if (manual || !panel.childElementCount) clear(panel).append(loadingState());
    try {
      await render(panel, { reload: () => load(true) });
      updated.textContent = `Actualizado a las ${new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
    } catch (error) {
      clear(panel).append(errorState(error.message, { onRetry: () => load(true) }));
    } finally {
      busy = false;
    }
  }
  function schedule() {
    clearInterval(timer);
    timer = null;
    const seconds = Number(refresh.input.value);
    try {
      localStorage.setItem(REFRESH_KEY, String(seconds));
    } catch {
      // sin almacenamiento: la preferencia dura lo que la página
    }
    if (!live || !seconds) return;
    timer = setInterval(() => {
      // No se repinta con la pestaña oculta, con un diálogo abierto o mientras se escribe en el panel.
      if (document.visibilityState === "hidden" || document.querySelector("dialog[open]")) return;
      if (panel.contains(document.activeElement) && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
      load();
    }, seconds * 1000);
  }
  refresh.input.addEventListener("change", schedule);

  container.append(h("div", { class: "page-body control" },
    nav,
    h("div", { class: "control-main stack" },
      h("div", { class: "control-bar" }, h("h2", { class: "control-title" }, label), h("div", { class: "control-bar-actions" }, updated, live ? refresh.element : null, reload)),
      panel,
    ),
  ));
  schedule();
  load();
  return () => clearInterval(timer);
}

// --- Utilidades de presentación --------------------------------------------------------------

const TONE = { ok: "ok", degraded: "warn", warning: "warn", down: "bad", critical: "bad", disabled: "", unknown: "warn", info: "" };
const SERVICE_TEXT = { ok: "Operativo", degraded: "Degradado", down: "Caído", disabled: "Desactivado", unknown: "Desconocido" };
const GLOBAL_TEXT = { ok: "Todo operativo", degraded: "Funcionamiento degradado", warning: "Hay avisos activos", critical: "Situación crítica" };
const SEVERITY_TEXT = { info: "INFO", warning: "WARNING", critical: "CRITICAL" };
const ALERT_STATUS = { open: "Abierta", acknowledged: "Reconocida", resolved: "Resuelta" };

const badge = (tone, text) => h("span", { class: `badge ${tone ?? ""}` }, text);
const stat = (label, value, hint) => h("div", { class: "stat" }, h("dt", {}, label), h("dd", {}, value ?? "—"), hint ? h("small", {}, hint) : null);
const pct = (value) => (typeof value === "number" ? `${value.toFixed(1)} %` : "—");
const bytes = (n) => (typeof n !== "number" ? "—" : n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${(n / 1e6).toFixed(1)} MB`);
const ms = (n) => (typeof n === "number" ? `${Math.round(n)} ms` : "—");
const epoch = (seconds) => (typeof seconds === "number" ? formatDate(new Date(seconds * 1000).toISOString()) : "—");
const card = (title, ...children) => h("section", { class: "card" }, title ? h("h2", {}, title) : null, ...children);

function serviceBadge(status) {
  return badge(TONE[status], SERVICE_TEXT[status] ?? status);
}

// --- Resumen ---------------------------------------------------------------------------------

async function overviewSection(panel, { reload }) {
  const data = await api.controlOverview();
  const { resources: r, api: a, ai } = data;
  const services = h("ul", { class: "service-grid", role: "list" }, data.services.map((s) =>
    h("li", { class: `service-tile ${TONE[s.status] ?? ""}` },
      h("div", { class: "service-head" }, h("strong", {}, s.label), serviceBadge(s.status)),
      h("p", { class: "hint" }, s.detail || "Sin detalle"),
      typeof s.response_ms === "number" ? h("small", { class: "mono" }, `${Math.round(s.response_ms)} ms`) : null,
    )));
  const counts = a.log_counts_1h;
  const sampling = data.monitor.interval_seconds
    ? data.monitor.last_tick ? `Muestreo cada ${data.monitor.interval_seconds} s; última muestra ${epoch(data.monitor.last_tick.ts)}.` : `Muestreo cada ${data.monitor.interval_seconds} s; aún sin muestras.`
    : "Muestreo desactivado (CONTROL_SAMPLE_SECONDS=0): sin históricos ni alertas automáticas.";
  clear(panel).append(
    h("section", { class: `control-status ${TONE[data.status]}`, role: "status" },
      h("strong", {}, GLOBAL_TEXT[data.status] ?? data.status),
      h("span", {}, `${data.alerts.count} alertas activas. ${sampling}`),
    ),
    card("Servicios", services),
    card("Recursos del backend",
      h("dl", { class: "stats" },
        stat("CPU", pct(r.cpu_percent), r.load_1m === null ? null : `Carga 1 min: ${r.load_1m}`),
        stat("Memoria", pct(r.memory.percent), r.memory.container_limit_bytes ? `de ${bytes(r.memory.container_limit_bytes)}` : `Proceso: ${bytes(r.memory.process_rss_bytes)}`),
        stat("Disco de datos", pct(r.disk.percent_used), `Libre: ${bytes(r.disk.free_bytes)}`),
        stat("Temperatura", "No disponible", "El sistema no expone sensores al contenedor"),
      ),
    ),
    card("API y registros",
      h("dl", { class: "stats" },
        stat("Latencia p50 / p95", a.latency_ms.p50 === null ? "—" : `${a.latency_ms.p50} / ${a.latency_ms.p95} ms`, `${a.latency_ms.samples} muestras`),
        stat("Peticiones", String(a.requests_total), `5xx: ${a.requests_by_class["5xx"]}, 4xx: ${a.requests_by_class["4xx"]}`),
        stat("Activo desde hace", `${Math.round(a.uptime_seconds / 60)} min`),
        stat("Registros en 1 h", counts ? `${counts.ERROR + counts.CRITICAL} errores` : "—", counts ? `${counts.WARNING} avisos` : null),
      ),
    ),
    card("IA",
      h("dl", { class: "stats" },
        stat("Modelo activo", h("span", { class: "mono" }, ai.model)),
        stat("Generaciones en curso", ai.generations ? `${ai.generations.active} de ${ai.generations.limit}` : "—"),
        stat("Agentes", String(ai.agents)),
      ),
    ),
    alertList(data.alerts.active, reload, "Alertas activas"),
    dataTable({
      caption: "Últimas operaciones administrativas",
      rows: data.operations,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin operaciones recientes" },
      columns: [
        { key: "occurred_at", label: "Fecha", value: (e) => formatDate(e.occurred_at) },
        { key: "action", label: "Acción", className: "mono" },
        { key: "outcome", label: "Resultado", render: (e) => badge(e.outcome === "success" ? "ok" : "bad", e.outcome === "success" ? "Correcto" : "Fallo") },
        { key: "target_id", label: "Objetivo", className: "mono", value: (e) => e.target_id ?? "—" },
      ],
    }).element,
  );
}

// --- Alertas ---------------------------------------------------------------------------------

function alertList(rows, reload, caption) {
  const acknowledge = async (alert) => {
    try {
      await api.controlAcknowledge(alert.id);
      toast("Alerta reconocida.");
      reload();
    } catch (error) {
      toast(error.message, { error: true });
    }
  };
  return dataTable({
    caption,
    rows,
    toolbar: false,
    pageSize: 50,
    empty: { title: "Sin alertas", text: "Ninguna regla supera su umbral." },
    columns: [
      { key: "severity", label: "Nivel", render: (r) => badge(TONE[r.severity], SEVERITY_TEXT[r.severity] ?? r.severity) },
      { key: "message", label: "Alerta", render: (r) => h("div", {}, r.message, h("div", { class: "hint mono" }, `${r.rule}${r.target ? ` (${r.target})` : ""}`)) },
      { key: "occurrences", label: "Veces" },
      { key: "last_seen", label: "Última vez", value: (r) => epoch(r.last_seen) },
      { key: "status", label: "Estado", render: (r) => h("div", {}, ALERT_STATUS[r.status] ?? r.status, r.acknowledged_by ? h("div", { class: "hint" }, `por ${r.acknowledged_by}`) : null) },
      {
        key: "actions",
        label: "Acciones",
        sortable: false,
        toolbar: false,
    pageSize: 50,
        render: (r) => (r.status === "open" ? h("button", { class: "button secondary small", type: "button", onclick: () => acknowledge(r) }, "Reconocer") : null),
      },
    ],
  }).element;
}

async function alertsSection(panel, { reload }) {
  const filter = field({ id: "alert-filter", label: "Mostrar", options: [["active", "Activas"], ["resolved", "Resueltas"], ["all", "Todas"]], value: ui.alertFilter });
  filter.input.addEventListener("change", () => {
    ui.alertFilter = filter.input.value;
    reload();
  });
  const { alerts } = await api.controlAlerts(ui.alertFilter);
  clear(panel).append(
    card(null, h("div", { class: "section-heading" }, h("p", { class: "hint" }, "Una alerta por regla y objetivo: si persiste, sube el contador en lugar de repetirse. Reconocerla no la cierra; se resuelve sola cuando el valor vuelve por debajo del umbral."), filter.element)),
    alertList(alerts, reload, ui.alertFilter === "active" ? "Alertas activas" : "Historial de alertas"),
  );
}

// --- Infraestructura -------------------------------------------------------------------------

async function infraSection(panel) {
  const [{ services }, system] = await Promise.all([api.controlServices(), api.controlSystem().catch(() => null)]);
  const events = h("div");
  const showEvents = async (service) => {
    clear(events).append(loadingState(`Historial de ${service.label}...`));
    try {
      const { events: rows } = await api.controlServiceEvents(service.name);
      clear(events).append(dataTable({
        caption: `Cambios de estado de ${service.label}`,
        rows,
        toolbar: false,
    pageSize: 50,
        empty: { title: "Sin cambios registrados", text: "Se registran al muestrear (CONTROL_SAMPLE_SECONDS)." },
        columns: [
          { key: "ts", label: "Fecha", value: (e) => epoch(e.ts) },
          { key: "previous", label: "Antes", render: (e) => (e.previous ? serviceBadge(e.previous) : "—") },
          { key: "status", label: "Después", render: (e) => serviceBadge(e.status) },
          { key: "detail", label: "Detalle", value: (e) => e.detail ?? "—" },
        ],
      }).element);
    } catch (error) {
      clear(events).append(errorState(error.message));
    }
  };
  const table = dataTable({
    caption: "Servicios y dependencias",
    rows: services,
    toolbar: false,
    pageSize: 50,
    columns: [
      { key: "label", label: "Servicio", render: (s) => h("div", {}, s.label, h("div", { class: "hint mono" }, s.name)) },
      { key: "status", label: "Estado", render: (s) => serviceBadge(s.status) },
      { key: "detail", label: "Detalle", value: (s) => s.detail || "—" },
      { key: "response_ms", label: "Respuesta", value: (s) => ms(s.response_ms) },
      { key: "depends_on", label: "Depende de", value: (s) => (s.depends_on?.length ? s.depends_on.join(", ") : "—") },
      { key: "last_error", label: "Último fallo", value: (s) => (s.last_error ? `${epoch(s.last_error.ts)}: ${s.last_error.detail ?? s.last_error.status}` : "—") },
      { key: "actions", label: "Historial", sortable: false, search: false, render: (s) => h("button", { class: "button secondary small", type: "button", "aria-label": `Historial de ${s.label}`, onclick: () => showEvents(s) }, "Ver") },
    ],
  });
  const containers = h("div");
  if (system?.configured && system.status) {
    try {
      const { stats } = await api.controlSystemStats();
      containers.append(dataTable({
        caption: "Contenedores en marcha (datos de Docker)",
        rows: stats,
        toolbar: false,
    pageSize: 50,
        empty: { title: "Sin datos", text: "Docker no devolvió estadísticas." },
        columns: [
          { key: "name", label: "Contenedor", className: "mono" },
          { key: "cpu_percent", label: "CPU", value: (c) => pct(c.cpu_percent) },
          { key: "memory_bytes", label: "Memoria", value: (c) => (typeof c.memory_bytes === "number" ? `${bytes(c.memory_bytes)}${c.memory_limit_bytes ? ` de ${bytes(c.memory_limit_bytes)}` : ""}` : "—") },
        ],
      }).element);
    } catch (error) {
      containers.append(errorState(error.message));
    }
  } else {
    containers.append(card("Contenedores", emptyState({ title: "Sin datos de Docker", text: "El controller no está activo. Con el perfil `control` se ven aquí CPU y memoria de cada contenedor." })));
  }
  const ops = h("div");
  clear(panel).append(table.element, events, containers, ops);
  await opsPanel(ops);
}

// --- Rendimiento -----------------------------------------------------------------------------

const CHARTS = [
  ["cpu_percent", "CPU del backend", "%", 100],
  ["memory_percent", "Memoria del backend", "%", 100],
  ["disk_percent", "Disco de datos", "%", 100],
  ["latency_p95_ms", "Latencia API p95", "ms", null],
  ["requests_per_min", "Peticiones por minuto", "pet/min", null],
  ["error_rate_5xx", "Errores 5xx", "%", null],
  ["generations_active", "Generaciones en curso", "", null],
];

async function performanceSection(panel, { reload }) {
  const range = field({ id: "metrics-range", label: "Periodo", options: [["1h", "1 hora"], ["6h", "6 horas"], ["24h", "24 horas"], ["7d", "7 días"]], value: ui.range });
  range.input.addEventListener("change", () => {
    ui.range = range.input.value;
    reload();
  });
  const data = await api.controlMetrics(ui.range);
  const gap = Math.max(120, (data.interval_seconds || 60) * 3);
  const long = ui.range === "7d" || ui.range === "24h";
  const formatTime = long ? (ts) => formatDate(new Date(ts * 1000).toISOString()).slice(5) : undefined;
  const charts = data.points.length
    ? h("div", { class: "chart-grid" }, CHARTS.map(([key, label, unit, max]) =>
        lineChart({ points: data.points, valueKey: key, label, unit, maxValue: max, thresholds: data.thresholds[key] ?? null, gapSeconds: gap, formatTime, formatValue: (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1)) })))
    : emptyState({ title: "Sin muestras en el periodo", text: data.interval_seconds ? "El backend guarda una muestra cada intervalo; aparecerán en breve." : "El muestreo está desactivado (CONTROL_SAMPLE_SECONDS=0)." });
  clear(panel).append(
    card(null, h("div", { class: "section-heading" }, h("p", { class: "hint" }, "Medido en el backend: cgroup del contenedor para CPU y memoria, disco del volumen de datos y peticiones a la API. Las líneas discontinuas son los umbrales."), range.element)),
    charts,
    thresholdsCard(data.thresholds, reload),
  );
}

function thresholdsCard(thresholds, reload) {
  const rows = Object.values(thresholds).map((t) => {
    const warning = h("input", { type: "number", min: "0", step: "any", value: String(t.warning), "aria-label": `${t.label}: umbral de aviso`, class: "input-narrow" });
    const critical = h("input", { type: "number", min: "0", step: "any", value: String(t.critical), "aria-label": `${t.label}: umbral crítico`, class: "input-narrow" });
    const save = async (w, c) => {
      if (!(Number.isFinite(w) && Number.isFinite(c)) || w < 0 || w > c) {
        toast("El umbral de aviso debe ser un número menor o igual que el crítico.", { error: true });
        return;
      }
      try {
        await api.controlSetThreshold(t.key, w, c);
        toast(`Umbral de «${t.label}» guardado.`);
        reload();
      } catch (error) {
        toast(error.message, { error: true });
      }
    };
    return h("tr", {},
      h("th", { scope: "row" }, t.label, h("div", { class: "hint" }, t.unit)),
      h("td", {}, warning),
      h("td", {}, critical),
      h("td", { class: "hint" }, `${t.default_warning} / ${t.default_critical}`),
      h("td", { class: "actions" },
        h("button", { class: "button secondary small", type: "button", onclick: () => save(Number(warning.value), Number(critical.value)) }, "Guardar"),
        " ",
        h("button", { class: "button secondary small", type: "button", onclick: () => save(t.default_warning, t.default_critical) }, "Restaurar"),
      ),
    );
  });
  return card("Umbrales de alerta",
    h("p", { class: "hint" }, "Aviso (WARNING) y crítico (CRITICAL). Una alerta se resuelve cuando el valor baja un 10 % por debajo del umbral, para no oscilar. Los cambios quedan en la auditoría."),
    h("div", { class: "table-wrap" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, ["Métrica", "Aviso", "Crítico", "Por defecto", "Acciones"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, rows),
    )),
  );
}

// --- Logs ------------------------------------------------------------------------------------

const LEVEL_TONE = { DEBUG: "", INFO: "", WARNING: "warn", ERROR: "bad", CRITICAL: "bad" };
// Mensaje y campos estructurados (método, ruta, estado...): ya llegan redactados del servidor.
const logText = (e) => [e.message, ...Object.entries(e.fields ?? {}).filter(([, v]) => v !== null && v !== "").map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`), e.exception ? `exception=${e.exception}` : null].filter(Boolean).join(" ");

async function logsSection(panel, { reload }) {
  const q = ui.logs;
  const query = { source: q.source, level: q.level || null, q: q.q || null, request_id: q.request_id || null, since: q.since ? new Date(q.since).toISOString() : null, limit: q.limit };
  const data = await api.controlLogs(query);
  const sources = data.sources.map((s) => [s, s === "backend" ? "Backend (NEXARO)" : `Contenedor ${s.slice(10)}`]);
  const source = field({ id: "log-source", label: "Origen", options: sources, value: q.source });
  const level = field({ id: "log-level", label: "Nivel mínimo", options: [["", "Todos"], ["INFO", "INFO"], ["WARNING", "WARNING"], ["ERROR", "ERROR"], ["CRITICAL", "CRITICAL"]], value: q.level });
  const text = field({ id: "log-q", label: "Texto", value: q.q, maxlength: "200", autocomplete: "off" });
  const rid = field({ id: "log-request-id", label: "ID de petición", value: q.request_id, maxlength: "64", autocomplete: "off" });
  const since = field({ id: "log-since", label: "Desde", type: "datetime-local", value: q.since });
  const limit = field({ id: "log-limit", label: "Máximo", options: [["100", "100"], ["200", "200"], ["500", "500"], ["1000", "1000"]], value: q.limit });
  const apply = () => {
    Object.assign(ui.logs, { source: source.input.value, level: level.input.value, q: text.input.value.trim(), request_id: rid.input.value.trim(), since: since.input.value, limit: limit.input.value });
    reload();
  };
  const correlate = (requestId) => {
    Object.assign(ui.logs, { source: "backend", request_id: requestId, q: "", level: "" });
    reload();
  };
  const form = h("form", { class: "log-filters", onsubmit: (event) => { event.preventDefault(); apply(); } },
    source.element, level.element, text.element, rid.element, since.element, limit.element,
    h("div", { class: "actions" },
      h("button", { class: "button", type: "submit" }, "Buscar"),
      h("button", { class: "button secondary", type: "button", onclick: () => { ui.logs = { source: "backend", level: "", q: "", request_id: "", since: "", limit: "200" }; reload(); } }, "Limpiar"),
      h("a", { class: "button secondary", href: api.controlLogsExportUrl(query), download: "" }, "Exportar JSON"),
    ),
  );
  const table = dataTable({
    caption: `${data.entries.length} registros`,
    rows: data.entries,
    pageSize: 50,
    empty: { title: "Sin registros", text: "Nada coincide con el filtro. El búfer del backend es en memoria: se vacía al reiniciar." },
    columns: [
      { key: "ts", label: "Hora", value: (e) => formatDate(e.ts) },
      { key: "level", label: "Nivel", render: (e) => badge(LEVEL_TONE[e.level], e.level) },
      { key: "logger", label: "Origen", className: "mono" },
      { key: "message", label: "Mensaje", className: "log-message", value: logText, render: (e) => h("span", { class: "mono" }, logText(e)) },
      { key: "request_id", label: "Petición", render: (e) => (e.request_id ? h("button", { class: "link-button mono", type: "button", title: "Ver todos los registros de esta petición", onclick: () => correlate(e.request_id) }, e.request_id.slice(0, 12)) : "—") },
    ],
  });
  clear(panel).append(
    card(null, form, h("p", { class: "hint" }, "Pulsa el identificador de una petición para ver todos sus registros. Los secretos (tokens, claves, contraseñas, cabeceras Authorization) se ocultan antes de guardarse o mostrarse. Exportar queda en la auditoría.")),
    table.element,
  );
}

// --- IA y modelos ----------------------------------------------------------------------------

async function aiSection(panel) {
  const tabs = [
    ["estado", "Estado", aiStatusPanel],
    ["modelos", "Modelos", modelsPanel],
    ["calidad", "Calidad", qualityPanel],
    ["conocimiento", "Conocimiento", knowledgePanel],
    ["uso", "Uso y coste", usagePanel],
    // Python Learning Dashboard (ADR-0055): integración por claves de API con el agente Milo.
    ["integraciones", "Integraciones", integrationsPanel],
  ];
  const body = h("div", { class: "stack" });
  const buttons = tabs.map(([key, text, render]) => h("button", { type: "button", role: "tab", "aria-selected": String(key === ui.aiTab), onclick: () => select(key, render) }, text));
  async function select(key, render) {
    ui.aiTab = key;
    tabs.forEach(([k], index) => buttons[index].setAttribute("aria-selected", String(k === key)));
    clear(body).append(loadingState());
    try {
      await render(body);
    } catch (error) {
      clear(body).append(errorState(error.message, { onRetry: () => select(key, render) }));
    }
  }
  clear(panel).append(h("div", { class: "tabs", role: "tablist", "aria-label": "IA y modelos" }, buttons), body);
  const current = tabs.find(([key]) => key === ui.aiTab) ?? tabs[0];
  await select(current[0], current[2]);
}

async function aiStatusPanel(panel) {
  const data = await api.controlAi();
  const loaded = data.loaded?.models ?? [];
  clear(panel).append(
    card("Modelo y router",
      h("dl", { class: "stats" },
        stat("Modelo predeterminado", h("span", { class: "mono" }, data.active_model)),
        stat("Router", data.router?.available ? "Disponible" : "No disponible", data.router?.provider ?? null),
        stat("Modelos en memoria", String(loaded.length), data.loaded?.status === "ok" ? null : "Ollama no informa"),
      ),
    ),
    dataTable({
      caption: "Rutas del gateway",
      rows: data.routes,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin rutas" },
      columns: [
        { key: "provider", label: "Proveedor" },
        { key: "model", label: "Modelo", className: "mono" },
        { key: "healthy", label: "Salud", render: (r) => badge(r.healthy ? "ok" : "bad", r.healthy ? "Disponible" : "No disponible") },
        { key: "model_installed", label: "Instalado", value: (r) => (r.model_installed === null ? "—" : r.model_installed ? "Sí" : "No") },
        { key: "circuit", label: "Cortacircuitos", value: (r) => ({ closed: "Normal", open: "En pausa", half_open: "Probando" })[r.circuit] ?? r.circuit },
      ],
    }).element,
    dataTable({
      caption: "Modelos en memoria ahora",
      rows: loaded,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Ningún modelo cargado", text: "Ollama carga un modelo al usarlo y lo descarga tras un rato sin uso." },
      columns: [
        { key: "name", label: "Modelo", className: "mono" },
        { key: "size_bytes", label: "Memoria", value: (m) => bytes(m.size_bytes) },
        { key: "vram_bytes", label: "En GPU", value: (m) => (typeof m.vram_bytes !== "number" ? "—" : m.vram_bytes > 0 ? bytes(m.vram_bytes) : "No (CPU)") },
        { key: "expires_at", label: "Se descarga", value: (m) => (m.expires_at ? formatDate(m.expires_at) : "—") },
      ],
    }).element,
    dataTable({
      caption: "Inferencia (últimas 24 h)",
      rows: data.inference_24h,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin generaciones", text: "Aparecerán cuando se use el modelo." },
      columns: [
        { key: "model", label: "Modelo", className: "mono" },
        { key: "requests", label: "Peticiones" },
        { key: "avg_ttft_ms", label: "Primer token", value: (r) => ms(r.avg_ttft_ms) },
        { key: "avg_load_ms", label: "Carga", value: (r) => ms(r.avg_load_ms) },
        { key: "avg_total_ms", label: "Total", value: (r) => ms(r.avg_total_ms) },
        { key: "avg_tokens_per_second", label: "Tokens/s", value: (r) => r.avg_tokens_per_second ?? "—" },
        { key: "cold_loads", label: "Cargas en frío", value: (r) => r.cold_loads ?? "—" },
      ],
    }).element,
    dataTable({
      caption: "Fallos de inferencia (últimas 24 h)",
      rows: data.failures_24h,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin fallos", text: "Ninguna petición al modelo ha fallado en 24 h." },
      columns: [
        { key: "model", label: "Modelo", className: "mono" },
        { key: "status", label: "Resultado", className: "mono" },
        { key: "n", label: "Veces" },
        { key: "last_at", label: "Última", value: (r) => formatDate(r.last_at) },
      ],
    }).element,
    dataTable({
      caption: "Últimas decisiones del router (sin texto de los mensajes)",
      rows: data.recent_decisions,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin decisiones", text: "Se registran al usar el modo automático del chat. Se pierden al reiniciar." },
      columns: [
        { key: "at", label: "Hora", value: (d) => formatDate(d.at) },
        { key: "task", label: "Tarea" },
        { key: "model", label: "Modelo", className: "mono" },
        { key: "confidence", label: "Confianza", value: (d) => (typeof d.confidence === "number" ? d.confidence.toFixed(2) : "—") },
        { key: "reason", label: "Motivo", value: (d) => d.reason ?? "—" },
        { key: "select_ms", label: "Elección", value: (d) => ms(d.select_ms) },
      ],
    }).element,
  );
}

// Calidad percibida (ADR-0057): valoraciones de las personas por modelo y agente. Por debajo del
// mínimo de muestra el porcentaje se ve, pero marcado como no concluyente. No cambia el router.
const REASON_LABELS = { incorrect: "incorrecta", incomplete: "incompleta", ignored_instructions: "no siguió instrucciones", unsafe: "insegura", too_slow: "lenta", other: "otro" };
async function qualityPanel(panel) {
  const report = await api.feedbackReport(30);
  clear(panel).append(
    card(null, h("p", { class: "hint" }, `Valoraciones de respuestas de los últimos ${report.days} días. Sirven para decidir cambios en el router; no lo cambian solas.`)),
    dataTable({
      caption: "Valoraciones por modelo y agente",
      rows: report.groups,
      toolbar: false,
      pageSize: 50,
      empty: { title: "Sin valoraciones", text: "Aparecerán cuando alguien valore respuestas en el chat." },
      columns: [
        { key: "model", label: "Modelo", className: "mono", value: (g) => g.model ?? "Sin modelo registrado" },
        { key: "agent", label: "Agente", value: (g) => g.agent ?? "—" },
        { key: "up", label: "Útiles" },
        { key: "down", label: "No útiles" },
        { key: "approval_rate", label: "Aprobación", value: (g) => (g.approval_rate === null ? "—" : `${Math.round(g.approval_rate * 100)} %`) },
        { key: "enough_data", label: "Muestra", render: (g) => (g.enough_data ? badge("ok", "Suficiente") : badge("warn", `Menos de ${report.min_sample}`)) },
        { key: "reasons", label: "Motivos", sortable: false, value: (g) => Object.entries(g.reasons).map(([k, n]) => `${REASON_LABELS[k] ?? k} ${n}`).join(", ") || "—" },
      ],
    }).element,
  );
}

// Índice semántico de documentos (ADR-0058). Solo recuentos: nunca contenido. Sin modelo de
// embeddings configurado la búsqueda es BM25 y aquí se explica cómo activarla.
async function knowledgePanel(panel) {
  const s = await api.knowledgeStatus();
  const share = s.chunks ? Math.round((s.indexed / s.chunks) * 100) : 0;
  const reindex = h("button", { class: "button", type: "button", disabled: !s.enabled || s.pending === 0 }, "Indexar lo pendiente");
  reindex.addEventListener("click", async () => {
    reindex.disabled = true;
    try {
      await api.knowledgeReindex();
      toast("Indexado en marcha. Con CPU puede tardar unos minutos; vuelve a abrir esta pestaña para ver el avance.");
    } catch (error) {
      reindex.disabled = false;
      toast(error.message || "No se pudo iniciar el indexado.", { error: true });
    }
  });
  clear(panel).append(
    card("Búsqueda en documentos",
      h("dl", { class: "stats" },
        stat("Modo", s.enabled ? "Híbrida (BM25 + semántica)" : "Solo BM25", s.enabled ? null : "EMBEDDING_MODEL vacío"),
        stat("Modelo de embeddings", s.model ? h("span", { class: "mono" }, s.model) : "—"),
        stat("Fragmentos indexados", `${s.indexed} de ${s.chunks}`, s.chunks ? `${share} %` : null),
        stat("Pendientes", String(s.pending), s.other_model_vectors ? `${s.other_model_vectors} vectores de otro modelo (se ignoran)` : null),
      ),
      s.enabled
        ? h("p", { class: "hint" }, "Los documentos nuevos se indexan solos al subirlos. Si Ollama no estaba disponible, quedan pendientes: indéxalos aquí. Mientras tanto, la búsqueda usa BM25.")
        : h("p", { class: "hint" }, "Para activarla: instala un modelo de embeddings en Ollama (p. ej. bge-m3), pon EMBEDDING_MODEL en el .env y reinicia el backend. Todo se calcula en local."),
      h("div", { class: "actions" }, reindex),
    ),
  );
}

// --- Agentes ---------------------------------------------------------------------------------

async function agentsSection(panel) {
  const data = await api.controlAgents();
  const exec = data.execution;
  const executor = exec.executor;
  const approvals = data.approvals ?? {};
  clear(panel).append(
    card("Ejecución de herramientas",
      h("dl", { class: "stats" },
        stat("Ejecución", exec.enabled ? badge("ok", "Activada") : badge("", "Desactivada"), exec.enabled ? "Aislada, con aprobación previa" : "AGENT_EXECUTION_ENABLED=false"),
        exec.enabled ? stat("Ejecutor", executor ? badge(executor.attestation?.verified ? "ok" : "warn", executor.attestation?.verified ? "Aislamiento verificado" : "Sin verificar") : badge("bad", "No responde")) : null,
        stat("Aprobaciones pendientes", String(approvals.pending ?? 0), `Aprobadas: ${approvals.approved ?? 0}, rechazadas: ${approvals.rejected ?? 0}`),
        stat("Generaciones en curso", data.generations ? `${data.generations.active} de ${data.generations.limit}` : "—"),
      ),
      data.can_cancel_runs ? null : h("p", { class: "hint" }, "Cancelar una ejecución en curso no está disponible: el ejecutor no ofrece una cancelación segura y no se simula. Cada ejecución tiene su propio límite de tiempo."),
    ),
    dataTable({
      caption: "Agentes disponibles",
      rows: data.agents,
      toolbar: false,
    pageSize: 50,
      columns: [
        { key: "id", label: "Id", className: "mono" },
        { key: "name", label: "Nombre", value: (a) => a.name ?? a.id },
        { key: "description", label: "Descripción", value: (a) => a.description ?? "—" },
      ],
    }).element,
    dataTable({
      caption: "Últimas ejecuciones de herramientas",
      rows: data.runs,
      toolbar: false,
    pageSize: 50,
      empty: { title: "Sin ejecuciones", text: exec.enabled ? "Aparecerán al aprobar herramientas en un proyecto." : "La ejecución está desactivada." },
      columns: [
        { key: "occurred_at", label: "Fecha", value: (r) => formatDate(r.occurred_at) },
        { key: "outcome", label: "Resultado", render: (r) => badge(r.outcome === "success" ? "ok" : "bad", r.outcome === "success" ? "Correcta" : "Fallida") },
        { key: "tool", label: "Herramienta", className: "mono", value: (r) => r.details?.tool ?? "—" },
        { key: "exit_code", label: "Salida", value: (r) => r.details?.exit_code ?? "—" },
        { key: "target_id", label: "Proyecto", className: "mono", value: (r) => r.target_id ?? "—" },
      ],
    }).element,
  );
}

// --- Backups ---------------------------------------------------------------------------------

const BACKUP = { ok: ["ok", "Al día"], stale: ["warn", "Antigua"], failed: ["bad", "Falló"], never: ["warn", "Ninguna"], not_configured: ["warn", "Sin configurar"], unreadable: ["bad", "Ilegible"] };

async function backupsSection(panel) {
  const data = await api.controlBackups();
  const last = data.last;
  const [tone, label] = BACKUP[last.status] ?? ["warn", last.status];
  const results = new Map();
  const verify = async (backup, cell) => {
    clear(cell).append(h("span", { class: "hint" }, "Verificando..."));
    try {
      const result = await api.controlVerifyBackup(backup.name);
      results.set(backup.name, result);
      clear(cell).append(result.ok
        ? badge("ok", `Íntegra (${result.checked} archivos)`)
        : h("div", {}, badge("bad", "Con problemas"), h("ul", { class: "hint" }, (result.problems?.length ? result.problems : [result.error ?? "sin detalle"]).map((p) => h("li", {}, p)))));
    } catch (error) {
      clear(cell).append(badge("bad", error.message));
    }
  };
  const history = data.history === null
    ? card("Historial", emptyState({ title: "Historial no disponible", text: "Para ver y verificar las copias, activa el controller (perfil `control`): monta la carpeta de copias en solo lectura." }))
    : dataTable({
        caption: `Copias en ${data.history_root ?? "la carpeta de copias"}`,
        rows: data.history,
        toolbar: false,
    pageSize: 50,
        empty: { title: "Sin copias", text: "Programa scripts/backup_nexaro.ps1 (register_backup_task.ps1)." },
        columns: [
          { key: "name", label: "Copia", className: "mono" },
          { key: "created_at", label: "Fecha", value: (b) => (b.created_at ? formatDate(b.created_at) : "—") },
          { key: "reason", label: "Motivo", value: (b) => b.reason ?? "—" },
          { key: "schema_version", label: "Esquema", value: (b) => b.schema_version ?? "—" },
          { key: "size_bytes", label: "Tamaño", value: (b) => bytes(b.size_bytes) },
          { key: "components", label: "Contenido", value: (b) => (b.components?.length ? b.components.join(", ") : "—") },
          {
            key: "verify",
            label: "Integridad",
            sortable: false,
            toolbar: false,
    pageSize: 50,
            render: (b) => {
              const cell = h("div");
              cell.append(b.has_checksums ? h("button", { class: "button secondary small", type: "button", "aria-label": `Verificar ${b.name}`, onclick: () => verify(b, cell) }, "Verificar") : badge("warn", "Sin sumas"));
              return cell;
            },
          },
        ],
      }).element;
  clear(panel).append(
    card("Última copia",
      h("dl", { class: "stats" },
        stat("Estado", badge(tone, label)),
        stat("Terminó", last.finished_at ? formatDate(last.finished_at) : "—", typeof last.age_hours === "number" ? `hace ${last.age_hours} h` : null),
        stat("Copia", last.last_name ? h("span", { class: "mono" }, last.last_name) : "—", last.last_reason ?? null),
        stat("Esquema", last.schema_version ?? "—", last.size_bytes ? bytes(last.size_bytes) : null),
      ),
      last.error ? h("p", { class: "form-error" }, last.error) : null,
    ),
    history,
    card("Restaurar una copia",
      h("p", {}, "La restauración no se lanza desde el navegador: sustituye la base de datos y los workspaces, y debe hacerse con el backend parado y una copia previa del estado actual. El script lo comprueba todo antes de escribir."),
      h("ol", { class: "steps" },
        h("li", {}, "Verifica aquí la copia elegida."),
        h("li", {}, "Prueba la restauración en un volumen nuevo (no toca los datos en uso):"),
        h("pre", { class: "code-block" }, "pwsh -File scripts\\restore_nexaro.ps1 -Path <carpeta de la copia>"),
        h("li", {}, "Para restaurar de verdad: para el backend desde Sistema, ejecuta el script con -IntoLiveVolume y escribe RESTAURAR cuando lo pida. Antes hace una copia «pre-restore» y no borra nada: lo anterior queda renombrado."),
      ),
    ),
  );
}

// --- Sistema ---------------------------------------------------------------------------------

const ACTION_TEXT = { start: "Arrancar", stop: "Parar", restart: "Reiniciar", recover: "Recuperar", shutdown: "Apagar NEXARO", startup: "Arrancar NEXARO" };
const ERROR_TEXT = { timeout: "No llegó al estado esperado a tiempo", no_arranca: "Se detuvo al arrancar", no_sano: "En marcha pero no sano", not_found: "No existe el contenedor" };

async function runAction(body, reload) {
  const destructive = ["stop", "restart", "shutdown"].includes(body.action);
  const target = body.service ?? "toda la plataforma";
  if (destructive) {
    const word = await promptDialog({ title: `${ACTION_TEXT[body.action]}: ${target}`, label: "Escribe CONFIRMAR para continuar", confirmLabel: ACTION_TEXT[body.action], maxLength: 20 });
    if (word === null) return;
    body = { ...body, confirm: word };
  } else if (!(await confirmDialog({ title: `${ACTION_TEXT[body.action]}: ${target}`, message: "El controller esperará a que cada servicio esté realmente en marcha y sano.", confirmLabel: ACTION_TEXT[body.action] }))) {
    return;
  }
  const status = toastProgress(`${ACTION_TEXT[body.action]}: ${target}...`);
  try {
    const outcome = await api.controlSystemAction(body);
    status.remove();
    const failed = (outcome.results ?? []).filter((r) => !r.ok);
    if (outcome.ok) toast(`${ACTION_TEXT[body.action]}: completado y verificado.`);
    else toast(`${outcome.partial ? "Completado en parte" : "No completado"}: ${failed.map((r) => `${r.name} (${ERROR_TEXT[r.error] ?? r.error})`).join(", ")}`, { error: true });
  } catch (error) {
    status.remove();
    // Parar o reiniciar el backend corta esta misma petición: no es un fallo de la acción.
    const cut = error.status === 0 && body.service === "nexaro-backend";
    toast(cut ? "El backend se está reiniciando: la página volverá a responder en unos segundos." : error.message, { error: !cut });
  }
  reload();
}

function toastProgress(text) {
  const node = h("div", { class: "toast", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }), h("span", {}, text));
  (document.querySelector(".toasts") ?? document.body).append(node);
  return node;
}

async function systemSection(panel, { reload }) {
  const data = await api.controlSystem();
  if (!data.configured) {
    clear(panel).append(card("Control del ciclo de vida", emptyState({
      title: "Controller no activado",
      text: "Arrancar, parar y reiniciar servicios necesita el contenedor controller (perfil `control`), el único con acceso a Docker. Consulta docs/CONTROL_CENTER.md, sección 6.",
    })));
    return;
  }
  if (!data.status) {
    clear(panel).append(errorState(data.error ?? "El controller no responde", { onRetry: reload }));
    return;
  }
  const busy = data.status.busy;
  const act = (body, text, danger = false) => h("button", { class: `button ${danger ? "danger" : "secondary"} small`, type: "button", disabled: Boolean(busy), onclick: () => runAction(body, reload) }, text);
  const table = dataTable({
    caption: "Servicios gestionados (orden de arranque)",
    rows: data.status.services,
    toolbar: false,
    pageSize: 50,
    columns: [
      { key: "name", label: "Servicio", className: "mono" },
      { key: "state", label: "Estado", render: (s) => badge(s.state === "running" ? "ok" : "bad", s.state ?? "—") },
      { key: "health", label: "Salud", value: (s) => s.health ?? "Sin healthcheck" },
      { key: "started_at", label: "Arrancado", value: (s) => (s.state === "running" && s.started_at ? formatDate(s.started_at) : "—") },
      { key: "restart_count", label: "Reinicios", value: (s) => s.restart_count ?? "—" },
      {
        key: "actions",
        label: "Acciones",
        sortable: false,
        toolbar: false,
    pageSize: 50,
        className: "actions",
        render: (s) => (s.state === "running"
          ? [act({ action: "restart", service: s.name }, "Reiniciar"), " ", act({ action: "stop", service: s.name }, "Parar", true)]
          : [act({ action: "start", service: s.name }, "Arrancar")]),
      },
    ],
  });
  const journal = dataTable({
    caption: "Diario del controller (sobrevive a reinicios del backend)",
    rows: data.journal,
    toolbar: false,
    pageSize: 50,
    empty: { title: "Sin operaciones" },
    columns: [
      { key: "ts", label: "Fecha", value: (e) => formatDate(e.ts) },
      { key: "event", label: "Evento", className: "mono" },
      { key: "action", label: "Acción", value: (e) => ACTION_TEXT[e.action] ?? e.action ?? "—" },
      { key: "service", label: "Servicio", value: (e) => e.service ?? (e.action ? "Todos" : "—") },
      { key: "actor", label: "Quién", value: (e) => e.actor ?? "—" },
      { key: "ok", label: "Resultado", render: (e) => (e.ok === true ? badge("ok", "Correcto") : e.ok === false ? badge("bad", e.partial ? "Parcial" : "Fallo") : "—") },
    ],
  });
  clear(panel).append(
    card("Plataforma",
      busy ? h("p", { class: "notice warning", role: "status" }, `Operación en curso: ${ACTION_TEXT[busy.action] ?? busy.action}${busy.service ? ` de ${busy.service}` : ""}. Las demás esperan.`) : null,
      h("p", { class: "hint" }, "Apagar para los servicios en orden inverso y verifica que se han detenido; el controller sigue en marcha. Para volver a arrancar con el backend apagado, abre la página de recuperación en http://127.0.0.1:8003 con el token de /state/token del controller."),
      h("div", { class: "actions" },
        act({ action: "startup" }, "Arrancar NEXARO"),
        act({ action: "recover" }, "Recuperar servicios caídos"),
        act({ action: "shutdown" }, "Apagar NEXARO", true),
      ),
    ),
    table.element,
    journal.element,
  );
}

// --- Seguridad -------------------------------------------------------------------------------

async function securitySection(panel) {
  const data = await api.controlSecurity(14);
  const extra = h("div", { class: "stack" },
    card("Controles de seguridad", h("ul", { class: "control-checks" }, data.controls.map((c) =>
      h("li", {}, badge(c.ok ? "ok" : "warn", c.ok ? "Correcto" : "Revisar"), " ", h("strong", {}, c.name), h("span", { class: "hint" }, ` ${c.detail}`))))),
    card("Acceso",
      h("dl", { class: "stats" },
        stat("Administradores", String(data.admins.length), data.admins.map((a) => a.email).join(", ")),
        stat("Sesiones activas", String(data.sessions.active), `${data.sessions.users} usuarios`),
      ),
      h("div", { class: "actions" }, h("a", { class: "button secondary small", href: "#/control/usuarios" }, "Gestionar usuarios"), h("a", { class: "button secondary small", href: "#/control/auditoria" }, "Ver auditoría")),
    ),
  );
  await securityPanel(panel, { extra });
}

// --- Red privada (ADR-0053) --------------------------------------------------------------------
// Datos del agente de Windows (scripts/remote_access.ps1 snapshot). El panel no cambia la red:
// activar o retirar Serve se hace con el script; aquí se preparan los comandos exactos.

// Como clear().append(), pero sin los huecos condicionales (append nativo escribiría «null»).
const fill = (node, ...children) => clear(node).append(...children.filter((child) => child !== null && child !== undefined && child !== false));

const NET_STATE = {
  disabled: ["", "Módulo desactivado"],
  no_data: ["warn", "Sin datos del agente"],
  invalid: ["bad", "Estado no válido"],
  stale: ["warn", "Datos antiguos"],
  ok: ["ok", "Al día"],
};
const SERVE_TEXT = { active: ["ok", "Activo, solo en la tailnet"], off: ["", "Desactivado: solo local"], other: ["bad", "Publica otro destino"], funnel: ["bad", "Funnel activo: en Internet"] };
const TS_TEXT = { Running: ["ok", "Conectado"], Stopped: ["warn", "Detenido"], NeedsLogin: ["warn", "Sin sesión"], Starting: ["warn", "Arrancando"], not_installed: ["warn", "No instalado"] };
const CHECK_TEXT = { ok: "Correcto", info: "Información", warning: "Revisar", critical: "Crítico", unknown: "Sin datos" };
const POLICY_KEYS = ["funnel", "serve", "backend_bind", "ollama_private", "certificates", "origins", "cookies", "devices"];

const ago = (iso) => {
  if (!iso) return "—";
  const seconds = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
  return seconds < 90 ? `hace ${seconds} s` : seconds < 5400 ? `hace ${Math.round(seconds / 60)} min` : formatDate(iso);
};

function copyButton(text) {
  if (!navigator.clipboard) return null;
  return h("button", {
    class: "button secondary small",
    type: "button",
    onclick: async () => {
      try {
        await navigator.clipboard.writeText(text);
        toast("Comando copiado.");
      } catch {
        toast("No se pudo copiar: selecciónalo a mano.", { error: true });
      }
    },
  }, "Copiar");
}

function planCard(steps) {
  return card("Plan de activación",
    h("p", { class: "hint" }, "Los cambios de red los haces tú desde la carpeta del repositorio, en PowerShell 7: el panel no puede cambiar Tailscale ni dejarte sin acceso. Los pasos ya hechos se marcan solos con el siguiente estado del agente."),
    h("ol", { class: "net-plan" }, steps.map((step) =>
      h("li", { class: step.done === true ? "done" : "" },
        h("div", { class: "net-plan-head" },
          step.done === true ? badge("ok", "Hecho") : step.done === false ? badge("warn", "Pendiente") : badge("", "Comprobar"),
          h("strong", {}, step.title),
        ),
        step.note ? h("p", { class: "hint" }, step.note) : null,
        step.command ? h("div", { class: "net-command" }, h("pre", { class: "code-block" }, step.command), copyButton(step.command)) : null,
        step.link ? h("a", { class: "text-link", href: step.link, target: "_blank", rel: "noopener noreferrer" }, "Abrir en Tailscale") : null,
      ))),
  );
}

async function networkSection(panel, { reload }) {
  const data = await api.controlNetwork();
  const stateText = (NET_STATE[data.state] ?? ["", data.state])[1];
  const o = data.overview;
  const status = h("section", { class: `control-status ${TONE[data.state === "ok" ? "ok" : data.state === "invalid" ? "critical" : "warning"]}`, role: "status" },
    h("strong", {}, `Red privada: ${stateText}`),
    h("span", {}, o ? `Último estado del agente ${ago(o.generated_at)}, desde ${o.agent_host ?? "Windows"}. Se considera antiguo pasados ${Math.round(data.stale_after_seconds / 60)} min.` : "El agente de Windows escribe el estado de Tailscale cada minuto; el panel lo lee."),
  );

  if (!o) {
    const plan = data.state === "disabled" ? null : await api.controlNetworkPlan();
    fill(panel, 
      status,
      data.state === "disabled"
        ? card("Red privada", emptyState({ title: "Módulo desactivado", text: "NETWORK_STATUS_PATH está vacío. En compose se fija a /network/status.json; consulta REMOTE_ACCESS.md." }))
        : data.state === "invalid"
          ? card("Estado del agente", h("p", { class: "form-error" }, data.error ?? "La instantánea no es válida."), h("p", { class: "hint" }, "Vuelve a generarla con el comando «snapshot» o reprograma la tarea."))
          : card("Sin datos todavía", emptyState({ title: "El agente aún no ha escrito ningún estado", text: "Programa la tarea del paso 1. El acceso local a NEXARO no depende de Tailscale y sigue funcionando." })),
      plan ? planCard(plan.steps) : null,
    );
    return;
  }

  const tabs = [["resumen", "Resumen"], ["dispositivos", "Dispositivos"], ["servicios", "Servicios"], ["diagnostico", "Diagnóstico"], ["seguridad", "Seguridad"]];
  const body = h("div", { class: "stack" });
  const buttons = tabs.map(([key, text]) => h("button", { type: "button", role: "tab", "aria-selected": String(key === ui.netTab), onclick: () => select(key) }, text));
  async function select(key) {
    ui.netTab = key;
    tabs.forEach(([k], index) => buttons[index].setAttribute("aria-selected", String(k === key)));
    fill(body, loadingState());
    try {
      await NET_TABS[key](body, data, reload);
    } catch (error) {
      fill(body, errorState(error.message, { onRetry: () => select(key) }));
    }
  }
  fill(panel, 
    status,
    data.state === "stale" ? h("p", { class: "notice warning", role: "status" }, "Sin conexión con el agente: estos datos pueden no reflejar el estado actual. Comprueba la tarea «NEXARO Network Snapshot» en el Programador de tareas.") : null,
    h("div", { class: "tabs", role: "tablist", "aria-label": "Red privada" }, buttons),
    body,
  );
  await select(tabs.some(([k]) => k === ui.netTab) ? ui.netTab : "resumen");
}

const NET_TABS = {
  async resumen(body, data, reload) {
    const o = data.overview;
    const [tsTone, tsText] = TS_TEXT[o.tailscale] ?? ["warn", o.tailscale];
    const [serveTone, serveText] = SERVE_TEXT[o.serve] ?? ["", o.serve];
    const plan = await api.controlNetworkPlan();
    fill(body, 
      card(null, h("dl", { class: "stats" },
        stat("Tailscale", badge(tsTone, tsText), o.version ? o.version.split("-")[0] : null),
        stat("Serve", badge(serveTone, serveText)),
        stat("Nodo principal", o.node ? h("span", { class: "stat-name", title: o.node }, o.node) : "—", o.ips.join(", ") || null),
        stat("Dispositivos", `${o.online} de ${o.devices}`, "en línea"),
        stat("Conectividad", o.connectivity === null ? "—" : o.connectivity ? badge("ok", "Responde") : badge("bad", "No responde"), "por la URL privada"),
        stat("Último diagnóstico", ago(o.generated_at)),
      )),
      card("Acceso",
        h("dl", { class: "net-access" },
          h("dt", {}, "URL privada"),
          h("dd", {}, o.private_url ? h("a", { class: "text-link mono", href: o.private_url, target: "_blank", rel: "noopener noreferrer" }, o.private_url) : "—", h("span", { class: "hint" }, o.private_url ? " Solo desde tus dispositivos de la tailnet." : " Serve no publica NEXARO.")),
          h("dt", {}, "Acceso local"),
          h("dd", {}, h("span", { class: "mono" }, o.local_url), h("span", { class: "hint" }, ` Puerto detectado por ${o.port_source}. No depende de Tailscale.`)),
        ),
      ),
      alertList(data.alerts ?? [], reload, "Alertas de la red privada"),
      planCard(plan.steps),
      h("p", { class: "hint" }, h("a", { class: "text-link", href: data.console_url, target: "_blank", rel: "noopener noreferrer" }, "Abrir la consola de administración de Tailscale")),
    );
  },

  async dispositivos(body, data) {
    fill(body, 
      data.known_devices_configured ? null : h("p", { class: "notice", role: "note" }, "Para marcar los equipos que no reconozcas, define NETWORK_KNOWN_DEVICES en .env con los nombres de los tuyos (por ejemplo: thinkpad,pixel,macbook)."),
      dataTable({
        caption: "Dispositivos de la tailnet (según Tailscale en este equipo)",
        rows: data.devices,
        toolbar: data.devices.length > 10,
        pageSize: 50,
        empty: { title: "Sin dispositivos", text: "Tailscale no informa de ningún equipo: comprueba que está conectado." },
        columns: [
          { key: "name", label: "Nombre", render: (d) => h("div", {}, h("strong", {}, d.name), d.is_self ? " " : null, d.is_self ? badge("", "Este equipo") : null, h("div", { class: "hint mono" }, d.dns_name)) },
          { key: "ips", label: "IP de Tailscale", className: "mono", value: (d) => d.ips.join(", ") || "—" },
          { key: "os", label: "Sistema", value: (d) => d.os || "—" },
          { key: "online", label: "Estado", render: (d) => badge(d.online ? "ok" : "", d.online ? "En línea" : "Desconectado") },
          { key: "last_seen", label: "Última actividad", value: (d) => (d.online ? "Ahora" : d.last_seen ? formatDate(d.last_seen) : "—") },
          { key: "known", label: "Reconocido", render: (d) => (d.known === null ? "—" : badge(d.known ? "ok" : "warn", d.known ? "Sí" : "No")) },
          { key: "actions", label: "Acciones", sortable: false, search: false, render: () => h("a", { class: "text-link", href: data.console_url, target: "_blank", rel: "noopener noreferrer" }, "Gestionar en Tailscale") },
        ],
      }).element,
      data.peers_truncated ? h("p", { class: "hint" }, "Se muestran los 200 primeros dispositivos.") : null,
      h("p", { class: "hint" }, "Solo aparecen los equipos autorizados en tu tailnet. Quitar uno o cambiar sus permisos se hace en la consola de Tailscale: NEXARO no guarda claves de Tailscale."),
    );
  },

  async servicios(body, data) {
    fill(body, dataTable({
      caption: "Servicios de NEXARO y cómo se llega a cada uno",
      rows: data.services,
      toolbar: false,
      pageSize: 50,
      columns: [
        { key: "name", label: "Servicio", render: (s) => h("div", {}, h("strong", {}, s.name), h("div", { class: "hint" }, s.detail)) },
        { key: "local", label: "Acceso local", className: "mono", value: (s) => s.local ?? "—" },
        { key: "private", label: "URL privada", className: "mono", value: (s) => s.private ?? "—" },
        { key: "exposure", label: "Exposición" },
        { key: "status", label: "Estado", render: (s) => badge(TONE[s.status], { ok: "Correcto", down: "Caído", critical: "Expuesto", disabled: "No activo", unknown: "Sin datos" }[s.status] ?? s.status) },
      ],
    }).element);
  },

  async diagnostico(body, data, reload) {
    fill(body, card("Comprobaciones",
      h("p", { class: "hint" }, `Hechas por el agente en Windows (${ago(data.overview.generated_at)}) y por el backend con su configuración. «Volver a comprobar» lee el último estado; el agente lo renueva cada minuto.`),
      h("ul", { class: "control-checks" }, data.diagnostics.map((d) =>
        h("li", {}, badge(TONE[d.status], CHECK_TEXT[d.status] ?? d.status), " ", h("strong", {}, d.label), h("span", { class: "hint" }, ` ${d.detail}`)))),
      h("div", { class: "actions" },
        h("button", { class: "button secondary small", type: "button", onclick: reload }, "Volver a comprobar"),
      ),
      h("p", { class: "hint" }, "Para forzar un estado nuevo ahora: pwsh -File .\\scripts\\remote_access.ps1 snapshot"),
    ));
  },

  async seguridad(body, data) {
    const policies = data.diagnostics.filter((d) => POLICY_KEYS.includes(d.key));
    fill(body, 
      card("Políticas de acceso privado",
        h("ul", { class: "control-checks" }, policies.map((d) => h("li", {}, badge(TONE[d.status], CHECK_TEXT[d.status] ?? d.status), " ", h("strong", {}, d.label), h("span", { class: "hint" }, ` ${d.detail}`)))),
        h("p", { class: "hint" }, "Tailscale decide qué dispositivos llegan; NEXARO sigue exigiendo su propia sesión y el rol de administrador para el Control Center. Funnel no se usa nunca."),
      ),
      card("Certificados",
        data.overview.certificates.length
          ? h("ul", { class: "control-checks" }, data.overview.certificates.map((c) => h("li", {}, badge("ok", "Emitido por Tailscale"), " ", h("span", { class: "mono" }, c))))
          : h("p", { class: "hint" }, "Sin certificados: activa MagicDNS y HTTPS Certificates en la consola de Tailscale."),
      ),
      dataTable({
        caption: "Últimas operaciones de red (remote_access.ps1)",
        rows: data.operations,
        toolbar: false,
        pageSize: 50,
        empty: { title: "Sin operaciones", text: "Aquí aparecen enable, disable e install-task cuando los ejecutes." },
        columns: [
          { key: "ts", label: "Fecha", value: (op) => formatDate(op.ts) },
          { key: "action", label: "Operación", className: "mono" },
          { key: "result", label: "Resultado", render: (op) => badge(op.result === "ok" ? "ok" : "bad", op.result === "ok" ? "Correcto" : "Fallo") },
          { key: "detail", label: "Detalle", value: (op) => op.detail || "—" },
        ],
      }).element,
    );
  },
};
