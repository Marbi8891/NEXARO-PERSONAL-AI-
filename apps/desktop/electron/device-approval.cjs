const APPROVAL_TOKEN_PATTERN = /^[A-Za-z0-9_-]{32,128}$/;

function buildDeviceApprovalUrl(baseUrl, approvalToken) {
  if (typeof approvalToken !== "string" || !APPROVAL_TOKEN_PATTERN.test(approvalToken)) {
    throw new Error("El backend devolvió un enlace de aprobación no válido.");
  }

  let parsed;
  try {
    parsed = new URL(baseUrl);
  } catch {
    throw new Error("La dirección de NEXARO AI Core no es válida.");
  }

  if (
    parsed.protocol !== "http:" ||
    parsed.hostname !== "127.0.0.1" ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error("El enlace de aprobación solo puede abrirse en el Core local.");
  }

  parsed.hash = "/desktop-pairing/" + approvalToken;
  return parsed.toString();
}

module.exports = { APPROVAL_TOKEN_PATTERN, buildDeviceApprovalUrl };
