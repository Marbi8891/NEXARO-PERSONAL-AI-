// Cliente HTTP. Las cookies de sesión viajan solas (same-origin); el navegador añade el Origin.
export class ApiError extends Error {
  constructor(status, message, detail = null) {
    super(message);
    this.status = status;
    this.detail = detail; // cuerpo de error estructurado, si lo hay (p. ej. 409 con el id existente)
  }
}

let unauthorizedHandler = () => {};
export function onUnauthorized(handler) {
  unauthorizedHandler = handler;
}

// 403 del servidor porque falta el segundo factor (ADR-0056): la app lleva a esa pantalla.
let mfaHandler = () => {};
export function onMfaRequired(handler) {
  mfaHandler = handler;
}
const MFA_CODES = new Set(["mfa_required", "enrollment_required"]);

function messageFrom(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (typeof detail?.message === "string") return detail.message;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).filter(Boolean).join("; ");
  if (status >= 500) return "Error del servidor. Inténtalo de nuevo.";
  return "No se ha podido completar la operación.";
}

export async function request(path, { method = "GET", body, session = true } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "No se ha podido conectar con el servidor.");
  }

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    // 401 en una ruta con sesión = sesión caducada. En login/me es una respuesta normal.
    if (response.status === 401 && session) unauthorizedHandler();
    if (response.status === 403 && MFA_CODES.has(data?.detail?.code)) mfaHandler(data.detail.code);
    throw new ApiError(response.status, messageFrom(data, response.status), data?.detail ?? null);
  }
  return data;
}

// Eventos SSE completos (separados por línea en blanco) de un buffer; devuelve el resto sin cerrar.
export function parseSse(buffer) {
  const parts = buffer.split("\n\n");
  const rest = parts.pop();
  const events = [];
  for (const part of parts) {
    const data = part.split("\n").filter((line) => line.startsWith("data: ")).map((line) => line.slice(6)).join("\n");
    if (!data) continue;
    try {
      events.push(JSON.parse(data));
    } catch {
      // fragmento ilegible: se ignora
    }
  }
  return { events, rest };
}

// Chat en streaming: llama a onEvent por cada evento (start, sources, token, done, error) según llega.
// `documentOrganizationId` (opcional) activa la consulta de los documentos de esa organización.
// `agent`: agente especializado que responde (GET /api/agents).
// `projectId`: solo al crear la conversación, la mete en ese proyecto (ADR-0027).
// `fileIds`: adjuntos, ids de archivos propios del almacenamiento común (ADR-0030).
export function chatStream(message, conversationId, { signal, onEvent, documentOrganizationId = null, agent = "general", model = null, temperature = null, projectId = null, fileIds = [], router = null }) {
  const body = { message, conversation_id: conversationId, document_organization_id: documentOrganizationId, agent, model, temperature, project_id: conversationId ? null : projectId, file_ids: fileIds };
  // Preferencias de NEXARO Router (ADR-0049): solo cuando el modelo es «router».
  if (model === "router" && router) Object.assign(body, { router_preferences: router.preferences, router_fallback: router.fallback });
  return postStream("/api/chat/stream", body, { signal, onEvent });
}

// Descarga de un modelo en Ollama (solo administradores, ADR-0033): start, progress*, done | error.
export function pullModel(model, { signal, onEvent }) {
  return postStream("/api/admin/models/pull", { model }, { signal, onEvent });
}

// POST con respuesta SSE: llama a onEvent por cada evento según llega. Los errores HTTP (antes
// de empezar) lanzan ApiError como `request`; los del flujo llegan como eventos `error`.
async function postStream(path, body, { signal, onEvent }) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(0, "No se ha podido conectar con el servidor.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    if (response.status === 401) unauthorizedHandler();
    throw new ApiError(response.status, messageFrom(data, response.status), data?.detail ?? null);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseSse(buffer);
      buffer = parsed.rest;
      for (const event of parsed.events) onEvent(event);
    }
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(0, "Se ha interrumpido la conexión con el servidor.");
  }
}

const id = encodeURIComponent;

