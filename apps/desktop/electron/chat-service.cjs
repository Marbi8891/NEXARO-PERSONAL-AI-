const MAX_CHAT_MESSAGE_CHARS = 20000;
const MAX_CHAT_STREAM_BYTES = 5 * 1024 * 1024;
const ALLOWED_CHAT_AGENTS = new Set(["tutor"]);
const ALLOWED_SSE_EVENTS = new Set(["start", "token", "done", "error"]);
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function validateChatRequest(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("Solicitud de chat no válida.");
  }
  if (typeof payload.streamId !== "string" || !UUID_PATTERN.test(payload.streamId)) {
    throw new Error("Identificador de streaming no válido.");
  }
  if (typeof payload.message !== "string") {
    throw new Error("Escribe un mensaje.");
  }
  const message = payload.message.trim();
  if (!message || message.length > MAX_CHAT_MESSAGE_CHARS) {
    throw new Error("El mensaje debe tener entre 1 y 20.000 caracteres.");
  }
  const agent = payload.agent ?? "tutor";
  if (typeof agent !== "string" || !ALLOWED_CHAT_AGENTS.has(agent)) {
    throw new Error("Este IDE solo permite el agente Tutor en esta versión.");
  }
  const conversationId = payload.conversationId ?? null;
  if (
    conversationId !== null &&
    (typeof conversationId !== "string" || !/^[a-zA-Z0-9_-]{1,64}$/.test(conversationId))
  ) {
    throw new Error("Identificador de conversación no válido.");
  }
  return {
    streamId: payload.streamId,
    body: {
      message,
      agent,
      ...(conversationId ? { conversation_id: conversationId } : {}),
    },
  };
}

function parseSseFrame(frame) {
  const data = frame
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  if (!data) return null;

  let payload;
  try {
    payload = JSON.parse(data);
  } catch {
    throw new Error("NEXARO AI Core devolvió un evento de streaming no válido.");
  }
  if (!payload || typeof payload !== "object" || !ALLOWED_SSE_EVENTS.has(payload.event)) {
    return null;
  }
  if (payload.event === "token" && typeof payload.content !== "string") {
    throw new Error("NEXARO AI Core devolvió un fragmento de texto no válido.");
  }
  if (payload.event === "start" && typeof payload.conversation_id !== "string") {
    throw new Error("NEXARO AI Core no devolvió el identificador de conversación.");
  }
  return payload;
}

module.exports = {
  MAX_CHAT_MESSAGE_CHARS,
  MAX_CHAT_STREAM_BYTES,
  validateChatRequest,
  parseSseFrame,
};
