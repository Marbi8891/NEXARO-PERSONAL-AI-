// Estado mínimo compartido: usuario autenticado y aviso para la pantalla de acceso (persiste hasta enviar el formulario).
let user = null;
let notice = "";

export const getUser = () => user;
export const setUser = (next) => {
  user = next;
  if (!next) mfa = "ok";
};

// Estado MFA de la sesión (ADR-0056): ok | mfa_required | enrollment_required. Solo decide qué
// pantalla se muestra; el servidor aplica la misma regla en todas las rutas.
let mfa = "ok";
export const getMfa = () => mfa;
export const setMfa = (next) => {
  mfa = next || "ok";
};

export function setNotice(message) {
  notice = message;
}
export const getNotice = () => notice;

// Comodidad de UI, no seguridad: el backend comprueba siempre la propiedad (404 si es ajena).
// Se guarda junto al id del usuario para no intentar abrir la conversación de otra cuenta que
// usó este navegador sin cerrar sesión (cookie caducada, navegador cerrado...).
const CONVERSATION_KEY = "nexaro_conversation_id";
export function rememberConversation(id) {
  try {
    if (id && user?.id) localStorage.setItem(CONVERSATION_KEY, JSON.stringify({ user: user.id, id }));
    else localStorage.removeItem(CONVERSATION_KEY);
  } catch {
    // Almacenamiento no disponible: la app funciona igual, solo no recuerda la conversación.
  }
}
export function rememberedConversation() {
  try {
    const saved = JSON.parse(localStorage.getItem(CONVERSATION_KEY) ?? "null");
    if (saved && typeof saved === "object" && saved.user === user?.id && typeof saved.id === "string") return saved.id;
    localStorage.removeItem(CONVERSATION_KEY); // de otra cuenta o del formato antiguo (solo el id)
    return null;
  } catch {
    return null;
  }
}

// Agente del chat (ADR-0022). `nexaro_chat_mode` es la clave del antiguo selector de modo
// (general | tutor): se lee una vez para no perder la elección al actualizar.
const AGENT_KEY = "nexaro_chat_agent";
const LEGACY_MODE_KEY = "nexaro_chat_mode";
export function rememberAgent(agent) {
  try {
    localStorage.setItem(AGENT_KEY, agent);
  } catch {
    // Sin almacenamiento: el agente vuelve a «general» al recargar.
  }
}
export function rememberedAgent() {
  try {
    return localStorage.getItem(AGENT_KEY) || localStorage.getItem(LEGACY_MODE_KEY) || "general";
  } catch {
    return "general";
  }
}

// Modelo elegido para las conversaciones nuevas («auto» = el configurado con sus respaldos).
// El de cada conversación lo guarda el servidor.
const MODEL_KEY = "nexaro_chat_model";
export function rememberModel(model) {
  try {
    localStorage.setItem(MODEL_KEY, model);
  } catch {
    // Sin almacenamiento: las conversaciones nuevas empiezan en «auto».
  }
}
export function rememberedModel() {
  try {
    return localStorage.getItem(MODEL_KEY) || "auto";
  } catch {
    return "auto";
  }
}

// Temperatura del chat (ADR-0032), preferencia local por usuario. null = la del modelo.
const temperatureKey = () => `nexaro_chat_temperature:${user?.id ?? "anon"}`;
export function rememberTemperature(value) {
  try {
    if (value === null) localStorage.removeItem(temperatureKey());
    else localStorage.setItem(temperatureKey(), String(value));
  } catch {
    // Sin almacenamiento: vale solo para esta pantalla.
  }
}
export function rememberedTemperature() {
  try {
    const raw = localStorage.getItem(temperatureKey());
    const value = raw === null ? NaN : Number(raw);
    return Number.isFinite(value) && value >= 0 && value <= 2 ? value : null;
  } catch {
    return null;
  }
}

// NEXARO Router (ADR-0049): modelo preferido por temática y si puede usar otro modelo cuando el
// elegido falla. Preferencia local por usuario; el servidor la valida y solo elige instalados.
const routerKey = () => `nexaro_router_prefs:${user?.id ?? "anon"}`;
export function rememberRouterPrefs({ preferences, fallback }) {
  try {
    localStorage.setItem(routerKey(), JSON.stringify({ preferences, fallback }));
  } catch {
    // Sin almacenamiento: vale solo para esta pantalla.
  }
}
export function rememberedRouterPrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem(routerKey()) ?? "null");
    const preferences = {};
    for (const [task, model] of Object.entries(saved?.preferences ?? {})) {
      if (typeof model === "string" && model) preferences[task] = model;
    }
    return { preferences, fallback: saved?.fallback !== false };
  } catch {
    return { preferences: {}, fallback: true };
  }
}

// Proyecto para la próxima conversación nueva (página del proyecto → chat). Solo en memoria: se
// consume una vez; las conversaciones existentes ya guardan su proyecto en el servidor.
let chatProject = null;
export function setChatProject(project) {
  chatProject = project;
}
export function takeChatProject() {
  const project = chatProject;
  chatProject = null;
  return project;
}

// Archivo que Data Lab debe abrir al entrar (Archivos o proyecto → Data Lab). Solo en memoria.
let datalabFile = null;
export function setDatalabFile(fileId) {
  datalabFile = fileId;
}
export function takeDatalabFile() {
  const fileId = datalabFile;
  datalabFile = null;
  return fileId;
}

// Oferta recién leída por enlace (Empleo, ADR-0038): al abrirla se lanza sola la propuesta de la
// IA. Solo en memoria y para esa candidatura: se consume una vez.
let careerAutoExtract = null;
export function setCareerAutoExtract(value) {
  careerAutoExtract = value;
}
export function takeCareerAutoExtract(applicationId) {
  if (careerAutoExtract?.id !== applicationId) return null;
  const value = careerAutoExtract;
  careerAutoExtract = null;
  return value;
}

// Borrador para el chat (biblioteca de prompts → chat). Solo en memoria: se consume una vez.
let chatDraft = "";
export function setChatDraft(text) {
  chatDraft = text;
}
export function takeChatDraft() {
  const text = chatDraft;
  chatDraft = "";
  return text;
}

// Barra lateral contraída en escritorio. Preferencia de interfaz por navegador, sin datos personales.
// Sin preferencia guardada, se contrae en pantallas medianas (tablet), donde ocuparía un tercio.
const SIDEBAR_KEY = "nexaro_sidebar";
export function rememberSidebar(collapsed) {
  try {
    localStorage.setItem(SIDEBAR_KEY, collapsed ? "collapsed" : "expanded");
  } catch {
    // Sin almacenamiento: vuelve al valor por defecto al recargar.
  }
}
export function rememberedSidebar() {
  let saved = null;
  try {
    saved = localStorage.getItem(SIDEBAR_KEY);
  } catch {
    // Sin almacenamiento: valor por defecto.
  }
  if (saved === "collapsed" || saved === "expanded") return saved === "collapsed";
  return Boolean(globalThis.matchMedia?.("(min-width: 761px) and (max-width: 1050px)").matches);
}

// Enlace que la persona pegó en el chat (que no abre enlaces): «Analizar en Empleo» abre el
// formulario de nueva oferta con él ya puesto. Solo en memoria; se consume una vez.
let careerPrefillUrl = null;
export function setCareerPrefillUrl(url) {
  careerPrefillUrl = url;
}
export function takeCareerPrefillUrl() {
  const url = careerPrefillUrl;
  careerPrefillUrl = null;
  return url;
}