// PDF como cuerpo binario crudo (el servidor extrae el texto). Mismos errores que `request`.
async function uploadPdf(orgId, file, title) {
  let response;
  try {
    response = await fetch(`/api/organizations/${id(orgId)}/documents/pdf?title=${id(title)}&source=${id(file.name)}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/pdf" },
      body: file,
    });
  } catch {
    throw new ApiError(0, "No se ha podido conectar con el servidor.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401) unauthorizedHandler();
    throw new ApiError(response.status, messageFrom(data, response.status), data?.detail ?? null);
  }
  return data;
}

// Almacenamiento común (ADR-0030): el archivo viaja crudo con su tipo; el servidor comprueba el
// contenido. `content` es un File o un Blob; `name` el nombre con extensión.
async function raw(path, { method = "GET", body, type } = {}) {
  let response;
  try {
    response = await fetch(path, { method, credentials: "same-origin", headers: type ? { "Content-Type": type } : undefined, body });
  } catch {
    throw new ApiError(0, "No se ha podido conectar con el servidor.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    if (response.status === 401) unauthorizedHandler();
    throw new ApiError(response.status, messageFrom(data, response.status), data?.detail ?? null);
  }
  return response;
}
// Subida con progreso y cancelación (fetch no informa del progreso de envío): XMLHttpRequest.
// Devuelve { promise, abort }. La promesa se rechaza con ApiError (status 0 si se cancela).
export function uploadWithProgress(content, name, { projectId = null, source = "files", onProgress = () => {} } = {}) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise((resolve, reject) => {
    xhr.open("POST", `/api/files${fileQuery({ name, project_id: projectId, source })}`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", content.type || "application/octet-stream");
    xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress(event.loaded / event.total); };
    xhr.onload = () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // respuesta sin JSON (p. ej. un proxy): mensaje genérico
      }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data);
      if (xhr.status === 401) unauthorizedHandler();
      reject(new ApiError(xhr.status, messageFrom(data, xhr.status)));
    };
    xhr.onerror = () => reject(new ApiError(0, "No se ha podido conectar con el servidor."));
    xhr.onabort = () => reject(new ApiError(0, "Subida cancelada."));
    xhr.send(content);
  });
  return { promise, abort: () => xhr.abort() };
}

function fileQuery(params) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== null && value !== undefined && value !== ""));
  return query.size ? `?${query}` : "";
}

export const api = {
  me: () => request("/api/auth/me", { session: false }),
  login: (email, password) => request("/api/auth/login", { method: "POST", body: { email, password }, session: false }),
  register: (email, password) => request("/api/auth/register", { method: "POST", body: { email, password }, session: false }),
  logout: () => request("/api/auth/logout", { method: "POST" }),
  reauth: (password) => request("/api/auth/reauth", { method: "POST", body: { password } }),
  sessions: () => request("/api/auth/sessions"),
  revokeSession: (sessionId) => request(`/api/auth/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  revokeOtherSessions: () => request("/api/auth/sessions/revoke-all", { method: "POST" }),
  mfaStatus: () => request("/api/auth/mfa"),
  totpSetup: () => request("/api/auth/mfa/totp/setup", { method: "POST" }),
  totpConfirm: (code) => request("/api/auth/mfa/totp/confirm", { method: "POST", body: { code } }),
  mfaVerify: (code) => request("/api/auth/mfa/verify", { method: "POST", body: { code } }),
  mfaRecovery: (code) => request("/api/auth/mfa/recovery", { method: "POST", body: { code } }),
  totpDisable: (password, code) => request("/api/auth/mfa/disable", { method: "POST", body: { password, code } }),
  regenerateRecoveryCodes: () => request("/api/auth/mfa/recovery-codes", { method: "POST" }),
  securityEvents: () => request("/api/auth/security/events?limit=30"),
  passkeys: () => request("/api/auth/passkeys"),
  passkeyRegisterOptions: () => request("/api/auth/passkeys/register/options", { method: "POST" }),
  passkeyRegister: (challengeId, credential, name) => request("/api/auth/passkeys/register", { method: "POST", body: { challenge_id: challengeId, credential, name } }),
  passkeyAuthOptions: () => request("/api/auth/passkeys/authenticate/options", { method: "POST", session: false }),
  passkeyAuthenticate: (challengeId, credential) => request("/api/auth/passkeys/authenticate", { method: "POST", body: { challenge_id: challengeId, credential }, session: false }),
  removePasskey: (passkeyId) => request(`/api/auth/passkeys/${encodeURIComponent(passkeyId)}`, { method: "DELETE" }),
  health: () => request("/api/health", { session: false }),

  dashboard: (days = 14) => request(`/api/dashboard?days=${days}`),
  notifications: () => request("/api/notifications"),

  agents: () => request("/api/agents"),
  capabilities: () => request("/api/capabilities"),
  models: () => request("/api/models"),
  routerModels: () => request("/api/router/models"),
  customAgents: () => request("/api/agents/custom"),
  createCustomAgent: (body) => request("/api/agents/custom", { method: "POST", body }),
  updateCustomAgent: (agentId, body) => request(`/api/agents/custom/${id(agentId)}`, { method: "PATCH", body }),
  duplicateCustomAgent: (agentId) => request(`/api/agents/custom/${id(agentId)}/duplicate`, { method: "POST" }),
  deleteCustomAgent: (agentId) => request(`/api/agents/custom/${id(agentId)}`, { method: "DELETE" }),
  conversations: () => request("/api/conversations"),
  conversation: (conversationId) => request(`/api/conversations/${id(conversationId)}`),
  renameConversation: (conversationId, title) => request(`/api/conversations/${id(conversationId)}`, { method: "PATCH", body: { title } }),
  deleteConversation: (conversationId) => request(`/api/conversations/${id(conversationId)}`, { method: "DELETE" }),
  // NEXARO Intelligence (ADR-0057): valoración de una respuesta propia.
  rateMessage: (messageId, rating, reason = null) => request(`/api/messages/${id(String(messageId))}/feedback`, { method: "PUT", body: { rating, reason } }),
  clearMessageRating: (messageId) => request(`/api/messages/${id(String(messageId))}/feedback`, { method: "DELETE" }),
  feedbackReport: (days = 30) => request(`/api/admin/intelligence/feedback?days=${encodeURIComponent(days)}`),
  // NEXARO Knowledge (ADR-0058): índice semántico de documentos (solo administradores).
  knowledgeStatus: () => request("/api/admin/knowledge/status"),
  knowledgeReindex: () => request("/api/admin/knowledge/reindex", { method: "POST" }),
  chatStream,
  pullModel,

  // NEXARO CODE: lectura de workspaces aislados por proyecto. Sin escritura directa.
  projectWorkspace: (projectId) => request(`/api/projects/${id(projectId)}/workspace`),
  provisionProjectWorkspace: (projectId) => request(`/api/projects/${id(projectId)}/workspace`, { method: "POST" }),
  projectWorkspaceFiles: (projectId, path = "") => request(`/api/projects/${id(projectId)}/workspace/files?${new URLSearchParams({ path })}`),
  projectWorkspaceFile: (projectId, path) => request(`/api/projects/${id(projectId)}/workspace/file?${new URLSearchParams({ path })}`),

  projects: () => request("/api/projects"),
  project: (projectId) => request(`/api/projects/${id(projectId)}`),
  createProject: (body) => request("/api/projects", { method: "POST", body }),
  updateProject: (projectId, body) => request(`/api/projects/${id(projectId)}`, { method: "PATCH", body }),
  deleteProject: (projectId) => request(`/api/projects/${id(projectId)}`, { method: "DELETE" }),
  moveConversation: (conversationId, projectId) => request(`/api/conversations/${id(conversationId)}/project`, { method: "PUT", body: { project_id: projectId } }),
  writings: (projectId = null) => request(`/api/writing${projectId ? `?project_id=${id(projectId)}` : ""}`),
  writing: (documentId) => request(`/api/writing/${id(documentId)}`),
  createWriting: (body) => request("/api/writing", { method: "POST", body }),
  updateWriting: (documentId, body) => request(`/api/writing/${id(documentId)}`, { method: "PATCH", body }),
  deleteWriting: (documentId) => request(`/api/writing/${id(documentId)}`, { method: "DELETE" }),
  writingVersions: (documentId) => request(`/api/writing/${id(documentId)}/versions`),
  restoreWriting: (documentId, version) => request(`/api/writing/${id(documentId)}/versions/${Number(version)}/restore`, { method: "POST" }),
  assistWriting: (documentId, body) => request(`/api/writing/${id(documentId)}/assist`, { method: "POST", body }),
  writingStyleProfiles: () => request("/api/writing/profiles"),
  createWritingStyleProfile: (body) => request("/api/writing/profiles", { method: "POST", body }),
  updateWritingStyleProfile: (profileId, body) => request(`/api/writing/profiles/${id(profileId)}`, { method: "PATCH", body }),
  deleteWritingStyleProfile: (profileId) => request(`/api/writing/profiles/${id(profileId)}`, { method: "DELETE" }),
  naturalizeWriting: (body) => request("/api/writing/naturalize", { method: "POST", body }),
  engagements: () => request("/api/factory/engagements"),
  engagement: (engagementId) => request(`/api/factory/engagements/${id(engagementId)}`),
  createEngagement: (body) => request("/api/factory/engagements", { method: "POST", body }),
  updateEngagement: (engagementId, body) => request(`/api/factory/engagements/${id(engagementId)}`, { method: "PATCH", body }),
  deleteEngagement: (engagementId) => request(`/api/factory/engagements/${id(engagementId)}`, { method: "DELETE" }),
  saveRequirements: (engagementId, items) => request(`/api/factory/engagements/${id(engagementId)}/requirements`, { method: "PUT", body: { items } }),
  saveWorkItems: (engagementId, items) => request(`/api/factory/engagements/${id(engagementId)}/work-items`, { method: "PUT", body: { items } }),
  suggestRequirements: (engagementId, body = {}) => request(`/api/factory/engagements/${id(engagementId)}/requirements/suggest`, { method: "POST", body }),
  suggestWorkItems: (engagementId, body = {}) => request(`/api/factory/engagements/${id(engagementId)}/work-items/suggest`, { method: "POST", body }),
  // Career Assistant (ADR-0037)
  careerProfile: () => request("/api/career/profile"),
  saveCareerProfile: (body) => request("/api/career/profile", { method: "PUT", body }),
  createCareerItem: (body) => request("/api/career/profile/items", { method: "POST", body }),
  updateCareerItem: (itemId, body) => request(`/api/career/profile/items/${id(itemId)}`, { method: "PATCH", body }),
  deleteCareerItem: (itemId) => request(`/api/career/profile/items/${id(itemId)}`, { method: "DELETE" }),
  careerExport: () => request("/api/career/export"),
  importCareerProfile: (body) => request("/api/career/profile/import", { method: "POST", body }),
  careerContextDocument: () => request("/api/career/profile/document", { method: "POST" }),
  deleteCareerData: () => request("/api/career/profile", { method: "DELETE" }),
  careerApplications: () => request("/api/career/applications"),
  careerApplication: (appId) => request(`/api/career/applications/${id(appId)}`),
  createCareerApplicationFromUrl: (url) => request("/api/career/applications/from-url", { method: "POST", body: { url } }),
  createCareerApplication: (body) => request("/api/career/applications", { method: "POST", body }),
  updateCareerApplication: (appId, body) => request(`/api/career/applications/${id(appId)}`, { method: "PATCH", body }),
  deleteCareerApplication: (appId) => request(`/api/career/applications/${id(appId)}`, { method: "DELETE" }),
  saveCareerRequirements: (appId, body) => request(`/api/career/applications/${id(appId)}/requirements`, { method: "PUT", body }),
  extractCareerOffer: (appId, body = {}) => request(`/api/career/applications/${id(appId)}/extract`, { method: "POST", body }),
  suggestCareerMatch: (appId, body) => request(`/api/career/applications/${id(appId)}/match/suggest`, { method: "POST", body }),
  saveCareerMatch: (appId, body) => request(`/api/career/applications/${id(appId)}/match`, { method: "POST", body }),
  engagementProposal: (engagementId) => request(`/api/factory/engagements/${id(engagementId)}/proposal`, { method: "POST" }),
  analyzeData: (summary, question, projectId = null) => request("/api/datalab/analyze", { method: "POST", body: { summary, question, project_id: projectId } }),
  files: ({ projectId = null, kind = null } = {}) => request(`/api/files${fileQuery({ project_id: projectId, kind })}`),
  uploadFile: async (content, name, { projectId = null, source = "files" } = {}) =>
    (await raw(`/api/files${fileQuery({ name, project_id: projectId, source })}`, { method: "POST", body: content, type: content.type || "application/octet-stream" })).json(),
  file: (fileId) => request(`/api/files/${id(fileId)}`),
  fileText: async (fileId) => (await raw(`/api/files/${id(fileId)}/content`)).text(),
  fileUrl: (fileId) => `/api/files/${id(fileId)}/content`,
  updateFile: (fileId, body) => request(`/api/files/${id(fileId)}`, { method: "PATCH", body }),
  deleteFile: (fileId) => request(`/api/files/${id(fileId)}`, { method: "DELETE" }),
  learningCourses: () => request("/api/learning/courses"),
  learningLesson: (courseId, lessonId) => request(`/api/learning/courses/${id(courseId)}/lessons/${id(lessonId)}`),
  learningProgress: (courseId, lessonId, body) => request(`/api/learning/courses/${id(courseId)}/lessons/${id(lessonId)}/progress`, { method: "PUT", body }),
  learningContinue: () => request("/api/learning/continue"),
  // `projectId` (ADR-0059): el documento queda en el conocimiento de ese proyecto.
  fileToKnowledge: (orgId, fileId, projectId = null) => request(`/api/organizations/${id(orgId)}/documents/from-file/${id(fileId)}${projectId ? `?project_id=${id(projectId)}` : ""}`, { method: "POST" }),
  chat: (message, conversationId) => request("/api/chat", { method: "POST", body: { message, conversation_id: conversationId } }),

  adminUsers: () => request("/api/admin/users"),
  adminCreateUser: (email, password) => request("/api/admin/users", { method: "POST", body: { email, password } }),
  adminApprove: (userId) => request(`/api/admin/users/${id(userId)}/approve`, { method: "POST" }),
  adminReject: (userId) => request(`/api/admin/users/${id(userId)}/reject`, { method: "POST" }),
  adminSetActive: (userId, active) => request(`/api/admin/users/${id(userId)}/active`, { method: "PATCH", body: { active } }),
  adminIam: (days = 14) => request(`/api/admin/iam?days=${days}`),
  adminSetMfaPolicy: (requiredAll) => request("/api/admin/settings/mfa", { method: "PATCH", body: { required_all: requiredAll } }),
  adminUserSessions: (userId) => request(`/api/admin/users/${id(userId)}/sessions`),
  adminRevokeUserSessions: (userId, reason) => request(`/api/admin/users/${id(userId)}/sessions/revoke`, { method: "POST", body: { reason } }),
  adminResetMfa: (userId, reason) => request(`/api/admin/users/${id(userId)}/mfa/reset`, { method: "POST", body: { reason } }),
  forgotPassword: (email) => request("/api/auth/password/forgot", { method: "POST", body: { email }, session: false }),
  resetPassword: (token, newPassword) => request("/api/auth/password/reset", { method: "POST", body: { token, new_password: newPassword }, session: false }),
  adminSetRegistration: (enabled) => request("/api/admin/settings/registration", { method: "PATCH", body: { enabled } }),
  adminAudit: (action) => request(`/api/admin/audit?limit=100${action ? `&action=${id(action)}` : ""}`),
  adminSecurity: (days = 14) => request(`/api/admin/security?days=${days}`),
  adminUsage: () => request("/api/admin/usage"),
  adminModels: () => request("/api/admin/models"),
  adminModelRegistry: (days = 7) => request(`/api/admin/models/registry?days=${encodeURIComponent(days)}`),
  adminDeleteModel: (name) => request(`/api/admin/models?name=${id(name)}`, { method: "DELETE" }),
  adminStatus: () => request("/api/admin/status"),
  adminPldIntegration: (days = 7) => request(`/api/admin/integrations/pld?days=${encodeURIComponent(days)}`),
  adminSetPldIntegration: (enabled) => request("/api/admin/integrations/pld", { method: "PATCH", body: { enabled } }),
  // NEXARO Control Center (ADR-0052): solo administradores; el servidor lo comprueba siempre.
  controlOverview: () => request("/api/control/overview"),
  controlServices: () => request("/api/control/services"),
  controlServiceEvents: (name) => request(`/api/control/services/${id(name)}/events?limit=50`),
  controlMetrics: (range = "1h") => request(`/api/control/metrics?range=${id(range)}`),
  controlSetThreshold: (key, warning, critical) => request(`/api/control/thresholds/${id(key)}`, { method: "PUT", body: { warning, critical } }),
  controlAlerts: (status = "active") => request(`/api/control/alerts?status=${id(status)}`),
  controlAcknowledge: (alertId) => request(`/api/control/alerts/${id(alertId)}/acknowledge`, { method: "POST" }),
  controlLogs: (query) => request(`/api/control/logs${fileQuery(query)}`),
  controlLogsExportUrl: (query) => `/api/control/logs/export${fileQuery(query)}`,
  controlAi: () => request("/api/control/ai"),
  controlAgents: () => request("/api/control/agents"),
  controlBackups: () => request("/api/control/backups"),
  controlVerifyBackup: (name) => request(`/api/control/backups/${id(name)}/verify`, { method: "POST" }),
  controlSecurity: (days = 14) => request(`/api/control/security?days=${id(days)}`),
  controlSystem: () => request("/api/control/system"),
  controlSystemStats: () => request("/api/control/system/stats"),
  controlSystemAction: (body) => request("/api/control/system/actions", { method: "POST", body }),
  // NEXARO Private Network (ADR-0053): solo lectura; cambiar la red se hace con el script.
  controlNetwork: () => request("/api/control/network"),
  controlNetworkPlan: () => request("/api/control/network/plan"),
  changePassword: (current_password, new_password) => request("/api/auth/password", { method: "POST", body: { current_password, new_password } }),

  apiKeys: (orgId) => request(`/api/organizations/${id(orgId)}/api-keys`),
  createApiKey: (orgId, name, expiresInDays, scopes, integration = null) => request(`/api/organizations/${id(orgId)}/api-keys`, { method: "POST", body: { name, expires_in_days: expiresInDays, scopes, integration } }),
  revokeApiKey: (orgId, keyId) => request(`/api/organizations/${id(orgId)}/api-keys/${id(keyId)}`, { method: "DELETE" }),
  organizationUsage: (orgId, days = 30) => request(`/api/organizations/${id(orgId)}/usage?days=${days}`),

  documents: (orgId) => request(`/api/organizations/${id(orgId)}/documents`),
  uploadPdf,
  createDocument: (orgId, body) => request(`/api/organizations/${id(orgId)}/documents`, { method: "POST", body }),
  deleteDocument: (orgId, docId) => request(`/api/organizations/${id(orgId)}/documents/${id(docId)}`, { method: "DELETE" }),
  searchDocuments: (orgId, q) => request(`/api/organizations/${id(orgId)}/documents/search?q=${encodeURIComponent(q)}`),
  askDocuments: (orgId, question) => request(`/api/organizations/${id(orgId)}/documents/ask`, { method: "POST", body: { question } }),

  expenses: (orgId, query = "") => request(`/api/organizations/${id(orgId)}/expenses?${query}`),
  expenseSummary: (orgId, month) => request(`/api/organizations/${id(orgId)}/expenses/summary?month=${encodeURIComponent(month)}`),
  createExpense: (orgId, body) => request(`/api/organizations/${id(orgId)}/expenses`, { method: "POST", body }),
  updateExpense: (orgId, expenseId, body) => request(`/api/organizations/${id(orgId)}/expenses/${id(expenseId)}`, { method: "PATCH", body }),
  deleteExpense: (orgId, expenseId) => request(`/api/organizations/${id(orgId)}/expenses/${id(expenseId)}`, { method: "DELETE" }),

  prompts: (orgId, query = "") => request(`/api/organizations/${id(orgId)}/prompts?limit=200${query ? `&${query}` : ""}`),
  promptCatalogue: () => request("/api/prompt-catalogue"),
  createPrompt: (orgId, body) => request(`/api/organizations/${id(orgId)}/prompts`, { method: "POST", body }),
  updatePrompt: (orgId, promptId, body) => request(`/api/organizations/${id(orgId)}/prompts/${id(promptId)}`, { method: "PATCH", body }),
  deletePrompt: (orgId, promptId) => request(`/api/organizations/${id(orgId)}/prompts/${id(promptId)}`, { method: "DELETE" }),
  promptVersions: (orgId, promptId) => request(`/api/organizations/${id(orgId)}/prompts/${id(promptId)}/versions`),
  restorePrompt: (orgId, promptId, version) => request(`/api/organizations/${id(orgId)}/prompts/${id(promptId)}/versions/${Number(version)}/restore`, { method: "POST" }),
  renderPrompt: (orgId, promptId, values) => request(`/api/organizations/${id(orgId)}/prompts/${id(promptId)}/render`, { method: "POST", body: { values } }),
  installPrompt: (orgId, catalogueId) => request(`/api/organizations/${id(orgId)}/prompts/install`, { method: "POST", body: { catalogue_id: catalogueId } }),

  organizations: () => request("/api/organizations"),
  personalSpace: () => request("/api/organizations/personal", { method: "POST" }),
  createOrganization: (name, slug) => request("/api/organizations", { method: "POST", body: { name, slug } }),
  members: (orgId) => request(`/api/organizations/${id(orgId)}/members`),
  addMember: (orgId, email, role) => request(`/api/organizations/${id(orgId)}/members`, { method: "POST", body: { email, role } }),
  setMemberRole: (orgId, userId, role) => request(`/api/organizations/${id(orgId)}/members/${id(userId)}`, { method: "PATCH", body: { role } }),
  removeMember: (orgId, userId) => request(`/api/organizations/${id(orgId)}/members/${id(userId)}`, { method: "DELETE" }),
};
