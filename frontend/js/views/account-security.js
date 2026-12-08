// Ajustes → Seguridad (ADR-0056): estado de la cuenta, segundo factor, códigos de recuperación,
// sesiones abiertas e historial. Todo se lee del servidor; aquí no se decide nada de seguridad.
import { api } from "../api.js";
import { confirmDialog, passwordDialog, promptDialog } from "../components/dialog.js";
import { field } from "../components/form.js";
import { pageHeader } from "../components/page-header.js";
import { recoveryCodesBlock } from "../components/recovery-codes.js";
import { errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { h, shortDate } from "../dom.js";
import { passkeysSupported } from "../webauthn.js";
import { failureText, registerPasskey, totpEnrollment } from "./mfa.js";

const EVENT_LABELS = {
  "auth.login": "Inicio de sesión",
  "auth.logout": "Cierre de sesión",
  "auth.lockout": "Bloqueo temporal por intentos fallidos",
  "auth.new_device": "Acceso desde un dispositivo nuevo",
  "auth.reauth": "Confirmación de contraseña",
  "auth.password_change": "Cambio de contraseña",
  "auth.session_revoke": "Sesión cerrada desde otro dispositivo",
  "auth.session_revoke_all": "Cierre de las demás sesiones",
  "mfa.verify": "Verificación en dos pasos",
  "mfa.lockout": "Bloqueo temporal del segundo factor",
  "mfa.totp_enabled": "Activación de la app autenticadora",
  "mfa.totp_disabled": "Desactivación de la app autenticadora",
  "mfa.recovery_code_used": "Uso de un código de recuperación",
  "mfa.recovery_codes_regenerated": "Nuevos códigos de recuperación",
  "passkey.registered": "Registro de una passkey",
  "passkey.removed": "Eliminación de una passkey",
};
const OUTCOME = { success: ["ok", "Correcto"], failure: ["bad", "Fallido"], denied: ["warn", "Denegado"] };

// Ejecuta una operación sensible; si el servidor pide reautenticación, pide la contraseña y reintenta.
async function withReauth(operation) {
  try {
    return await operation();
  } catch (failure) {
    if (failure.detail?.code !== "reauth_required") throw failure;
    const password = await passwordDialog();
    if (password === null) return null;
    await api.reauth(password);
    return operation();
  }
}

// Nivel explicado, sin puntuaciones: se dice exactamente qué falta.
function assess(mfa, sessions) {
  const hasFactor = mfa.totp || mfa.passkeys > 0;
  const items = [
    { ok: true, title: "Contraseña", text: "Protegida con Argon2id. No caduca: cámbiala solo si sospechas que se ha filtrado." },
    hasFactor
      ? { ok: true, title: "Verificación en dos pasos", text: mfa.totp ? "Activa con una app autenticadora." : "Activa con passkey." }
      : { ok: false, level: mfa.required_reason ? "bad" : "warn", title: "Verificación en dos pasos", text: mfa.required_reason ? "Tu cuenta la exige." : "Sin activar: con solo tu contraseña se puede entrar en tu cuenta." },
  ];
  if (hasFactor) {
    const n = mfa.recovery_codes_remaining;
    items.push(
      n > 3
        ? { ok: true, title: "Códigos de recuperación", text: `${n} disponibles.` }
        : { ok: false, level: n === 0 ? "bad" : "warn", title: "Códigos de recuperación", text: n === 0 ? "No te queda ninguno: si pierdes el móvil, no podrás entrar. Genera nuevos." : `Solo te quedan ${n}. Genera nuevos.` },
    );
  }
  items.push({ ok: sessions.length <= 1, level: "warn", title: "Sesiones abiertas", text: sessions.length <= 1 ? "Solo esta." : `${sessions.length} sesiones. Cierra las que no reconozcas.` , info: true });
  const blocking = items.filter((i) => !i.ok && !i.info);
  const level = !hasFactor ? ["warn", "Básica"] : blocking.length ? ["warn", "Mejorable"] : ["ok", "Protegida"];
  return { items, level };
}

export function accountSecurityView({ container, shell }) {
  shell.setTitle("Seguridad");
  const body = h("div", { class: "page-body stack security-account" });
  container.append(body);

  async function load() {
    body.replaceChildren(loadingState());
    let mfa, sessions, events, passkeys;
    try {
      [mfa, { sessions }, { events }, { passkeys }] = await Promise.all([api.mfaStatus(), api.sessions(), api.securityEvents(), api.passkeys()]);
    } catch (failure) {
      body.replaceChildren(errorState(failure.message, { onRetry: load }));
      return;
    }
    body.replaceChildren(
      pageHeader({ description: "Cómo entras en tu cuenta y desde dónde. Solo tú ves esta página." }),
      statusCard(mfa, sessions),
      passkeysCard(mfa, passkeys),
      totpCard(mfa),
      recoveryCard(mfa),
      sessionsCard(sessions),
      eventsCard(events),
    );
  }

  function statusCard(mfa, sessions) {
    const { items, level } = assess(mfa, sessions);
    return h(
      "section",
      { class: "card", "aria-labelledby": "sec-status" },
      h("h2", { id: "sec-status" }, "Estado de la cuenta ", h("span", { class: `badge ${level[0]}` }, level[1])),
      h(
        "ul",
        { class: "security-checklist" },
        items.map((item) =>
          h("li", {}, h("span", { class: `badge ${item.ok ? "ok" : item.level}` }, item.ok ? "Bien" : item.info ? "Revisa" : "Pendiente"), h("strong", {}, item.title), h("small", {}, item.text)),
        ),
      ),
      h("p", { class: "hint" }, "Cómo se calcula: «Protegida» = tienes segundo factor y códigos de recuperación disponibles; «Mejorable» = tienes segundo factor pero te quedan pocos códigos; «Básica» = solo contraseña."),
    );
  }

  function passkeysCard(mfa, passkeys) {
    const section = h(
      "section",
      { class: "card", "aria-labelledby": "sec-passkeys" },
      h("h2", { id: "sec-passkeys" }, "Passkeys"),
      h("p", {}, "Entra con Windows Hello, Touch ID, una llave de seguridad o tu gestor de passkeys. No se pueden usar en una web falsa: es el método más seguro."),
    );
    const error = h("p", { class: "form-error", role: "alert" });
    const remove = async (passkey) => {
      const sure = await confirmDialog({ title: `¿Quitar «${passkey.name}»?`, message: "Ese dispositivo dejará de servir para entrar.", confirmLabel: "Quitar", danger: true });
      if (!sure) return;
      try {
        const result = await withReauth(() => api.removePasskey(passkey.id));
        if (result) {
          toast("Passkey eliminada.");
          load();
        }
      } catch (failure) {
        toast(failure.message, { error: true });
      }
    };
    if (passkeys.length) {
      section.append(
        h(
          "ul",
          { class: "session-list" },
          passkeys.map((p) =>
            h(
              "li",
              {},
              h(
                "div",
                { class: "session-meta" },
                h("strong", {}, p.name),
                h("small", {}, `Añadida ${shortDate(new Date(p.created_at * 1000).toISOString())}${p.last_used_at ? ` · Último uso ${shortDate(new Date(p.last_used_at * 1000).toISOString())}` : " · Sin usar"}${p.backed_up ? " · Sincronizada" : ""}`),
              ),
              h("button", { class: "button secondary small", type: "button", onclick: () => remove(p), "aria-label": `Quitar la passkey ${p.name}` }, "Quitar"),
            ),
          ),
        ),
      );
    }
    if (!passkeysSupported()) {
      section.append(h("p", { class: "hint" }, "Este navegador no admite passkeys."));
      return section;
    }
    const add = h("button", { class: passkeys.length ? "button secondary" : "button", type: "button" }, "Añadir passkey");
    add.addEventListener("click", async () => {
      error.textContent = "";
      const name = await promptDialog({ title: "Nombre de la passkey", label: "Para reconocerla (p. ej. «Portátil» o «Móvil»)", value: "Passkey", confirmLabel: "Continuar", maxLength: 80 });
      if (!name) return;
      try {
        const result = await withReauth(() => registerPasskey(name));
        if (!result) return;
        toast("Passkey añadida.");
        if (result.recovery_codes.length) {
          section.replaceChildren(section.firstChild, h("h3", {}, "Guarda tus códigos de recuperación"), recoveryCodesBlock(result.recovery_codes), h("button", { class: "button", type: "button", onclick: load }, "Hecho"));
        } else load();
      } catch (failure) {
        error.textContent = failureText(failure);
      }
    });
    section.append(add, error);
    return section;
  }

  function totpCard(mfa) {
    const section = h("section", { class: "card", "aria-labelledby": "sec-totp" }, h("h2", { id: "sec-totp" }, "Aplicación autenticadora"));
    if (!mfa.totp) {
      const enable = h("button", { class: "button", type: "button" }, "Activar");
      enable.addEventListener("click", () => {
        const area = h("div", {});
        section.replaceChildren(section.firstChild, area);
        area.append(
          totpEnrollment({
            onDone: (codes) => {
              toast("Verificación en dos pasos activada.");
              if (codes.length) {
                area.replaceChildren(h("h3", {}, "Guarda tus códigos de recuperación"), recoveryCodesBlock(codes), h("button", { class: "button", type: "button", onclick: load }, "Hecho"));
              } else load();
            },
            onCancel: load,
          }),
        );
      });
      section.append(h("p", {}, "Además de la contraseña, pide un código de 6 dígitos de tu móvil (Google Authenticator, Microsoft Authenticator, Authy…)."), enable);
      return section;
    }
    const password = field({ id: "totp-off-password", label: "Contraseña", type: "password", autocomplete: "current-password", required: true });
    const code = field({ id: "totp-off-code", label: "Código actual o de recuperación", autocomplete: "one-time-code", required: true });
    const error = h("p", { class: "form-error", role: "alert" });
    const form = h(
      "form",
      {
        class: "stack-tight",
        hidden: true,
        onsubmit: async (event) => {
          event.preventDefault();
          error.textContent = "";
          try {
            await api.totpDisable(password.input.value, code.input.value.trim());
            toast("App autenticadora desactivada.");
            load();
          } catch (failure) {
            error.textContent = failure.message;
          }
        },
      },
      password.element,
      code.element,
      error,
      h("button", { class: "button danger", type: "submit" }, "Desactivar"),
    );
    const reveal = h("button", { class: "button secondary", type: "button", onclick: () => { form.hidden = false; reveal.hidden = true; password.input.focus(); } }, "Desactivar…");
    section.append(
      h("p", {}, h("span", { class: "badge ok" }, "Activa"), " Se pide un código al iniciar sesión."),
      mfa.required_reason === "admin" ? h("p", { class: "hint" }, "Como administrador, necesitas al menos un segundo factor: para quitar la app, registra antes una passkey.") : null,
      reveal,
      form,
    );
    return section;
  }

  function recoveryCard(mfa) {
    const section = h("section", { class: "card", "aria-labelledby": "sec-codes" }, h("h2", { id: "sec-codes" }, "Códigos de recuperación"));
    if (!mfa.totp && mfa.passkeys === 0) {
      section.append(h("p", { class: "hint" }, "Se generan al activar la verificación en dos pasos."));
      return section;
    }
    const area = h("div", { class: "stack-tight" });
    const regenerate = h("button", { class: "button secondary", type: "button" }, "Generar nuevos");
    regenerate.addEventListener("click", async () => {
      const sure = await confirmDialog({ title: "¿Generar nuevos códigos?", message: "Los códigos anteriores dejarán de servir.", confirmLabel: "Generar" });
      if (!sure) return;
      try {
        const result = await withReauth(() => api.regenerateRecoveryCodes());
        if (!result) return;
        area.replaceChildren(recoveryCodesBlock(result.recovery_codes));
        regenerate.hidden = true;
      } catch (failure) {
        toast(failure.message, { error: true });
      }
    });
    section.append(
      h("p", {}, `Te quedan ${mfa.recovery_codes_remaining}. Sirven para entrar si pierdes el móvil; cada uno, una vez.`),
      area,
      regenerate,
    );
    return section;
  }

  function sessionsCard(sessions) {
    const revoke = async (session) => {
      try {
        await api.revokeSession(session.id);
        toast("Sesión cerrada.");
        load();
      } catch (failure) {
        toast(failure.message, { error: true });
      }
    };
    const others = sessions.filter((s) => !s.current).length;
    const revokeAll = h("button", { class: "button secondary", type: "button", disabled: others === 0 }, "Cerrar las demás sesiones");
    revokeAll.addEventListener("click", async () => {
      const sure = await confirmDialog({ title: "¿Cerrar las demás sesiones?", message: "Se cerrará NEXARO en todos tus otros dispositivos. Esta sesión sigue abierta.", confirmLabel: "Cerrar sesiones", danger: true });
      if (!sure) return;
      try {
        const result = await api.revokeOtherSessions();
        toast(`Se cerraron ${result.revoked} sesiones.`);
        load();
      } catch (failure) {
        toast(failure.message, { error: true });
      }
    });
    return h(
      "section",
      { class: "card", "aria-labelledby": "sec-sessions" },
      h("h2", { id: "sec-sessions" }, "Sesiones abiertas"),
      h(
        "ul",
        { class: "session-list" },
        sessions.map((s) =>
          h(
            "li",
            {},
            h(
              "div",
              { class: "session-meta" },
              h("strong", {}, `${s.browser} en ${s.os}`, s.current ? h("span", { class: "badge ok" }, " Esta sesión") : null),
              h("small", {}, `Última actividad: ${shortDate(s.last_seen_at)} · Inicio: ${shortDate(s.created_at)}${s.ip ? ` · IP ${s.ip}` : ""}`),
              h("small", {}, s.aal === 2 ? (s.auth_method === "passkey" ? "Con passkey" : "Con verificación en dos pasos") : "Solo con contraseña"),
            ),
            s.current ? null : h("button", { class: "button secondary small", type: "button", onclick: () => revoke(s), "aria-label": `Cerrar la sesión de ${s.browser} en ${s.os}` }, "Cerrar"),
          ),
        ),
      ),
      revokeAll,
    );
  }

  function eventsCard(events) {
    return h(
      "section",
      { class: "card", "aria-labelledby": "sec-events" },
      h("h2", { id: "sec-events" }, "Actividad reciente"),
      events.length
        ? h(
            "div",
            { class: "table-wrap" },
            h(
            "table",
            {},
            h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Cuándo"), h("th", { scope: "col" }, "Qué"), h("th", { scope: "col" }, "Resultado"), h("th", { scope: "col" }, "IP"))),
            h(
              "tbody",
              {},
              events.map((e) => {
                const [kind, label] = OUTCOME[e.outcome] ?? ["", e.outcome];
                return h(
                  "tr",
                  {},
                  h("td", {}, shortDate(e.occurred_at)),
                  h("td", {}, EVENT_LABELS[e.action] ?? e.action, e.by_admin ? " (administrador)" : ""),
                  h("td", {}, h("span", { class: `badge ${kind}` }, label)),
                  h("td", {}, e.ip ?? "—"),
                );
              }),
            ),
          ),
          )
        : h("p", { class: "hint" }, "Sin actividad registrada."),
      h("p", { class: "hint" }, "Si ves un acceso que no reconoces, cambia la contraseña y cierra las demás sesiones."),
    );
  }

  load();
}
