// Secciones del Control Center (ADR-0052): fuente única para su navegación interna y para la
// paleta de comandos. Solo nombres y agrupación; qué pinta cada una lo decide views/control.js.
// [grupo, [[id, etiqueta], ...]]
export const CONTROL_SECTIONS = [
  ["Estado", [["resumen", "Resumen"], ["alertas", "Alertas"], ["infraestructura", "Infraestructura"], ["rendimiento", "Rendimiento"], ["logs", "Logs"]]],
  ["Plataforma", [["ia", "IA y modelos"], ["agentes", "Agentes"], ["backups", "Backups"], ["sistema", "Sistema"]]],
  ["Gobierno", [["seguridad", "Seguridad"], ["usuarios", "Usuarios"], ["cuentas", "Seguridad de cuentas"], ["auditoria", "Auditoría"]]],
];
