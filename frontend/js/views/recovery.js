// «¿Has olvidado tu contraseña?» y restablecimiento con el enlace del correo (ADR-0056).
// La respuesta es siempre la misma, exista o no la cuenta: el servidor no lo revela.
import { api } from "../api.js";
import { brand } from "../components/brand.js";
import { field } from "../components/form.js";
import { h } from "../dom.js";
import { navigate } from "../router.js";
import { setNotice } from "../state.js";

function card(...children) {
  return h("main", { class: "auth" }, h("div", { class: "auth-card" }, brand(), ...children));
}

export function forgotView({ container }) {
  document.title = "Recuperar contraseña · NEXARO";
  const email = field({ id: "forgot-email", label: "Correo electrónico", type: "email", autocomplete: "username", required: true });
  const error = h("div", { class: "form-error", role: "alert" });
  const submit = h("button", { class: "button", type: "submit" }, "Enviar enlace");
  const body = h(
    "form",
    {
      class: "stack-tight",
      onsubmit: async (event) => {
        event.preventDefault();
        error.textContent = "";
        submit.disabled = true;
        try {
          const result = await api.forgotPassword(email.input.value.trim());
          body.replaceWith(
            h(
              "div",
              { class: "stack-tight", role: "status" },
              h("p", {}, result.message),
              h("p", { class: "hint" }, "Revisa también la carpeta de spam. Si no llega, el administrador puede ayudarte."),
            ),
          );
        } catch (failure) {
          error.textContent = failure.message;
          submit.disabled = false;
        }
      },
    },
    email.element,
    error,
    submit,
  );
  container.append(
    card(
      h("h1", {}, "Recuperar contraseña"),
      h("p", {}, "Te enviaremos un enlace para elegir una contraseña nueva. Tu verificación en dos pasos se mantiene."),
      body,
      h("p", { class: "auth-alt" }, h("a", { href: "#/login" }, "Volver a iniciar sesión")),
    ),
  );
  email.input.focus();
}

export function resetView({ container, params }) {
  document.title = "Nueva contraseña · NEXARO";
  const token = params[0] ?? "";
  // El token no debe quedarse en la barra de direcciones ni en el historial.
  history.replaceState(null, "", "#/reset");
  const password = field({ id: "reset-password", label: "Contraseña nueva", type: "password", autocomplete: "new-password", required: true, minlength: "12", hint: "Mínimo 12 caracteres. Una frase larga es más segura y fácil de recordar." });
  const repeat = field({ id: "reset-repeat", label: "Repite la contraseña", type: "password", autocomplete: "new-password", required: true, minlength: "12" });
  const error = h("div", { class: "form-error", role: "alert" });
  const submit = h("button", { class: "button", type: "submit" }, "Guardar contraseña");
  container.append(
    card(
      h("h1", {}, "Elige una contraseña nueva"),
      token
        ? h(
            "form",
            {
              class: "stack-tight",
              onsubmit: async (event) => {
                event.preventDefault();
                error.textContent = "";
                if (password.input.value !== repeat.input.value) {
                  error.textContent = "Las contraseñas no coinciden.";
                  return;
                }
                submit.disabled = true;
                try {
                  await api.resetPassword(token, password.input.value);
                  setNotice("Contraseña cambiada. Se han cerrado todas tus sesiones: inicia sesión de nuevo.");
                  navigate("/login");
                } catch (failure) {
                  error.textContent = failure.message;
                  submit.disabled = false;
                }
              },
            },
            password.element,
            repeat.element,
            error,
            submit,
          )
        : h("p", { class: "form-error", role: "alert" }, "El enlace no es válido. Pide uno nuevo."),
      h("p", { class: "auth-alt" }, h("a", { href: "#/forgot" }, "Pedir otro enlace")),
    ),
  );
  if (token) password.input.focus();
}
