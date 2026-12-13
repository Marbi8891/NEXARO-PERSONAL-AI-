// Pantallas del segundo factor (ADR-0056): verificación tras la contraseña y alta obligatoria.
// No deciden nada de seguridad: el servidor rechaza cualquier otra ruta hasta completar el MFA.
import { api } from "../api.js";
import { brand } from "../components/brand.js";
import { field } from "../components/form.js";
import { recoveryCodesBlock } from "../components/recovery-codes.js";
import { h } from "../dom.js";
import { navigate } from "../router.js";
import { getUser, rememberConversation, setMfa, setNotice, setUser } from "../state.js";
import { createPasskey, getPasskey, passkeyErrorMessage, passkeysSupported } from "../webauthn.js";

const failureText = (failure) => ("status" in failure ? failure.message : passkeyErrorMessage(failure));

async function logout() {
  try {
    await api.logout();
  } catch {
    // aunque falle, se sale de la pantalla
  }
  setUser(null);
  rememberConversation(null);
  navigate("/login");
}

function authCard(...children) {
  return h("main", { class: "auth" }, h("div", { class: "auth-card" }, brand(), ...children));
}

function finish() {
  setMfa("ok");
  setNotice("");
  navigate("/chat");
}

export function mfaVerifyView({ container }) {
  document.title = "Verificación en dos pasos · NEXARO";
  let recovery = false;
  const error = h("div", { class: "form-error", role: "alert" });
  const code = field({ id: "mfa-code", label: "Código de 6 dígitos", inputmode: "numeric", autocomplete: "one-time-code", pattern: "[0-9 ]*", maxlength: "7", required: true, hint: "Ábrelo en tu aplicación autenticadora." });
  const title = h("h1", {}, "Verificación en dos pasos");
  const intro = h("p", {}, `Hola, ${getUser()?.email ?? ""}. Falta un paso para entrar.`);
  const submit = h("button", { class: "button", type: "submit" }, "Verificar");
  const toggle = h("button", { class: "link-button", type: "button" }, "Usar un código de recuperación");

  function setMode(useRecovery) {
    recovery = useRecovery;
    const label = code.element.querySelector("label");
    const hint = code.element.querySelector(".hint");
    code.input.value = "";
    if (recovery) {
      label.textContent = "Código de recuperación";
      hint.textContent = "Uno de los códigos que guardaste al activar la verificación. Cada uno sirve una vez.";
      code.input.setAttribute("inputmode", "text");
      code.input.setAttribute("autocomplete", "off");
      code.input.removeAttribute("pattern");
      code.input.setAttribute("maxlength", "24");
      toggle.textContent = "Usar la aplicación autenticadora";
    } else {
      label.textContent = "Código de 6 dígitos";
      hint.textContent = "Ábrelo en tu aplicación autenticadora.";
      code.input.setAttribute("inputmode", "numeric");
      code.input.setAttribute("autocomplete", "one-time-code");
      code.input.setAttribute("pattern", "[0-9 ]*");
      code.input.setAttribute("maxlength", "7");
      toggle.textContent = "Usar un código de recuperación";
    }
    error.textContent = "";
    code.input.focus();
  }
  toggle.addEventListener("click", () => setMode(!recovery));

  async function onSubmit(event) {
    event.preventDefault();
    error.textContent = "";
    submit.disabled = true;
    try {
      if (recovery) {
        const result = await api.mfaRecovery(code.input.value.trim());
        if (result.recovery_codes_remaining <= 3) {
          setNotice(`Te quedan ${result.recovery_codes_remaining} códigos de recuperación. Genera nuevos en Ajustes → Seguridad.`);
        }
      } else {
        await api.mfaVerify(code.input.value.trim());
      }
      finish();
    } catch (failure) {
      error.textContent = failure.message;
      code.input.value = "";
      code.input.focus();
      submit.disabled = false;
    }
  }

  async function withPasskey() {
    error.textContent = "";
    try {
      const { challenge_id: challengeId, options } = await api.passkeyAuthOptions();
      await api.passkeyAuthenticate(challengeId, await getPasskey(options));
      finish();
    } catch (failure) {
      error.textContent = failureText(failure);
    }
  }
  const passkey = passkeysSupported() ? h("button", { class: "button secondary", type: "button", onclick: withPasskey }, "Usar una passkey") : null;

  container.append(
    authCard(
      title,
      intro,
      h("form", { class: "stack-tight", onsubmit: onSubmit }, code.element, error, submit, passkey),
      h("p", { class: "auth-alt" }, toggle),
      h("p", { class: "auth-alt" }, h("button", { class: "link-button", type: "button", onclick: logout }, "Cerrar sesión")),
    ),
  );
  code.input.focus();
}

