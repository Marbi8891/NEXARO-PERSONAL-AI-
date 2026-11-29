# ADR-0031: Agentes del proyecto en Writing y Data Lab

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

ADR-0029 hizo que Writing y Data Lab usaran el contexto del proyecto, pero solo con su agente
**integrado** preferido: si el proyecto tenía un agente personal o de organización, se ignoraba
(«Pendiente» en ADR-0029). El encargo de integración pide que el usuario no pierda el agente activo
al cambiar de experiencia cuando sea compatible, sin crear agentes aislados por experiencia.

## Decisión

- `experience_profile(db, usuario, proyecto, agente_por_defecto)` resuelve el agente del proyecto
  con `org_agents.resolve_profile`, **el mismo** que usa el chat: integrado, personal activo del
  usuario o de organización con `agents:run`.
- `complete_once` recibe ese `AgentProfile`: reglas del agente base, instrucciones del agente
  (delimitadas y subordinadas, igual que en el chat), proyecto y, por último, las reglas de la
  experiencia. Modelo: el de la petición, el del proyecto, el del agente o automático.
- Si el agente ya no se puede usar (desactivado, de otro usuario, sin pertenencia o sin
  `agents:run`), la experiencia usa su agente integrado (`productivity` en Writing, `data` en
  Data Lab) **sin** ninguna instrucción del agente inaccesible. No es un error: la preferencia del
  proyecto es solo eso.
- El uso se atribuye al agente base (ADR-0029).
- Writing muestra qué agente propone.

## Alternativas descartadas

- **Selector de agente en Writing y Data Lab:** más interfaz sin necesidad demostrada; el agente
  se elige en el proyecto. Se puede añadir con el mismo `experience_profile`.
- **Devolver el agente en la respuesta de la API:** habría cambiado contratos ya publicados en
  #33; la interfaz lo calcula desde `/api/agents` y el proyecto.

## Consecuencias

- Un proyecto con un agente personal o de organización se comporta igual en chat, Writing y
  Data Lab.
- Las herramientas del agente (`documents`) siguen sin usarse en Writing y Data Lab: ninguna de
  las dos consulta Conocimiento todavía.
