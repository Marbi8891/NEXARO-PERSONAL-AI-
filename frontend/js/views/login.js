import { api } from "../api.js";
import { brand } from "../components/brand.js";
import { field } from "../components/form.js";
import { h } from "../dom.js";
import { navigate } from "../router.js";
import { getPasskey, passkeyErrorMessage, passkeysSupported } from "../webauthn.js";
import { getNotice, rememberConversation, setMfa, setNotice, setUser } from "../state.js";

export function loginView({ container }) {
  document.title = "Iniciar sesión · NEXARO";
  const error = h("div", { class: "form-error", role: "alert" });
  const notice = getNotice();
  const email = field({ id: "email", label: "Correo electrónico", type: "email", autocomplete: "username", required: true });
  const password = field({ id: "password", label: "Contraseña", type: "password", autocomplete: "current-password", required: true });
  const submit = h("button", { class: "button", type: "submit" }, "Entrar");

  async function onSubmit(event) {
    event.preventDefault();
    error.textContent = "";
    setNotice("");
    submit.disabled = true;
    try {
      const data = await api.login(email.input.value.trim(), password.input.value);
      rememberConversation(null);
      setUser(data.user);
      setMfa(data.mfa);
      // Con segundo factor pendiente, el router lleva a /mfa o /mfa/setup.
      navigate(data.mfa === "ok" ? "/chat" : data.mfa === "enrollment_required" ? "/mfa/setup" : "/mfa");
    } catch (failure) {
      error.textContent = failure.message;
      password.input.value = "";
      submit.disabled = false;
    }
  }

  // Acceso sin contraseña con passkey (resistente al phishing, ADR-0056).
  async function withPasskey() {
    error.textContent = "";
    try {
      const { challenge_id: challengeId, options } = await api.passkeyAuthOptions();
      const credential = await getPasskey(options);
      const data = await api.passkeyAuthenticate(challengeId, credential);
      rememberConversation(null);
      setUser(data.user);
      setMfa("ok");
      navigate("/chat");
    } catch (failure) {
      // ApiError trae `status`; los errores del navegador (cancelar, dominio) no.
      error.textContent = "status" in failure ? failure.message : passkeyErrorMessage(failure);
    }
  }
  const passkeyButton = passkeysSupported() ? h("button", { class: "button secondary", type: "button", onclick: withPasskey }, "Entrar con passkey") : null;

  container.append(
    h(
      "main",
      { class: "auth" },
      h(
        "form",
        { class: "auth-card", onsubmit: onSubmit },
        brand(),
        h("h1", {}, "Iniciar sesión"),
        notice ? h("div", { class: "form-ok", role: "status" }, notice) : null,
        email.element,
        password.element,
        error,
        submit,
        passkeyButton,
        h("p", { class: "auth-alt" }, h("a", { href: "#/forgot" }, "¿Has olvidado tu contraseña?")),
        h("p", { class: "auth-alt" }, "¿Sin cuenta? ", h("a", { href: "#/register" }, "Solicitar acceso")),
      ),
    ),
  );
  email.input.focus();
}