// Alta de la aplicación autenticadora. La usan la pantalla obligatoria (sin menú) y Ajustes → Seguridad.
// `onDone(codes)` recibe los códigos de recuperación (puede ser una lista vacía si ya tenía).
export function totpEnrollment({ onDone, onCancel = null }) {
  const box = h("div", { class: "stack-tight totp-enrollment" });
  const error = h("div", { class: "form-error", role: "alert" });

  const start = async () => {
    error.textContent = "";
    try {
      const setup = await api.totpSetup();
      showSetup(setup);
    } catch (failure) {
      if (failure.detail?.code === "reauth_required") return askPassword();
      error.textContent = failure.message;
    }
  };

  function askPassword() {
    const pw = field({ id: "totp-reauth", label: "Tu contraseña", type: "password", autocomplete: "current-password", required: true, hint: "Por seguridad, confirma que eres tú." });
    box.replaceChildren(
      h(
        "form",
        {
          class: "stack-tight",
          onsubmit: async (event) => {
            event.preventDefault();
            error.textContent = "";
            try {
              await api.reauth(pw.input.value);
              await start();
            } catch (failure) {
              error.textContent = failure.message;
            }
          },
        },
        pw.element,
        error,
        h("button", { class: "button", type: "submit" }, "Continuar"),
      ),
    );
    pw.input.focus();
  }

  function showSetup({ secret, qr }) {
    const code = field({ id: "totp-code", label: "Código que muestra la aplicación", inputmode: "numeric", autocomplete: "one-time-code", pattern: "[0-9 ]*", maxlength: "7", required: true });
    const grouped = secret.replace(/(.{4})/g, "$1 ").trim();
    const submit = h("button", { class: "button", type: "submit" }, "Activar");
    box.replaceChildren(
      h(
        "ol",
        { class: "totp-steps" },
        h("li", {}, "Abre Google Authenticator, Microsoft Authenticator, Authy u otra app compatible."),
        h("li", {}, "Escanea este código QR o escribe la clave a mano."),
        h("li", {}, "Introduce el código de 6 dígitos que aparece en la app."),
      ),
      h("img", { class: "totp-qr", src: qr, alt: "Código QR para la aplicación autenticadora. Si no puedes escanearlo, usa la clave escrita debajo.", width: "200", height: "200" }),
      h("p", { class: "hint" }, "Clave para introducir a mano:"),
      h("p", {}, h("code", { id: "totp-secret", class: "totp-secret" }, grouped)),
      h(
        "form",
        {
          class: "stack-tight",
          onsubmit: async (event) => {
            event.preventDefault();
            error.textContent = "";
            submit.disabled = true;
            try {
              const result = await api.totpConfirm(code.input.value.trim());
              onDone(result.recovery_codes);
            } catch (failure) {
              error.textContent = failure.message;
              submit.disabled = false;
              code.input.value = "";
              code.input.focus();
            }
          },
        },
        code.element,
        error,
        submit,
        onCancel ? h("button", { class: "button secondary", type: "button", onclick: onCancel }, "Cancelar") : null,
      ),
    );
    code.input.focus();
  }

  box.append(error);
  start();
  return box;
}

// Registro de una passkey (Windows Hello, Touch ID, llave de seguridad, gestor de passkeys).
// `onDone(codes)` recibe los códigos de recuperación si se acaban de generar.
export async function registerPasskey(name) {
  const { challenge_id: challengeId, options } = await api.passkeyRegisterOptions();
  const credential = await createPasskey(options);
  return api.passkeyRegister(challengeId, credential, name);
}

export { failureText };

export function showRecoveryCodes(container, codes, onContinue) {
  const saved = h("input", { id: "codes-saved", type: "checkbox" });
  const next = h("button", { class: "button", type: "button", disabled: true, onclick: onContinue }, "Continuar");
  saved.addEventListener("change", () => {
    next.disabled = !saved.checked;
  });
  container.replaceChildren(
    h("h2", {}, "Guarda tus códigos de recuperación"),
    recoveryCodesBlock(codes),
    h("label", { class: "choice" }, saved, "He guardado los códigos en un lugar seguro"),
    next,
  );
  saved.focus();
}

export function mfaSetupView({ container }) {
  document.title = "Activa la verificación en dos pasos · NEXARO";
  const body = h("div", { class: "stack-tight" });
  const heading = h("h1", {}, "Activa la verificación en dos pasos");
  const intro = h("p", {}, "Tu cuenta la necesita para continuar. Además de la contraseña, pediremos un código de tu móvil.");
  let alternative = null;
  const card = authCard(
    heading,
    intro,
    body,
    h("p", { class: "auth-alt" }, h("button", { class: "link-button", type: "button", onclick: logout }, "Cerrar sesión")),
  );
  // Segundo paso: el alta ya está hecha. El encabezado lo dice y desaparece la alternativa de passkey,
  // para que en pantalla solo quede lo que falta (guardar los códigos).
  const done = (codes) => {
    if (!codes.length) return finish();
    heading.textContent = "Verificación en dos pasos activada";
    intro.remove();
    alternative?.remove();
    return showRecoveryCodes(body, codes, finish);
  };
  body.append(totpEnrollment({ onDone: done }));
  if (passkeysSupported()) {
    const error = h("p", { class: "form-error", role: "alert" });
    const usePasskey = h("button", { class: "button secondary", type: "button" }, "Usar una passkey en su lugar");
    usePasskey.addEventListener("click", async () => {
      error.textContent = "";
      try {
        const result = await registerPasskey("Passkey");
        done(result.recovery_codes);
      } catch (failure) {
        error.textContent = failureText(failure);
      }
    });
    const inner = card.querySelector(".auth-card");
    alternative = h("div", { class: "stack-tight auth-alternative" }, h("p", { class: "hint" }, "¿Tienes Windows Hello, Touch ID o una llave de seguridad?"), usePasskey, error);
    inner.insertBefore(alternative, inner.lastElementChild);
  }
  container.append(card);
}
