const test = require("node:test");
const assert = require("node:assert/strict");
const {
  MAX_CHAT_STREAM_BYTES,
  validateChatRequest,
  parseSseFrame,
} = require("../../electron/chat-service.cjs");

const STREAM_ID = "b9c9b12e-8b84-4e8d-a4a0-3d01fce82e7f";

test("validates a tutor chat request and maps the conversation id to API format", () => {
  assert.deepEqual(
    validateChatRequest({
      streamId: STREAM_ID,
      message: "  Explícame los decoradores de Python  ",
      conversationId: "conversation_123",
    }),
    {
      streamId: STREAM_ID,
      body: {
        message: "Explícame los decoradores de Python",
        agent: "tutor",
        conversation_id: "conversation_123",
      },
    },
  );
});

test("rejects invalid chat stream ids, empty messages, oversized messages and other agents", () => {
  assert.throws(() => validateChatRequest({ streamId: "bad", message: "hola" }), /Identificador/);
  assert.throws(() => validateChatRequest({ streamId: STREAM_ID, message: "   " }), /20.000/);
  assert.throws(
    () => validateChatRequest({ streamId: STREAM_ID, message: "x".repeat(20001) }),
    /20.000/,
  );
  assert.throws(
    () => validateChatRequest({ streamId: STREAM_ID, message: "hola", agent: "custom" }),
    /agente Tutor/,
  );
  assert.throws(
    () => validateChatRequest({ streamId: STREAM_ID, message: "hola", conversationId: "../secret" }),
    /conversación/,
  );
});

test("parses SSE data frames and ignores frames without data", () => {
  assert.deepEqual(
    parseSseFrame('data: {"event":"token","content":"Hola"}'),
    { event: "token", content: "Hola" },
  );
  assert.deepEqual(
    parseSseFrame('data: {"event":"start","conversation_id":"abc"}'),
    { event: "start", conversation_id: "abc" },
  );
  assert.equal(parseSseFrame(": keep-alive"), null);
});

test("rejects malformed or incomplete SSE payloads", () => {
  assert.throws(() => parseSseFrame("data: {bad json}"), /evento de streaming no válido/);
  assert.throws(() => parseSseFrame('data: {"event":"token"}'), /fragmento de texto/);
  assert.throws(() => parseSseFrame('data: {"event":"start"}'), /identificador de conversación/);
});

test("sets a bounded maximum stream size", () => {
  assert.equal(MAX_CHAT_STREAM_BYTES, 5 * 1024 * 1024);
});
