// Presentación común de los agentes (chat, página de Agentes): icono por agente integrado y qué
// supone cada herramienta. Solo presentación: qué agente puede usar qué herramienta y con qué
// permiso lo decide el backend (products/personal_ai/agents.py, TOOL_PERMISSIONS).
export const AGENT_ICONS = { general: "chat", developer: "developer", security: "security", research: "search", productivity: "dashboard", data: "datalab", tutor: "learning" };

export const TOOLS = {
  documents: { label: "Consulta documentos", permission: "Necesita permiso de lectura de documentos en la organización elegida." },
};

export const agentIcon = (agent) => (agent?.custom ? "agents" : AGENT_ICONS[agent?.id] ?? "agents");
export const toolLabel = (tool) => TOOLS[tool]?.label ?? tool;
