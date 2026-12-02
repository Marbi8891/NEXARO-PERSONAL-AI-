import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { dataTable } from "../components/table.js";
import { field } from "../components/form.js";
import { toast } from "../components/toast.js";
import { pageHeader } from "../components/page-header.js";
import { formatDate, h } from "../dom.js";
import { LABELS, getTheme, setTheme } from "../theme.js";
import { getUser } from "../state.js";

export function profileView({ container, shell }) {
  shell.setTitle("Ajustes");
  const user = getUser();
  const current = getTheme();
  const themes = Object.entries(LABELS).map(([value, label]) =>
    h("label", { class: "choice" }, h("input", { type: "radio", name: "theme", value, checked: value === current, onchange: () => setTheme(value) }), label),
  );

  // Cambio de contraseña: exige la actual; el servidor cierra las demás sesiones.
  const currentPw = field({ id: "pw-current", label: "Contraseña actual", type: "password", required: true, autocomplete: "current-password" });
  const newPw = field({ id: "pw-new", label: "Contraseña nueva", type: "password", required: true, minlength: "12", autocomplete: "new-password", hint: "Mínimo 12 caracteres." });
  const repeatPw = field({ id: "pw-repeat", label: "Repite la contraseña nueva", type: "password", required: true, minlength: "12", autocomplete: "new-password" });
  const pwError = h("p", { class: "form-error", role: "alert" });
  const pwForm = h(
    "form",
    {
      class: "stack",
      onsubmit: async (event) => {
        event.preventDefault();
        pwError.textContent = "";
        if (newPw.input.value !== repeatPw.input.value) {
          pwError.textContent = "Las contraseñas nuevas no coinciden.";
          return;
        }
        try {
          const result = await api.changePassword(currentPw.input.value, newPw.input.value);
          event.target.reset();
          toast(result.other_sessions_revoked ? `Contraseña cambiada. Se cerraron ${result.other_sessions_revoked} sesiones en otros dispositivos.` : "Contraseña cambiada.");
        } catch (error) {
          pwError.textContent = error.message;
        }
      },
    },
    currentPw.element,
    newPw.element,
    repeatPw.element,
    pwError,
    h("button", { class: "button", type: "submit" }, "Cambiar contraseña"),
  );

  const devicesCode = field({
    id: "desktop-pairing-code",
    label: "Código mostrado en NEXARO IDE",
    type: "text",
    required: true,
    minlength: "8",
    maxlength: "16",
    autocomplete: "one-time-code",
    hint: "Introduce el código de 8 caracteres. Caduca a los 5 minutos.",
  });
  const pairingMessage = h("p", { class: "form-error", role: "alert" });
  const pairingForm = h(
    "form",
    {
      class: "inline-form",
      onsubmit: async (event) => {
        event.preventDefault();
        pairingMessage.textContent = "";
        const userCode = devicesCode.input.value.trim().toUpperCase().replace(/\s+/g, "");
        try {
          const result = await api.approveDesktopPairing(userCode);
          devicesCode.input.value = "";
          toast(`Solicitud aprobada para ${result.device_name}. Vuelve a NEXARO IDE para completar el emparejamiento.`);
          await refreshDevices();
        } catch (error) {
          pairingMessage.textContent = error.message;
        }
      },
    },
    devicesCode.element,
    h("button", { class: "button", type: "submit" }, "Aprobar dispositivo"),
  );
  const devicesTable = dataTable({
    caption: "Dispositivos vinculados",
    searchLabel: "Buscar dispositivo",
    empty: { title: "No hay dispositivos vinculados", text: "Los dispositivos aprobados aparecerán aquí." },
    columns: [
      { key: "name", label: "Dispositivo" },
      {
        key: "status",
        label: "Estado",
        render: (device) => {
          const labels = { active: ["ok", "Activo"], expired: ["warn", "Caducado"], revoked: ["bad", "Revocado"] };
          const [tone, label] = labels[device.status] ?? ["warn", device.status];
          return h("span", { class: `badge ${tone}` }, label);
        },
      },
      { key: "created_at", label: "Vinculado", value: (device) => formatDate(device.created_at) },
      { key: "expires_at", label: "Caduca", value: (device) => formatDate(device.expires_at) },
      { key: "last_used_at", label: "Último uso", value: (device) => device.last_used_at ? formatDate(device.last_used_at) : "Nunca" },
      {
        key: "actions",
        label: "Acciones",
        sortable: false,
        search: false,
        className: "actions",
        render: (device) => device.status === "active"
          ? h("button", {
              class: "button danger small",
              type: "button",
              onclick: async () => {
                const confirmed = await confirmDialog({
                  title: "¿Revocar dispositivo?",
                  message: `NEXARO IDE dejará de poder conectarse desde «${device.name}».`,
                  confirmLabel: "Revocar",
                  danger: true,
                });
                if (!confirmed) return;
                try {
                  await api.revokeDesktopDevice(device.id);
                  toast("Dispositivo revocado.");
                  await refreshDevices();
                } catch (error) {
                  toast(error.message, { error: true });
                }
              },
            }, "Revocar")
          : "—",
      },
    ],
  });

  async function refreshDevices() {
    try {
      const result = await api.desktopDevices();
      devicesTable.setRows(result.devices);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  container.append(
    h(
      "div",
      { class: "page-body stack profile-page" },
      pageHeader({ description: "Cuenta, apariencia, contraseña y dispositivos conectados." }),
      h("section", { class: "card" }, h("h2", {}, "Cuenta"), h("dl", { class: "details" }, h("dt", {}, "Correo"), h("dd", {}, user.email), h("dt", {}, "Rol"), h("dd", {}, user.role === "admin" ? "Administrador de la plataforma" : "Usuario"))),
      h("section", { class: "card" }, h("h2", {}, "Apariencia"), h("fieldset", { class: "choices" }, h("legend", {}, "Tema de color"), themes), h("p", { class: "hint" }, "«Sistema» sigue la preferencia de tu dispositivo. Se guarda solo en este navegador.")),
      h("section", { class: "card" }, h("h2", {}, "Contraseña"), pwForm),
      h(
        "section",
        { class: "card" },
        h("h2", {}, "Dispositivos conectados"),
        h("p", { class: "hint" }, "Aprueba nuevas instalaciones de NEXARO IDE y revoca las que ya no utilices."),
        pairingForm,
        pairingMessage,
        devicesTable.element,
      ),
      h("section", { class: "card" }, h("h2", {}, "Sesión"), h("p", { class: "hint" }, "Cierra la sesión en este dispositivo."), h("button", { class: "button secondary", type: "button", onclick: shell.logout }, "Cerrar sesión")),
    ),
  );
  refreshDevices();
}
