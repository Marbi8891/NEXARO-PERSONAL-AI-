import { api } from "../api.js";
import { h } from "../dom.js";
import { getUser } from "../state.js";

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{32,128}$/;

export function desktopPairingView({ container, params }) {
  const approvalToken = params?.[0] || "";

  // El token viaja en el fragmento: no se envía al servidor web ni en la cabecera Referer.
  // Se elimina de la barra de direcciones tan pronto como la vista lo recibe.
  history.replaceState(null, "", `${location.pathname}${location.search}#/desktop-pairing`);

  const user = getUser();
  const status = h("p", { class: "hint", role: "status", "aria-live": "polite" }, "Comprobando solicitud…");
  const permissions = h("p", { class: "hint" }, "");
  const approveButton = h("button", { class: "button", type: "button", disabled: true }, "Aprobar dispositivo");
  const cancelButton = h("a", { class: "button secondary", href: "#/profile" }, "Cancelar");
  const card = h(
    "section",
    { class: "card stack" },
    h("h1", {}, "Vincular NEXARO IDE"),
    h("p", { class: "hint" }, "Comprueba que reconoces el equipo antes de autorizarlo."),
    h("p", { class: "hint" }, `La vinculación se asociará a la cuenta ${user?.email || "con la que has iniciado sesión"}.`),
    status,
    permissions,
    h("div", { class: "actions" }, approveButton, cancelButton),
  );

  container.append(h("div", { class: "page-body stack" }, card));

  if (!TOKEN_PATTERN.test(approvalToken)) {
    status.textContent = "El enlace de autorización no es válido o está incompleto.";
    return;
  }

  let approved = false;
  let requestData = null;

  async function inspect() {
    try {
      requestData = await api.inspectDesktopPairing(approvalToken);
      status.textContent = `Equipo: ${requestData.device_name}. La solicitud caduca a las ${new Date(requestData.expires_at).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}.`;
      const labels = {
        "chat:write": "usar el chat",
        "conversations:read": "leer conversaciones",
        "workspaces:read": "leer workspaces",
        "workspaces:write": "crear workspaces",
        "patches:propose": "generar propuestas de código",
        "patches:apply": "aplicar cambios después de tu confirmación en NEXARO IDE",
        "factory:instantiate": "crear proyectos desde plantillas",
      };
      permissions.textContent = "Permisos solicitados: " +
        (requestData.requested_scopes || []).map((scope) => labels[scope] || scope).join("; ") + ".";
      approveButton.disabled = false;
    } catch (error) {
      status.textContent = error.message || "La solicitud no existe o ha caducado.";
      approveButton.disabled = true;
    }
  }

  approveButton.addEventListener("click", async () => {
    if (approved || !requestData) return;
    approveButton.disabled = true;
    status.textContent = "Enviando aprobación al backend…";
    try {
      const result = await api.approveDesktopPairing(approvalToken);
      approved = true;
      status.textContent = `Has autorizado ${result.device_name}. Vuelve a NEXARO IDE; la aplicación completará la vinculación automáticamente.`;
      approveButton.textContent = "Dispositivo aprobado";
    } catch (error) {
      status.textContent = error.message || "No se pudo aprobar el dispositivo.";
      await inspect();
    }
  });

  inspect();
}
