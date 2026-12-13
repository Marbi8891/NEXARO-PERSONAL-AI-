import { api, onMfaRequired, onUnauthorized } from "./api.js";
import { defineRoutes, dropShell, navigate, startRouter } from "./router.js";
import { rememberConversation, setMfa, setNotice, setUser } from "./state.js";
import { accountSecurityView } from "./views/account-security.js";
import { mfaSetupView, mfaVerifyView } from "./views/mfa.js";
import { forgotView, resetView } from "./views/recovery.js";
import { agentsView } from "./views/agents.js";
import { chatView } from "./views/chat.js";
import { controlView } from "./views/control.js";
import { dashboardView } from "./views/dashboard.js";
import { documentsView } from "./views/documents.js";
import { experiencesView } from "./views/experiences.js";
import { careerView } from "./views/career.js";
import { capabilitiesView } from "./views/capabilities.js";
import { factoryView } from "./views/factory.js";
import { filesView } from "./views/files.js";
import { financeView } from "./views/finance.js";
import { developerView } from "./views/developer.js";
import { learningView } from "./views/learning.js";
import { loginView } from "./views/login.js";
import { modelsView } from "./views/models.js";
import { organizationsView } from "./views/organizations.js";
import { profileView } from "./views/profile.js";
import { datalabView } from "./views/datalab.js";
import { projectView, projectsView } from "./views/projects.js";
import { writingView } from "./views/writing.js";
import { promptsView } from "./views/prompts.js";
import { registerView } from "./views/register.js";
import { codeView } from "./views/code.js";

export async function boot(root) {
  defineRoutes([
    { pattern: /^\/login$/, guest: true, view: loginView },
    { pattern: /^\/register$/, guest: true, view: registerView },
    { pattern: /^\/forgot$/, guest: true, view: forgotView },
    { pattern: /^\/reset(?:\/([A-Za-z0-9_-]+))?$/, guest: true, view: resetView },
    // Segundo factor pendiente (ADR-0056): pantallas de acceso sin menú.
    { pattern: /^\/mfa$/, mfa: true, view: mfaVerifyView },
    { pattern: /^\/mfa\/setup$/, mfa: true, view: mfaSetupView },
    { pattern: /^\/dashboard$/, nav: "dashboard", view: dashboardView },
    { pattern: /^\/chat(?:\/([^/]+))?$/, nav: "chat", view: chatView },
    { pattern: /^\/agents$/, nav: "agents", view: agentsView },
    { pattern: /^\/capabilities$/, nav: "capabilities", view: capabilitiesView },
    { pattern: /^\/models$/, nav: "models", view: modelsView },
    { pattern: /^\/experiences$/, nav: "experiences", view: experiencesView },
    { pattern: /^\/code$/, nav: "code", view: codeView },
    { pattern: /^\/projects$/, nav: "projects", view: projectsView },
    { pattern: /^\/projects\/([^/]+)$/, nav: "projects", view: projectView },
    { pattern: /^\/writing(?:\/([^/]+))?$/, nav: "writing", view: writingView },
    { pattern: /^\/datalab$/, nav: "datalab", view: datalabView },
    { pattern: /^\/files$/, nav: "files", view: filesView },
    { pattern: /^\/factory(?:\/([^/]+))?$/, nav: "factory", view: factoryView },
    { pattern: /^\/career(?:\/([^/]+))?$/, nav: "career", view: careerView },
    { pattern: /^\/learning(?:\/([^/]+)\/([^/]+))?$/, nav: "learning", view: learningView },
    { pattern: /^\/documents$/, nav: "documents", view: documentsView },
    { pattern: /^\/prompts$/, nav: "prompts", view: promptsView },
    { pattern: /^\/finance$/, nav: "finance", view: financeView },
    { pattern: /^\/developer$/, nav: "developer", view: developerView },
    { pattern: /^\/organizations$/, nav: "organizations", view: organizationsView },
    // NEXARO Control Center (ADR-0052): toda la administración en una vista con secciones.
    { pattern: /^\/control(?:\/([a-z]+))?$/, nav: "control", admin: true, view: controlView },
    { pattern: /^\/admin$/, admin: true, redirect: "/control/usuarios" },
    { pattern: /^\/security$/, admin: true, redirect: "/control/seguridad" },
    // Ajustes de la cuenta. /profile se mantiene: es el enlace «Perfil» del menú de usuario.
    { pattern: /^\/(?:settings|profile)$/, nav: "settings", view: profileView },
    { pattern: /^\/settings\/security$/, nav: "settings", view: accountSecurityView },
  ]);

  // Sesión caducada en cualquier llamada autenticada: volver al acceso con un aviso.
  onUnauthorized(() => {
    setUser(null);
    rememberConversation(null);
    setNotice("Tu sesión ha caducado. Inicia sesión de nuevo.");
    dropShell();
    navigate("/login");
  });

  // El servidor dice que falta el segundo factor (p. ej. otra pestaña cerró la sesión elevada).
  onMfaRequired((code) => {
    setMfa(code);
    dropShell();
    navigate(code === "enrollment_required" ? "/mfa/setup" : "/mfa");
  });

  try {
    const data = await api.me();
    setUser(data.user);
    setMfa(data.mfa);
  } catch {
    setUser(null);
  }
  await startRouter(root);
}
