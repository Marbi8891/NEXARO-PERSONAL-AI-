// WebAuthn en el navegador (ADR-0056): convierte las opciones JSON del servidor a lo que esperan
// navigator.credentials.create/get y la credencial resultante a JSON. Sin dependencias.
// La verificación (reto, origen, RP ID, firma) la hace siempre el servidor.

export const passkeysSupported = () =>
  typeof window !== "undefined" && typeof window.PublicKeyCredential === "function" && !!navigator.credentials;

function fromB64url(text) {
  const base64 = text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=");
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0)).buffer;
}

function toB64url(buffer) {
  let binary = "";
  for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const descriptors = (list = []) => list.map((item) => ({ ...item, id: fromB64url(item.id) }));

export async function createPasskey(options) {
  const credential = await navigator.credentials.create({
    publicKey: {
      ...options,
      challenge: fromB64url(options.challenge),
      user: { ...options.user, id: fromB64url(options.user.id) },
      excludeCredentials: descriptors(options.excludeCredentials),
    },
  });
  return {
    id: credential.id,
    rawId: toB64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? null,
    response: {
      clientDataJSON: toB64url(credential.response.clientDataJSON),
      attestationObject: toB64url(credential.response.attestationObject),
      transports: credential.response.getTransports?.() ?? [],
    },
    clientExtensionResults: credential.getClientExtensionResults?.() ?? {},
  };
}

export async function getPasskey(options) {
  const credential = await navigator.credentials.get({
    publicKey: { ...options, challenge: fromB64url(options.challenge), allowCredentials: descriptors(options.allowCredentials) },
  });
  return {
    id: credential.id,
    rawId: toB64url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toB64url(credential.response.clientDataJSON),
      authenticatorData: toB64url(credential.response.authenticatorData),
      signature: toB64url(credential.response.signature),
      userHandle: credential.response.userHandle ? toB64url(credential.response.userHandle) : null,
    },
    clientExtensionResults: credential.getClientExtensionResults?.() ?? {},
  };
}

// Mensaje claro cuando el usuario cancela o el navegador rechaza la operación.
export function passkeyErrorMessage(error) {
  if (error?.name === "NotAllowedError") return "Operación cancelada o sin respuesta del autenticador.";
  if (error?.name === "InvalidStateError") return "Esta passkey ya está registrada en tu cuenta.";
  if (error?.name === "SecurityError") return "Las passkeys solo funcionan con el dominio configurado (por ejemplo, localhost, no 127.0.0.1).";
  return error?.message || "No se ha podido usar la passkey.";
}
