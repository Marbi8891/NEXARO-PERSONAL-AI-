// Experiencias de NEXARO: catálogo de lo que existe y funciona hoy, y preferencias de cada usuario
// (favoritas, ocultas y recientes). Solo se listan experiencias reales: lo que aún no tiene
// backend no aparece (docs/decisions/0027-projects-and-context.md, «Experiencias pendientes»).
import { getUser } from "./state.js";

export const EXPERIENCES = [
  { id: "chat", href: "#/chat", name: "Chat", icon: "chat", category: "Trabajo", description: "Conversación con el modelo elegido, agentes, documentos y adjuntos." },
  { id: "projects", href: "#/projects", name: "Proyectos", icon: "projects", category: "Trabajo", description: "Conversaciones agrupadas con instrucciones, documentos y agente comunes." },
  { id: "writing", href: "#/writing", name: "Writing", icon: "writing", category: "Trabajo", description: "Correos, informes, artículos y currículums con versiones y propuestas del asistente." },
  { id: "datalab", href: "#/datalab", name: "Data Lab", icon: "datalab", category: "Trabajo", description: "CSV y JSON en el navegador: estadísticas, filtros, limpieza, gráficos y preguntas a la IA." },
  { id: "factory", href: "#/factory", name: "Fábrica", icon: "factory", category: "Trabajo", description: "Encargos de clientes: brief, requisitos, desglose con horas, presupuesto y propuesta." },
  { id: "career", href: "#/career", name: "Empleo", icon: "career", category: "Trabajo", description: "Ofertas de empleo frente a tu perfil real: requisitos, encaje estimado y seguimiento." },
  { id: "files", href: "#/files", name: "Archivos", icon: "files", category: "Conocimiento", description: "Almacenamiento común: los usan Data Lab, Writing, los proyectos y Conocimiento." },
  { id: "learning", href: "#/learning", name: "Learning Hub", icon: "learning", category: "Aprendizaje", description: "Cursos propios con lecciones, ejercicios, tu progreso y notas; el tutor te da pistas." },
  { id: "agents", href: "#/agents", name: "Agentes", icon: "agents", category: "IA", description: "Agentes integrados y los tuyos, con instrucciones y herramientas." },
  { id: "capabilities", href: "#/capabilities", name: "Capacidades", icon: "security", category: "IA", description: "Consulta las capacidades verificadas, sus límites y los agentes integrados de NEXARO." },
  { id: "prompts", href: "#/prompts", name: "Biblioteca de prompts", icon: "library", category: "IA", description: "Plantillas con variables, versiones y catálogo para llevar al chat." },
  { id: "models", href: "#/models", name: "Modelos", icon: "models", category: "IA", description: "Modelos instalados en el proveedor y su estado." },
  { id: "documents", href: "#/documents", name: "Conocimiento", icon: "documents", category: "Conocimiento", description: "Documentos por organización: búsqueda y respuestas con fuentes." },
  { id: "organizations", href: "#/organizations", name: "Organizaciones", icon: "organizations", category: "Equipo", description: "Miembros y roles de cada organización." },
  { id: "finance", href: "#/finance", name: "Finanzas", icon: "finance", category: "Negocio", description: "Gastos por organización, resumen mensual y exportación." },
  { id: "developer", href: "#/developer", name: "Desarrollador", icon: "developer", category: "Plataforma", description: "Claves de API con permisos y consumo." },
  { id: "dashboard", href: "#/dashboard", name: "Actividad", icon: "dashboard", category: "Plataforma", description: "Tu actividad y el estado del proveedor de modelos." },
  { id: "security", href: "#/security", name: "Seguridad", icon: "security", category: "Plataforma", admin: true, description: "Accesos fallidos, acciones denegadas y bloqueos." },
  { id: "admin", href: "#/admin", name: "Administración", icon: "admin", category: "Plataforma", admin: true, description: "Cuentas, auditoría, uso y operaciones." },
];

const DEFAULTS = { favorites: ["agents", "prompts"], hidden: [], recent: [] };
const MAX_RECENT = 5;
const key = () => `nexaro_experiences:${getUser()?.id ?? "anon"}`;

/** Experiencias visibles para el usuario actual (las de administración, solo para admins). */
export function availableExperiences() {
  const admin = getUser()?.role === "admin";
  return EXPERIENCES.filter((experience) => !experience.admin || admin);
}

// Preferencia de interfaz por navegador y usuario (no son datos personales sensibles).
export function experiencePrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem(key()) ?? "null");
    if (saved && typeof saved === "object") {
      const known = new Set(EXPERIENCES.map((e) => e.id));
      const list = (value, fallback) => (Array.isArray(value) ? value.filter((id) => known.has(id)) : fallback);
      return { favorites: list(saved.favorites, DEFAULTS.favorites), hidden: list(saved.hidden, []), recent: list(saved.recent, []) };
    }
  } catch {
    // Almacenamiento no disponible o dato corrupto: valores por defecto.
  }
  return structuredClone(DEFAULTS);
}

function save(prefs) {
  try {
    localStorage.setItem(key(), JSON.stringify(prefs));
  } catch {
    // Sin almacenamiento: el cambio vale solo para esta sesión.
  }
  window.dispatchEvent(new CustomEvent("experiences-changed"));
}

export function toggleFavorite(id) {
  const prefs = experiencePrefs();
  prefs.favorites = prefs.favorites.includes(id) ? prefs.favorites.filter((x) => x !== id) : [...prefs.favorites, id];
  save(prefs);
}

export function toggleHidden(id) {
  const prefs = experiencePrefs();
  prefs.hidden = prefs.hidden.includes(id) ? prefs.hidden.filter((x) => x !== id) : [...prefs.hidden, id];
  prefs.favorites = prefs.favorites.filter((x) => !prefs.hidden.includes(x)); // una oculta no está fijada
  save(prefs);
}

/** El router la llama al abrir una vista: mantiene las 5 experiencias usadas más recientes. */
export function recordVisit(id) {
  if (!EXPERIENCES.some((e) => e.id === id)) return;
  const prefs = experiencePrefs();
  if (prefs.recent[0] === id) return;
  prefs.recent = [id, ...prefs.recent.filter((x) => x !== id)].slice(0, MAX_RECENT);
  try {
    localStorage.setItem(key(), JSON.stringify(prefs));
  } catch {
    // Sin almacenamiento: no se recuerdan las recientes.
  }
}
