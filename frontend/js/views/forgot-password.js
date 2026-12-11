import { api } from "../api.js";
import { brand } from "../components/brand.js";
import { field } from "../components/form.js";
import { h } from "../dom.js";

export function forgotPasswordView({ container }) {
  document.title = "Recuperar contraseña · NEXARO";
  const email = field({
    id: "email", label: "Correo electrónico", type: "email",
    autocomplete: "username", required: true,
  });
  const error = h("div", { class: "form-error", role: "alert" });
  const submit = h("button", { class: "button", type: "submit" }, "Enviar enlace");
  const card = h("form", { class: "auth-card" });

  card.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.textContent = "";
    submit.disabled = true;
    try {
      const result = await api.requestPasswordReset(email.input.value.trim());
      card.replaceChildren(
        brand(),
        h("h1", {}, "Comprueba tu correo"),
        h("p", { class: "form-ok", role: "status" }, result.message),
        h("p", { class: "auth-alt" }, h("a", { href: "#/login" }, "Volver al acceso")),
      );
    } catch (failure) {
      error.textContent = failure.message;
      submit.disabled = false;
    }
  });

  card.append(
    brand(),
    h("h1", {}, "Recuperar contraseña"),
    h("p", { class: "auth-alt" }, "Introduce el correo asociado a tu cuenta. Si existe una cuenta activa, recibirás un enlace."),
    email.element,
    error,
    submit,
    h("p", { class: "auth-alt" }, h("a", { href: "#/login" }, "Volver al acceso")),
  );
  container.append(h("main", { class: "auth" }, card));
  email.input.focus();
}
