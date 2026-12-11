import { api } from "../api.js";
import { brand } from "../components/brand.js";
import { field } from "../components/form.js";
import { h } from "../dom.js";
import { setUser } from "../state.js";

export function resetPasswordView({ container }) {
  document.title = "Nueva contraseña · NEXARO";
  const token = new URLSearchParams(location.hash.split("?")[1] || "").get("token") || "";
  const card = h("section", { class: "auth-card" });
  const error = h("div", { class: "form-error", role: "alert" });

  if (!token) {
    card.append(
      brand(),
      h("h1", {}, "Enlace no válido"),
      h("p", { class: "auth-alt" }, "Solicita un enlace nuevo para recuperar tu contraseña."),
      h("p", { class: "auth-alt" }, h("a", { href: "#/forgot-password" }, "Solicitar otro enlace")),
    );
    container.append(h("main", { class: "auth" }, card));
    return;
  }

  const password = field({
    id: "new-password", label: "Nueva contraseña", type: "password",
    autocomplete: "new-password", required: true, minlength: "12",
    hint: "Mínimo 12 caracteres.",
  });
  const confirmation = field({
    id: "confirm-password", label: "Repetir contraseña", type: "password",
    autocomplete: "new-password", required: true, minlength: "12",
  });
  const submit = h("button", { class: "button", type: "submit" }, "Guardar contraseña");

  card.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.textContent = "";
    if (password.input.value !== confirmation.input.value) {
      error.textContent = "Las contraseñas no coinciden.";
      return;
    }
    submit.disabled = true;
    try {
      await api.resetPassword(token, password.input.value);
      setUser(null);
      card.replaceChildren(
        brand(),
        h("h1", {}, "Contraseña actualizada"),
        h("p", { class: "form-ok", role: "status" }, "Ya puedes iniciar sesión con tu nueva contraseña."),
        h("p", { class: "auth-alt" }, h("a", { href: "#/login" }, "Ir al inicio de sesión")),
      );
    } catch (failure) {
      error.textContent = failure.message;
      password.input.value = "";
      confirmation.input.value = "";
      submit.disabled = false;
    }
  });

  card.append(
    brand(),
    h("h1", {}, "Crear contraseña nueva"),
    password.element,
    confirmation.element,
    error,
    submit,
  );
  container.append(h("main", { class: "auth" }, card));
  password.input.focus();
}
