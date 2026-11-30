# APEX — arquitectura objetivo

- **Fecha:** 2026-11-30 · **Estado:** propuesta (cada pieza se acepta con su ADR al implementarse)

## Principios

1. **El gateway sigue siendo el único camino a los modelos.** Router, colas, recursos, fallback y
   coste viven en `packages/ai_gateway/` o lo envuelven; ningún producto llama a un proveedor.
2. **Un monolito modular.** Nada de servicios nuevos ni brokers mientras haya una réplica.
3. **Datos reales o «no disponible».** Ninguna métrica, puntuación ni confianza inventada.
4. **Nada ejecuta sin pasar por la cadena de acción** (permiso → política → riesgo → aprobación →
   sandbox → auditoría). Mientras esa cadena no exista, los agentes no ejecutan.
5. **Lo caro es opcional.** Consenso, crítico y multiagente se piden por petición; el camino por
   defecto es un modelo.

## Capas y dónde viven

```text
EXPERIENCIA (frontend/js/views)
  chat · writing · datalab · factory · learning · admin/modelos · [tareas] · [control center]
        │  HTTP (sesión + Origin)
API (apps/api/nexaro_api/routers)  ── auth, permisos, límites, auditoría ──┐
        │                                                                  │
ORQUESTACIÓN (products/)                                                   │
  reasoning.planner ─► [tasks] ─► [orquestador de agentes]                 │
  [crítico / verificación] (opcionales)                                    │
        │                                                                  │
GATEWAY (packages/ai_gateway)                                              │
  router (políticas) ─► [cola + recursos] ─► rutas/fallback ─► breaker     │
  uso y coste · [registro de modelos]                                      │
        │                                                                  │
PROVEEDORES: ollama · bedrock · sagemaker · [openai-compatible]            │
                                                                           │
NÚCLEO (packages/nexaro_core): identidad · organizaciones · auditoría ◄─────┘
  archivos · configuración · migraciones · observabilidad
CONOCIMIENTO: documentos (BM25) · [embeddings] · [memoria explícita]
GOBIERNO: [acciones: permiso → política → riesgo → aprobación → sandbox → auditoría]
```

Entre corchetes, lo que no existe todavía.

## Contratos clave

- **Decisión del router** (amplía el `Routing` actual sin romperlo):
  `{task, policy, model, fallback, reason, candidates[], resources{available, ...}}`. Sin
  estimaciones de coste para modelos locales; para nube, el precio configurado.
- **Instantánea de recursos:** `{taken_at, cpu_percent|null, memory{total,available}|null,
  ollama{loaded:[{model, size, size_vram}]}|null, queue{active, waiting, limit}}`. `null` = no
  medible en este equipo, con el motivo.
- **Tarea:** `{id, owner, title, status (created, planning, ready, running, waiting,
  requires_approval, completed, failed, cancelled), plan_steps[], results[], timestamps}`.
- **Acción** (cuando exista): `{type, resource, scope, reversible, requested_by, risk{score,
  factors[]}, decision (allow, approval_required, block), approval?}`.

## Dependencias entre módulos

```text
registro de modelos ─┐
recursos + cola ─────┼─► router con políticas ─► fallback adaptativo
                     │
tareas ──────────────┼─► planificador con interfaz ─► orquestador ─► workflows
                     │
crítico/verificación ┘        cadena de acción ─► herramientas (terminal, git, navegador, MCP)
                                      ▲
                     NEEDS_HUMAN: aislamiento, permisos y modelo
```

Un módulo no empieza si su dependencia no está verificada.
