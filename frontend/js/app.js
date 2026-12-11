import { api, onUnauthorized } from "./api.js";
import { defineRoutes, dropShell, navigate, startRouter } from "./router.js";
import { rememberConversation, setNotice, setUser } from "./state.js";
import { adminView } from "./views/admin.js";
import { agentsView } from "./views/agents.js";
import { chatView } from "./views/chat.js";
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
import { forgotPasswordView } from "./views/forgot-password.js";
import { resetPasswordView } from "./views/reset-password.js";
import { modelsView } from "./views/models.js";
import { organizationsView } from "./views/organizations.js";
import { profileView } from "./views/profile.js";
import { datalabView } from "./views/datalab.js";
import { projectView, projectsView } from "./views/projects.js";
import { writingView } from "./views/writing.js";
import { promptsView } from "./views/prompts.js";
import { securityView } from "./views/security.js";
import { registerView } from "./views/register.js";
import { codeView } from "./views/code.js";

export async function boot(root) {
  defineRoutes([
    { pattern: /^\/login$/, guest: true, view: loginView },
    { pattern: /^\/forgot-password$/, guest: true, public: true, view: forgotPasswordView },
    { pattern: /^\/reset-password(?:\?.*)?$/, guest: true, public: true, view: resetPasswordView },
    { pattern: /^\/register$/, guest: true, view: registerView },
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
    { pattern: /^\/security$/, nav: "security", admin: true, view: securityView },
    { pattern: /^\/admin$/, nav: "admin", admin: true, view: adminView },
    // Ajustes de la cuenta. /profile se mantiene: es el enlace «Perfil» del menú de usuario.
    { pattern: /^\/(?:settings|profile)$/, nav: "settings", view: profileView },
  ]);

  // Sesión caducada en cualquier llamada autenticada: volver al acceso con un aviso.
  onUnauthorized(() => {
    setUser(null);
    rememberConversation(null);
    setNotice("Tu sesión ha caducado. Inicia sesión de nuevo.");
    dropShell();
    navigate("/login");
  });

  try {
    const data = await api.me();
    setUser(data.user);
  } catch {
    setUser(null);
  }
  await startRouter(root);
}
